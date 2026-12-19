"""Shared pytest fixtures for DocAudit tests."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from docaudit.config import AuditConfig
from docaudit.sample_data import (
    generate_clean_baseline_dataset,
    generate_enterprise_anomaly_dataset,
)


@pytest.fixture()
def audit_config(tmp_path: Path) -> AuditConfig:
    return AuditConfig(
        enable_llm=False,
        audit_reference_date=date(2026, 12, 19),
        fiscal_period_start=date(2026, 1, 1),
        fiscal_period_end=date(2026, 12, 31),
        runs_dir=str(tmp_path / "runs"),
    )


@pytest.fixture()
def anomaly_dataset_files(tmp_path: Path) -> list[Path]:
    return generate_enterprise_anomaly_dataset(tmp_path / "anomalies")


@pytest.fixture()
def clean_dataset_files(tmp_path: Path) -> list[Path]:
    return generate_clean_baseline_dataset(tmp_path / "clean")
