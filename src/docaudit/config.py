"""Configuration and secure environment resolution for DocAudit."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


DEFAULT_GEMINI_ENV_PATH = Path(
    os.environ.get("DOCAUDIT_ENV_FILE", str(Path.home() / "apps" / "gemini" / ".env"))
)
DEFAULT_RUNS_DIR = Path(os.environ.get("DOCAUDIT_RUNS_DIR", "/tmp/docaudit_runs"))


class AuditConfig(BaseModel):
    """Runtime configuration for DocAudit thresholds, guardrails, and LLM mode."""

    model_config = ConfigDict(extra="forbid")

    # Reconciliation & anomaly thresholds
    unit_price_tolerance_pct: float = Field(default=0.05, ge=0.0, le=1.0)
    unit_price_critical_pct: float = Field(default=0.15, ge=0.0, le=5.0)
    amount_tolerance_abs: float = Field(default=0.02, ge=0.0)
    duplicate_window_days: int = Field(default=7, ge=0, le=365)
    max_payment_lag_days: int = Field(default=60, ge=1, le=730)

    # Audit calendar bounds
    audit_reference_date: date = Field(default=date(2026, 12, 19))
    fiscal_period_start: date = Field(default=date(2026, 1, 1))
    fiscal_period_end: date = Field(default=date(2026, 12, 31))

    # LLM configuration (auto-degrades to rule engine when unavailable)
    enable_llm: bool = Field(default=True)
    gemini_model: str = Field(
        default_factory=lambda: os.environ.get("DOCAUDIT_GEMINI_MODEL", "gemini-3.1-flash-lite")
    )
    gemini_env_fallback_path: str = Field(default=str(DEFAULT_GEMINI_ENV_PATH))
    llm_timeout_seconds: float = Field(default=20.0, gt=0.1, le=120.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    # Reliability & security guardrails
    tool_timeout_seconds: float = Field(default=15.0, gt=0.1, le=120.0)
    tool_max_retries: int = Field(default=2, ge=0, le=5)
    rate_limit_rpm: int = Field(default=60, ge=1, le=6000)
    circuit_breaker_threshold: int = Field(default=3, ge=1, le=20)
    circuit_breaker_cooldown_seconds: float = Field(default=30.0, ge=0.1, le=600.0)
    max_file_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    allowed_extensions: tuple[str, ...] = (".csv", ".xlsx", ".json", ".txt", ".md", ".pdf")

    # Persistence
    runs_dir: str = Field(default=str(DEFAULT_RUNS_DIR))


def _parse_dotenv_file(path: Path) -> dict[str, str]:
    """Read KEY=VALUE pairs from a .env file without mutating os.environ."""
    result: dict[str, str] = {}
    if not path.is_file():
        return result
    try:
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and value:
                result[key] = value
    except OSError:
        return {}
    return result


def resolve_gemini_api_key(config: Optional[AuditConfig] = None) -> tuple[Optional[str], str]:
    """Resolve Gemini API key safely from env or fallback .env file.

    Returns:
        (api_key_or_none, source_label) — source_label never contains the secret.
    """
    env_candidates = (
        "GEMINI_API_KEY",
        "GOOGLE_API_FREE_KEY",
        "GOOGLE_API_TIER_KEY",
        "GOOGLE_API_KEY",
    )
    for var in env_candidates:
        val = os.environ.get(var, "").strip()
        if val:
            return val, f"env:{var}"

    fallback_paths: list[Path] = []
    local_env = Path.cwd() / ".env"
    if local_env.is_file():
        fallback_paths.append(local_env)
    fallback_path = Path(config.gemini_env_fallback_path) if config else DEFAULT_GEMINI_ENV_PATH
    if fallback_path not in fallback_paths:
        fallback_paths.append(fallback_path)

    for candidate_path in fallback_paths:
        dotenv_values = _parse_dotenv_file(candidate_path)
        for var in ("GOOGLE_API_FREE_KEY", "GEMINI_API_KEY", "GOOGLE_API_TIER_KEY", "GOOGLE_API_KEY"):
            val = dotenv_values.get(var, "").strip()
            if val:
                return val, f"dotenv:{var}"

    return None, "none"
