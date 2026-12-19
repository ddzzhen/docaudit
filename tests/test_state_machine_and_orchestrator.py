"""Unit tests for explicit FSM transitions, checkpoints, and orchestrator replay."""

from __future__ import annotations

from pathlib import Path

import pytest

from docaudit.config import AuditConfig
from docaudit.orchestrator import AuditOrchestrator
from docaudit.schemas import AuditStage
from docaudit.state_machine import (
    AuditStateMachine,
    CheckpointManager,
    InvalidStateTransitionError,
    validate_run_id,
)


def test_fsm_enforces_valid_transitions() -> None:
    fsm = AuditStateMachine()
    assert fsm.stage == AuditStage.INIT

    with pytest.raises(InvalidStateTransitionError):
        fsm.transition(AuditStage.REPORT)

    fsm.transition(AuditStage.INGEST)
    fsm.transition(AuditStage.MATCH)
    fsm.transition(AuditStage.AUDIT)
    fsm.transition(AuditStage.REPORT)
    fsm.transition(AuditStage.COMPLETED)
    assert fsm.history == [
        AuditStage.INIT,
        AuditStage.INGEST,
        AuditStage.MATCH,
        AuditStage.AUDIT,
        AuditStage.REPORT,
        AuditStage.COMPLETED,
    ]


def test_orchestrator_checkpoints_and_replay(
    audit_config: AuditConfig, anomaly_dataset_files: list[Path]
) -> None:
    orch = AuditOrchestrator(audit_config)
    report1 = orch.run_audit(anomaly_dataset_files, run_id="run-replay-test")

    assert report1.final_stage == AuditStage.COMPLETED
    assert report1.evidence_integrity_verified is True

    saved_stages = orch.checkpoint_manager.list_stages("run-replay-test")
    assert saved_stages == [
        AuditStage.INIT,
        AuditStage.INGEST,
        AuditStage.MATCH,
        AuditStage.AUDIT,
        AuditStage.REPORT,
    ]

    # Replay from AUDIT checkpoint without re-running INGEST/MATCH
    report2 = orch.replay_from_checkpoint("run-replay-test", from_stage=AuditStage.AUDIT)
    assert report2.run_id == "run-replay-test"
    assert report2.metadata.get("replayed_from") == "audit"
    assert report2.metrics.total_findings == report1.metrics.total_findings
    assert report2.metrics.total_financial_exposure == report1.metrics.total_financial_exposure
    assert report2.evidence_integrity_verified is True
    assert any(t.action == "replay_restore" for t in report2.agent_trace)


def test_checkpoint_manager_blocks_unsafe_run_ids(tmp_path: Path) -> None:
    mgr = CheckpointManager(tmp_path / "runs")
    assert validate_run_id("run-abc_123.v1") == "run-abc_123.v1"

    for bad in ("", "../etc", "a/b", "a\\b", "run..escape", "bad id with spaces"):
        with pytest.raises(ValueError):
            mgr.load_report_json(bad)
        with pytest.raises(ValueError):
            mgr.save(bad, AuditStage.INIT, {})
