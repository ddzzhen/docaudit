"""Shared blackboard memory and base agent abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from docaudit.config import AuditConfig
from docaudit.guardrails import GuardrailTelemetry, SecurityGuard
from docaudit.schemas import (
    AgentTraceEntry,
    AuditFinding,
    AuditStage,
    CheckpointSummary,
    IngestedTable,
    MatchGroup,
    NormalizedRecord,
)


@dataclass
class AgentBlackboard:
    """Shared state and memory exchanged across DocAudit agents."""

    run_id: str
    config: AuditConfig
    input_files: list[Path] = field(default_factory=list)
    documents: list[IngestedTable] = field(default_factory=list)
    records: list[NormalizedRecord] = field(default_factory=list)
    match_groups: list[MatchGroup] = field(default_factory=list)
    findings: list[AuditFinding] = field(default_factory=list)
    trace: list[AgentTraceEntry] = field(default_factory=list)
    checkpoints: list[CheckpointSummary] = field(default_factory=list)
    telemetry: GuardrailTelemetry = field(default_factory=GuardrailTelemetry)
    mode: Literal["hybrid_llm", "rule_engine_only", "degraded_rule_fallback"] = "rule_engine_only"
    executive_summary: str = ""
    evidence_integrity_verified: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_trace(
        self,
        *,
        stage: AuditStage,
        agent: str,
        action: str,
        status: Literal["ok", "warning", "retried", "fallback", "blocked", "error"],
        duration_ms: float = 0.0,
        details: str = "",
    ) -> None:
        self.trace.append(
            AgentTraceEntry(
                timestamp=datetime.now(timezone.utc),
                stage=stage,
                agent=agent,
                action=action,
                status=status,
                duration_ms=round(max(0.0, duration_ms), 2),
                details=SecurityGuard.redact_secrets(details),
            )
        )

    def next_finding_id(self) -> str:
        return f"FND-{len(self.findings) + 1:03d}"

    def to_checkpoint_payload(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "input_files": [str(p) for p in self.input_files],
            "documents": [d.model_dump(mode="json") for d in self.documents],
            "records": [r.model_dump(mode="json") for r in self.records],
            "match_groups": [m.model_dump(mode="json") for m in self.match_groups],
            "findings": [f.model_dump(mode="json") for f in self.findings],
            "trace": [t.model_dump(mode="json") for t in self.trace],
            "mode": self.mode,
            "executive_summary": self.executive_summary,
            "evidence_integrity_verified": self.evidence_integrity_verified,
            "metadata": self.metadata,
        }

    @classmethod
    def from_checkpoint_payload(
        cls, payload: dict[str, Any], config: AuditConfig
    ) -> "AgentBlackboard":
        bb = cls(
            run_id=payload["run_id"],
            config=config,
            input_files=[Path(p) for p in payload.get("input_files", [])],
            documents=[IngestedTable.model_validate(d) for d in payload.get("documents", [])],
            records=[NormalizedRecord.model_validate(r) for r in payload.get("records", [])],
            match_groups=[MatchGroup.model_validate(m) for m in payload.get("match_groups", [])],
            findings=[AuditFinding.model_validate(f) for f in payload.get("findings", [])],
            trace=[AgentTraceEntry.model_validate(t) for t in payload.get("trace", [])],
            mode=payload.get("mode", "rule_engine_only"),
            executive_summary=payload.get("executive_summary", ""),
            evidence_integrity_verified=payload.get("evidence_integrity_verified", False),
            metadata=payload.get("metadata", {}),
        )
        return bb


class BaseAgent(ABC):
    """Abstract base class for specialized DocAudit agents."""

    name: str
    stage: AuditStage
    action: str

    @abstractmethod
    def run(self, blackboard: AgentBlackboard) -> None:
        """Execute agent logic, mutating blackboard in place."""
