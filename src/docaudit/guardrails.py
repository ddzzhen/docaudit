"""Reliability, security, schema, and evidence-integrity guardrails for DocAudit."""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Type, TypeVar

from pydantic import ValidationError

from docaudit.schemas import (
    AuditFinding,
    IngestedTable,
    StrictModel,
    make_cell_ref,
)

T = TypeVar("T")
M = TypeVar("M", bound=StrictModel)


class GuardrailError(Exception):
    """Base exception for all guardrail violations."""


class RateLimitExceededError(GuardrailError):
    """Raised when rate limit budget is exhausted."""


class ToolTimeoutError(GuardrailError):
    """Raised when a guarded tool/agent call exceeds its timeout."""


class CircuitOpenError(GuardrailError):
    """Raised when a circuit breaker is open."""


class UnauthorizedActionError(GuardrailError):
    """Raised when an unapproved/unsafe action is requested."""


class UnsafeFileError(GuardrailError):
    """Raised when an input file violates security or size policies."""


class SchemaViolationError(GuardrailError):
    """Raised when a payload fails strict Pydantic schema validation."""


class EvidenceIntegrityError(GuardrailError):
    """Raised when a finding contains missing or fabricated evidence pointers."""


@dataclass
class GuardrailTelemetry:
    """Mutable counters collected across an audit run."""

    retries: int = 0
    timeouts: int = 0
    rate_limit_waits: int = 0
    circuit_opens: int = 0
    guardrail_blocks: int = 0
    llm_calls: int = 0
    llm_fallbacks: int = 0


class TokenBucketRateLimiter:
    """Thread-safe token-bucket rate limiter."""

    def __init__(self, rate_per_minute: float, burst: Optional[int] = None) -> None:
        if rate_per_minute <= 0:
            raise ValueError("rate_per_minute must be > 0")
        self.rate_per_second = rate_per_minute / 60.0
        self.capacity = float(burst if burst is not None else max(1, int(rate_per_minute)))
        self._tokens = self.capacity
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.rate_per_second)
            self._last_refill = now

    def acquire(self, tokens: float = 1.0, max_wait_seconds: float = 0.0) -> float:
        """Consume tokens or raise RateLimitExceededError. Returns wait duration."""
        deadline = time.monotonic() + max(0.0, max_wait_seconds)
        total_wait = 0.0
        while True:
            with self._lock:
                self._refill()
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return total_wait
                deficit = tokens - self._tokens
                needed = deficit / self.rate_per_second
            now = time.monotonic()
            remaining = deadline - now
            if remaining <= 0 or needed > remaining:
                raise RateLimitExceededError(
                    f"Rate limit exceeded: need {needed:.3f}s wait (budget {max_wait_seconds:.3f}s)"
                )
            sleep_time = min(needed, remaining, 0.25)
            time.sleep(sleep_time)
            total_wait += sleep_time


class CircuitBreaker:
    """Simple consecutive-failure circuit breaker."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 30.0) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.cooldown_seconds = max(0.01, cooldown_seconds)
        self._failures = 0
        self._opened_at: Optional[float] = None
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if (time.monotonic() - self._opened_at) >= self.cooldown_seconds:
                return "half_open"
            return "open"

    def allow_request(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> bool:
        """Record failure; returns True if the breaker just transitioned to open."""
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                just_opened = self._opened_at is None
                self._opened_at = time.monotonic()
                return just_opened
            return False


def execute_with_guardrails(
    fn: Callable[[], T],
    *,
    timeout_seconds: float = 15.0,
    max_retries: int = 2,
    base_backoff_seconds: float = 0.1,
    rate_limiter: Optional[TokenBucketRateLimiter] = None,
    max_rate_wait_seconds: float = 2.0,
    circuit_breaker: Optional[CircuitBreaker] = None,
    telemetry: Optional[GuardrailTelemetry] = None,
    retry_on: tuple[Type[BaseException], ...] = (Exception,),
    non_retryable: tuple[Type[BaseException], ...] = (
        UnauthorizedActionError,
        UnsafeFileError,
        SchemaViolationError,
        EvidenceIntegrityError,
        CircuitOpenError,
        RateLimitExceededError,
    ),
) -> T:
    """Execute a callable under timeout, retry/backoff, rate limit, and circuit breaker."""
    if circuit_breaker and not circuit_breaker.allow_request():
        if telemetry:
            telemetry.guardrail_blocks += 1
        raise CircuitOpenError("Circuit breaker is open; skipping call")

    last_exc: Optional[BaseException] = None
    attempts = max(1, max_retries + 1)

    for attempt in range(attempts):
        if rate_limiter:
            waited = rate_limiter.acquire(tokens=1.0, max_wait_seconds=max_rate_wait_seconds)
            if waited > 0 and telemetry:
                telemetry.rate_limit_waits += 1

        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(fn)
        try:
            result = future.result(timeout=timeout_seconds)
            executor.shutdown(wait=False, cancel_futures=True)
            if circuit_breaker:
                circuit_breaker.record_success()
            return result
        except FuturesTimeoutError as exc:
            future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)
            last_exc = ToolTimeoutError(f"Operation timed out after {timeout_seconds:.2f}s")
            if telemetry:
                telemetry.timeouts += 1
            if circuit_breaker and circuit_breaker.record_failure() and telemetry:
                telemetry.circuit_opens += 1
            if attempt < attempts - 1:
                if telemetry:
                    telemetry.retries += 1
                backoff = base_backoff_seconds * (2**attempt) + random.uniform(0, 0.03)
                time.sleep(backoff)
                continue
            raise last_exc from exc
        except non_retryable:
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        except retry_on as exc:
            executor.shutdown(wait=False, cancel_futures=True)
            last_exc = exc
            if circuit_breaker and circuit_breaker.record_failure() and telemetry:
                telemetry.circuit_opens += 1
            if attempt < attempts - 1:
                if telemetry:
                    telemetry.retries += 1
                backoff = base_backoff_seconds * (2**attempt) + random.uniform(0, 0.03)
                time.sleep(backoff)
                continue
            raise

    assert last_exc is not None
    raise last_exc


class SecurityGuard:
    """Blocks unauthorized operations, unsafe file paths, and secret leakage."""

    ALLOWED_ACTIONS: frozenset[str] = frozenset(
        {
            "ingest",
            "normalize",
            "match",
            "audit",
            "report",
            "llm_enrich",
            "checkpoint",
            "replay",
        }
    )

    _SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
        (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GOOGLE_KEY]"),
        (re.compile(r"(?i)(bearer\s+)[0-9A-Za-z\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
        (re.compile(r"(?i)([?&]key=)[^&\s\"']+"), r"\1[REDACTED_KEY]"),
        (re.compile(r"sk-[0-9A-Za-z]{16,}"), "[REDACTED_API_KEY]"),
    )

    @classmethod
    def validate_action(cls, action: str, telemetry: Optional[GuardrailTelemetry] = None) -> None:
        normalized = action.strip().lower()
        if normalized not in cls.ALLOWED_ACTIONS:
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise UnauthorizedActionError(
                f"Unauthorized action blocked by security guardrail: {action!r}"
            )

    @classmethod
    def validate_file(
        cls,
        file_path: str | Path,
        *,
        allowed_extensions: Iterable[str] = (".csv", ".xlsx", ".json", ".txt", ".md", ".pdf"),
        max_size_bytes: int = 10 * 1024 * 1024,
        allowed_roots: Optional[Iterable[Path]] = None,
        telemetry: Optional[GuardrailTelemetry] = None,
    ) -> Path:
        raw = str(file_path)
        if "\x00" in raw:
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise UnsafeFileError("Null byte detected in file path")

        path = Path(raw)
        if ".." in path.parts:
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise UnsafeFileError(f"Path traversal blocked: {raw!r}")

        resolved = path.resolve()
        if allowed_roots is not None:
            roots = [Path(r).resolve() for r in allowed_roots]
            if not any(
                resolved == root or root in resolved.parents for root in roots
            ):
                if telemetry:
                    telemetry.guardrail_blocks += 1
                raise UnsafeFileError(f"File outside allowed roots: {resolved}")

        if not resolved.exists() or not resolved.is_file():
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise UnsafeFileError(f"File does not exist or is not a regular file: {resolved}")

        ext = resolved.suffix.lower()
        allowed_set = {e.lower() for e in allowed_extensions}
        if ext not in allowed_set:
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise UnsafeFileError(
                f"Disallowed file extension {ext!r}; allowed: {sorted(allowed_set)}"
            )

        size = os.path.getsize(resolved)
        if size <= 0:
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise UnsafeFileError(f"File is empty: {resolved.name}")
        if size > max_size_bytes:
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise UnsafeFileError(
                f"File {resolved.name} ({size} bytes) exceeds limit ({max_size_bytes} bytes)"
            )

        return resolved

    @classmethod
    def redact_secrets(cls, text: str) -> str:
        redacted = text
        for pattern, replacement in cls._SECRET_PATTERNS:
            redacted = pattern.sub(replacement, redacted)
        return redacted


class SchemaGuard:
    """Validates raw JSON/dict payloads against strict Pydantic models."""

    @staticmethod
    def validate(
        model_cls: Type[M],
        payload: str | dict[str, Any],
        telemetry: Optional[GuardrailTelemetry] = None,
    ) -> M:
        data: Any = payload
        if isinstance(payload, str):
            cleaned = payload.strip()
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
            try:
                data = json.loads(cleaned)
            except json.JSONDecodeError as exc:
                if telemetry:
                    telemetry.guardrail_blocks += 1
                raise SchemaViolationError(f"Invalid JSON payload: {exc}") from exc

        try:
            return model_cls.model_validate(data)
        except ValidationError as exc:
            if telemetry:
                telemetry.guardrail_blocks += 1
            raise SchemaViolationError(
                f"Schema validation failed for {model_cls.__name__}: {exc}"
            ) from exc


class EvidenceIntegrityValidator:
    """Ensures every audit finding links to real, in-bounds cells in ingested documents."""

    @staticmethod
    def verify(
        findings: list[AuditFinding],
        documents: list[IngestedTable],
        telemetry: Optional[GuardrailTelemetry] = None,
    ) -> bool:
        doc_map = {doc.doc_id: doc for doc in documents}

        for finding in findings:
            if not finding.evidence:
                if telemetry:
                    telemetry.guardrail_blocks += 1
                raise EvidenceIntegrityError(
                    f"Finding {finding.finding_id} has no evidence pointers"
                )
            for ptr in finding.evidence:
                doc = doc_map.get(ptr.doc_id)
                if doc is None:
                    if telemetry:
                        telemetry.guardrail_blocks += 1
                    raise EvidenceIntegrityError(
                        f"Finding {finding.finding_id} references unknown doc_id={ptr.doc_id!r}"
                    )

                valid_rows = set(doc.row_numbers) | {doc.header_row_number}
                if ptr.row not in valid_rows:
                    if telemetry:
                        telemetry.guardrail_blocks += 1
                    raise EvidenceIntegrityError(
                        f"Finding {finding.finding_id} references non-existent row={ptr.row} "
                        f"in doc {ptr.doc_id} (valid: {sorted(valid_rows)[:10]})"
                    )

                max_cols = max(
                    len(doc.headers),
                    max((len(r) for r in doc.rows), default=0),
                )
                if ptr.col < 1 or ptr.col > max(1, max_cols):
                    if telemetry:
                        telemetry.guardrail_blocks += 1
                    raise EvidenceIntegrityError(
                        f"Finding {finding.finding_id} references out-of-bounds col={ptr.col} "
                        f"in doc {ptr.doc_id} (max_cols={max_cols})"
                    )

                expected_ref = make_cell_ref(ptr.row, ptr.col)
                if ptr.cell_ref.upper() != expected_ref:
                    if telemetry:
                        telemetry.guardrail_blocks += 1
                    raise EvidenceIntegrityError(
                        f"Finding {finding.finding_id} has inconsistent cell_ref="
                        f"{ptr.cell_ref!r}, expected {expected_ref!r}"
                    )

        return True
