"""Explicit Finite State Machine (FSM) with JSON checkpoint persistence and replay."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from docaudit.schemas import AuditStage, CheckpointSummary

_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


def validate_run_id(run_id: str) -> str:
    """Validate run_id to prevent path traversal in checkpoint and report storage."""
    if (
        not run_id
        or ".." in run_id
        or "/" in run_id
        or "\\" in run_id
        or "\x00" in run_id
        or not _SAFE_RUN_ID_RE.match(run_id)
    ):
        raise ValueError(f"Invalid run_id: {run_id!r}")
    return run_id


class InvalidStateTransitionError(Exception):
    """Raised when attempting an illegal FSM transition."""


ALLOWED_TRANSITIONS: dict[AuditStage, frozenset[AuditStage]] = {
    AuditStage.INIT: frozenset({AuditStage.INGEST, AuditStage.FAILED}),
    AuditStage.INGEST: frozenset({AuditStage.MATCH, AuditStage.FAILED}),
    AuditStage.MATCH: frozenset({AuditStage.AUDIT, AuditStage.FAILED}),
    AuditStage.AUDIT: frozenset({AuditStage.REPORT, AuditStage.FAILED}),
    AuditStage.REPORT: frozenset({AuditStage.COMPLETED, AuditStage.DEGRADED, AuditStage.FAILED}),
    AuditStage.COMPLETED: frozenset(),
    AuditStage.DEGRADED: frozenset(),
    AuditStage.FAILED: frozenset({AuditStage.INGEST, AuditStage.MATCH, AuditStage.AUDIT, AuditStage.REPORT}),
}

STAGE_ORDER: tuple[AuditStage, ...] = (
    AuditStage.INIT,
    AuditStage.INGEST,
    AuditStage.MATCH,
    AuditStage.AUDIT,
    AuditStage.REPORT,
)


class AuditStateMachine:
    """Explicit state machine tracking audit lifecycle transitions."""

    def __init__(self, initial_stage: AuditStage = AuditStage.INIT) -> None:
        self.stage: AuditStage = initial_stage
        self.history: list[AuditStage] = [initial_stage]

    def transition(self, target: AuditStage) -> AuditStage:
        allowed = ALLOWED_TRANSITIONS.get(self.stage, frozenset())
        if target not in allowed:
            raise InvalidStateTransitionError(
                f"Illegal transition from {self.stage.value!r} to {target.value!r}; "
                f"allowed: {sorted(s.value for s in allowed)}"
            )
        self.stage = target
        self.history.append(target)
        return self.stage

    def can_transition(self, target: AuditStage) -> bool:
        return target in ALLOWED_TRANSITIONS.get(self.stage, frozenset())


class CheckpointManager:
    """Persists stage snapshots to disk (with in-memory fallback) for replayable execution."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)
        self._memory_store: dict[tuple[str, str], dict[str, Any]] = {}

    def _checkpoint_path(self, run_id: str, stage: AuditStage) -> Path:
        safe_id = validate_run_id(run_id)
        return self.base_dir / safe_id / "checkpoints" / f"{stage.value}.json"

    def save(
        self, run_id: str, stage: AuditStage, state_payload: dict[str, Any]
    ) -> CheckpointSummary:
        safe_id = validate_run_id(run_id)
        serialized = json.dumps(state_payload, sort_keys=True, default=str, ensure_ascii=False)
        payload_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]
        now = datetime.now(timezone.utc)
        envelope = {
            "run_id": safe_id,
            "stage": stage.value,
            "timestamp": now.isoformat(),
            "payload_hash": payload_hash,
            "payload": state_payload,
        }
        self._memory_store[(safe_id, stage.value)] = envelope

        saved_path: Optional[str] = None
        try:
            path = self._checkpoint_path(safe_id, stage)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(envelope, indent=2, default=str, ensure_ascii=False),
                encoding="utf-8",
            )
            saved_path = str(path)
        except OSError:
            # Graceful fallback for read-only serverless environments
            saved_path = None

        return CheckpointSummary(
            stage=stage,
            timestamp=now,
            payload_hash=payload_hash,
            path=saved_path,
        )

    def load(self, run_id: str, stage: AuditStage) -> Optional[dict[str, Any]]:
        safe_id = validate_run_id(run_id)
        path = self._checkpoint_path(safe_id, stage)
        if path.is_file():
            try:
                envelope = json.loads(path.read_text(encoding="utf-8"))
                return envelope.get("payload")
            except (OSError, json.JSONDecodeError):
                pass
        mem = self._memory_store.get((safe_id, stage.value))
        return mem.get("payload") if mem else None

    def list_stages(self, run_id: str) -> list[AuditStage]:
        safe_id = validate_run_id(run_id)
        found: set[AuditStage] = set()
        ckpt_dir = self.base_dir / safe_id / "checkpoints"
        if ckpt_dir.is_dir():
            for file in ckpt_dir.glob("*.json"):
                try:
                    found.add(AuditStage(file.stem))
                except ValueError:
                    continue
        for (rid, stage_str) in self._memory_store:
            if rid == safe_id:
                try:
                    found.add(AuditStage(stage_str))
                except ValueError:
                    continue
        return [s for s in STAGE_ORDER if s in found]

    def save_report(self, run_id: str, report_json: str) -> Optional[str]:
        safe_id = validate_run_id(run_id)
        try:
            path = self.base_dir / safe_id / "report.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(report_json, encoding="utf-8")
            return str(path)
        except OSError:
            return None

    def load_report_json(self, run_id: str) -> Optional[str]:
        safe_id = validate_run_id(run_id)
        path = self.base_dir / safe_id / "report.json"
        if path.is_file():
            try:
                return path.read_text(encoding="utf-8")
            except OSError:
                return None
        return None
