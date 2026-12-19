"""Unit tests for strict schemas, security guardrails, rate limiter, retries, and evidence integrity."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from docaudit.guardrails import (
    CircuitBreaker,
    CircuitOpenError,
    EvidenceIntegrityError,
    EvidenceIntegrityValidator,
    GuardrailTelemetry,
    RateLimitExceededError,
    SchemaGuard,
    SchemaViolationError,
    SecurityGuard,
    TokenBucketRateLimiter,
    ToolTimeoutError,
    UnauthorizedActionError,
    UnsafeFileError,
    execute_with_guardrails,
)
from docaudit.schemas import (
    AuditFinding,
    DocumentType,
    EvidencePointer,
    FindingCategory,
    IngestedTable,
    LLMEnrichmentPayload,
    Severity,
    col_index_to_excel_letter,
    make_cell_ref,
)


def test_excel_cell_ref_helpers() -> None:
    assert col_index_to_excel_letter(1) == "A"
    assert col_index_to_excel_letter(26) == "Z"
    assert col_index_to_excel_letter(27) == "AA"
    assert make_cell_ref(5, 7) == "G5"


def test_strict_schema_rejects_hallucinated_fields() -> None:
    payload = {
        "executive_summary": "Audited documents with zero issues found in the quarter.",
        "finding_annotations": [],
        "hallucinated_confidence_score": 0.99,
    }
    telemetry = GuardrailTelemetry()
    with pytest.raises(SchemaViolationError):
        SchemaGuard.validate(LLMEnrichmentPayload, payload, telemetry=telemetry)
    assert telemetry.guardrail_blocks == 1


def test_evidence_integrity_validator_accepts_valid_and_rejects_fabricated() -> None:
    doc = IngestedTable(
        doc_id="DOC-001",
        doc_type=DocumentType.INVOICE,
        filename="invoices.csv",
        source_format="csv",
        headers=["invoice_number", "total_amount"],
        rows=[["INV-1", "100.00"]],
        row_numbers=[2],
    )
    valid_finding = AuditFinding(
        finding_id="FND-001",
        rule_id="RULE-M01",
        category=FindingCategory.AMOUNT_MISMATCH,
        severity=Severity.HIGH,
        title="Amount mismatch test",
        description="Expected 90, got 100.",
        evidence=[
            EvidencePointer(
                doc_id="DOC-001",
                doc_type=DocumentType.INVOICE,
                filename="invoices.csv",
                row=2,
                col=2,
                column_name="total_amount",
                cell_ref="B2",
                raw_value="100.00",
            )
        ],
        recommendation="Hold payment.",
    )
    assert EvidenceIntegrityValidator.verify([valid_finding], [doc]) is True

    # Out-of-bounds row should fail
    bad_row = valid_finding.model_copy(
        update={
            "evidence": [
                valid_finding.evidence[0].model_copy(update={"row": 99, "cell_ref": "B99"})
            ]
        }
    )
    with pytest.raises(EvidenceIntegrityError):
        EvidenceIntegrityValidator.verify([bad_row], [doc])

    # Inconsistent cell_ref should fail
    bad_ref = valid_finding.model_copy(
        update={
            "evidence": [
                valid_finding.evidence[0].model_copy(update={"cell_ref": "Z2"})
            ]
        }
    )
    with pytest.raises(EvidenceIntegrityError):
        EvidenceIntegrityValidator.verify([bad_ref], [doc])


def test_security_guard_actions_and_files(tmp_path: Path) -> None:
    telemetry = GuardrailTelemetry()
    SecurityGuard.validate_action("ingest", telemetry=telemetry)
    SecurityGuard.validate_action("audit", telemetry=telemetry)

    with pytest.raises(UnauthorizedActionError):
        SecurityGuard.validate_action("execute_shell", telemetry=telemetry)
    assert telemetry.guardrail_blocks == 1

    good = tmp_path / "sample.csv"
    good.write_text("a,b\n1,2\n", encoding="utf-8")
    assert SecurityGuard.validate_file(good) == good.resolve()

    bad_ext = tmp_path / "payload.sh"
    bad_ext.write_text("echo hi", encoding="utf-8")
    with pytest.raises(UnsafeFileError):
        SecurityGuard.validate_file(bad_ext, telemetry=telemetry)

    with pytest.raises(UnsafeFileError):
        SecurityGuard.validate_file(tmp_path / ".." / "escape.csv", telemetry=telemetry)

    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(UnsafeFileError):
        SecurityGuard.validate_file(empty, telemetry=telemetry)


def test_secret_redaction() -> None:
    leaked = "Error calling https://api.example.com?key=AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz12345 with Bearer my-secret-token"
    redacted = SecurityGuard.redact_secrets(leaked)
    assert "AIzaSy" not in redacted
    assert "my-secret-token" not in redacted
    assert "[REDACTED_KEY]" in redacted
    assert "[REDACTED_TOKEN]" in redacted


def test_rate_limiter_and_circuit_breaker_and_retries() -> None:
    limiter = TokenBucketRateLimiter(rate_per_minute=60, burst=2)
    assert limiter.acquire() == 0.0
    assert limiter.acquire() == 0.0
    with pytest.raises(RateLimitExceededError):
        limiter.acquire(max_wait_seconds=0.0)

    # Retries recover transient errors
    attempts = {"count": 0}
    telemetry = GuardrailTelemetry()

    def flaky() -> str:
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise RuntimeError("transient hiccup")
        return "recovered"

    out = execute_with_guardrails(
        flaky,
        timeout_seconds=2.0,
        max_retries=2,
        base_backoff_seconds=0.01,
        telemetry=telemetry,
    )
    assert out == "recovered"
    assert telemetry.retries == 1

    # Timeout guardrail
    with pytest.raises(ToolTimeoutError):
        execute_with_guardrails(
            lambda: time.sleep(0.25),
            timeout_seconds=0.05,
            max_retries=0,
            telemetry=telemetry,
        )
    assert telemetry.timeouts == 1

    # Circuit breaker opens after threshold failures
    cb = CircuitBreaker(failure_threshold=2, cooldown_seconds=5.0)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            execute_with_guardrails(
                lambda: (_ for _ in ()).throw(RuntimeError("down")),
                max_retries=0,
                circuit_breaker=cb,
                telemetry=telemetry,
            )
    assert cb.state == "open"
    with pytest.raises(CircuitOpenError):
        execute_with_guardrails(lambda: "ok", circuit_breaker=cb, telemetry=telemetry)
