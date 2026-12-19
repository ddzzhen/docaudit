"""Multi-agent AuditOrchestrator driving FSM, checkpoints, guardrails, and replay."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Iterable, Optional

from docaudit.agents.audit import AuditAgent
from docaudit.agents.base import AgentBlackboard, BaseAgent
from docaudit.agents.ingest import IngestAgent
from docaudit.agents.match import MatchAgent
from docaudit.agents.report import ReportAgent
from docaudit.config import AuditConfig
from docaudit.guardrails import (
    CircuitBreaker,
    SecurityGuard,
    TokenBucketRateLimiter,
    execute_with_guardrails,
)
from docaudit.llm import GeminiAuditEnricher
from docaudit.schemas import AuditReport, AuditStage
from docaudit.state_machine import AuditStateMachine, CheckpointManager, STAGE_ORDER


class AuditOrchestrator:
    """Coordinates Ingest -> Match -> Audit -> Report agents with FSM & checkpoints."""

    def __init__(
        self,
        config: Optional[AuditConfig] = None,
        *,
        llm_enricher: Optional[GeminiAuditEnricher] = None,
        checkpoint_manager: Optional[CheckpointManager] = None,
    ) -> None:
        self.config = config or AuditConfig()
        self.checkpoint_manager = checkpoint_manager or CheckpointManager(self.config.runs_dir)
        self.rate_limiter = TokenBucketRateLimiter(rate_per_minute=self.config.rate_limit_rpm)
        self.circuit_breaker = CircuitBreaker(
            failure_threshold=self.config.circuit_breaker_threshold,
            cooldown_seconds=self.config.circuit_breaker_cooldown_seconds,
        )
        self.llm_enricher = llm_enricher or GeminiAuditEnricher(
            self.config,
            rate_limiter=self.rate_limiter,
            circuit_breaker=self.circuit_breaker,
        )

        self.ingest_agent = IngestAgent()
        self.match_agent = MatchAgent()
        self.audit_agent = AuditAgent(llm_enricher=self.llm_enricher)
        self.report_agent = ReportAgent()

        self._stage_agents: dict[AuditStage, BaseAgent] = {
            AuditStage.INGEST: self.ingest_agent,
            AuditStage.MATCH: self.match_agent,
            AuditStage.AUDIT: self.audit_agent,
            AuditStage.REPORT: self.report_agent,
        }
        self._reports_cache: dict[str, AuditReport] = {}

    def run_audit(
        self,
        input_files: Iterable[str | Path],
        *,
        run_id: Optional[str] = None,
        metadata: Optional[dict[str, object]] = None,
    ) -> AuditReport:
        """Run a full multi-agent audit from INIT to COMPLETED/DEGRADED."""
        rid = run_id or f"run-{uuid.uuid4().hex[:10]}"
        files = [Path(p) for p in input_files]
        if not files:
            raise ValueError("At least one input file is required to run an audit")

        blackboard = AgentBlackboard(
            run_id=rid,
            config=self.config,
            input_files=files,
            metadata=dict(metadata or {}),
        )
        fsm = AuditStateMachine(AuditStage.INIT)
        ckpt_init = self.checkpoint_manager.save(rid, AuditStage.INIT, blackboard.to_checkpoint_payload())
        blackboard.checkpoints.append(ckpt_init)

        return self._execute_from_stage(
            blackboard=blackboard,
            fsm=fsm,
            start_stage=AuditStage.INGEST,
        )

    def replay_from_checkpoint(
        self,
        run_id: str,
        *,
        from_stage: AuditStage = AuditStage.AUDIT,
    ) -> AuditReport:
        """Resume/replay an existing audit run from a previously persisted checkpoint."""
        SecurityGuard.validate_action("replay")
        if from_stage not in self._stage_agents:
            raise ValueError(f"Cannot replay from stage {from_stage.value!r}")

        stage_idx = STAGE_ORDER.index(from_stage)
        prev_stage = STAGE_ORDER[stage_idx - 1]
        payload = self.checkpoint_manager.load(run_id, prev_stage)
        if payload is None:
            raise FileNotFoundError(
                f"No checkpoint found for run_id={run_id!r} at prerequisite stage {prev_stage.value!r}"
            )

        blackboard = AgentBlackboard.from_checkpoint_payload(payload, self.config)
        blackboard.metadata["replayed_from"] = from_stage.value
        blackboard.add_trace(
            stage=prev_stage,
            agent="Orchestrator",
            action="replay_restore",
            status="ok",
            duration_ms=0.0,
            details=f"Restored checkpoint '{prev_stage.value}' and replaying from '{from_stage.value}'",
        )

        fsm = AuditStateMachine(prev_stage)
        return self._execute_from_stage(
            blackboard=blackboard,
            fsm=fsm,
            start_stage=from_stage,
        )

    def get_report(self, run_id: str) -> Optional[AuditReport]:
        if run_id in self._reports_cache:
            return self._reports_cache[run_id]
        raw = self.checkpoint_manager.load_report_json(run_id)
        if raw:
            report = AuditReport.model_validate_json(raw)
            self._reports_cache[run_id] = report
            return report
        return None

    def list_runs(self) -> list[dict[str, object]]:
        summaries: list[dict[str, object]] = []
        seen: set[str] = set()
        for rid, rep in self._reports_cache.items():
            seen.add(rid)
            summaries.append(self._summarize_report(rep))

        base = self.checkpoint_manager.base_dir
        if base.is_dir():
            for run_dir in sorted(base.iterdir(), reverse=True):
                if not run_dir.is_dir() or run_dir.name in seen:
                    continue
                rep = self.get_report(run_dir.name)
                if rep:
                    seen.add(run_dir.name)
                    summaries.append(self._summarize_report(rep))

        summaries.sort(key=lambda x: str(x["generated_at"]), reverse=True)
        return summaries

    @staticmethod
    def _summarize_report(rep: AuditReport) -> dict[str, object]:
        return {
            "run_id": rep.run_id,
            "generated_at": rep.generated_at.isoformat(),
            "mode": rep.mode,
            "final_stage": rep.final_stage.value,
            "total_documents": rep.metrics.total_documents,
            "total_findings": rep.metrics.total_findings,
            "total_financial_exposure": rep.metrics.total_financial_exposure,
            "duration_ms": rep.metrics.duration_ms,
        }

    def _execute_from_stage(
        self,
        *,
        blackboard: AgentBlackboard,
        fsm: AuditStateMachine,
        start_stage: AuditStage,
    ) -> AuditReport:
        started = time.perf_counter()
        pipeline_stages = [
            AuditStage.INGEST,
            AuditStage.MATCH,
            AuditStage.AUDIT,
            AuditStage.REPORT,
        ]
        start_index = pipeline_stages.index(start_stage)

        for stage in pipeline_stages[start_index:]:
            agent = self._stage_agents[stage]
            fsm.transition(stage)
            SecurityGuard.validate_action(agent.action, telemetry=blackboard.telemetry)
            try:
                execute_with_guardrails(
                    lambda a=agent: a.run(blackboard),
                    timeout_seconds=self.config.tool_timeout_seconds,
                    max_retries=self.config.tool_max_retries,
                    base_backoff_seconds=0.05,
                    rate_limiter=self.rate_limiter,
                    telemetry=blackboard.telemetry,
                )
            except Exception as exc:
                fsm.transition(AuditStage.FAILED)
                blackboard.add_trace(
                    stage=stage,
                    agent=agent.name,
                    action=agent.action,
                    status="error",
                    duration_ms=(time.perf_counter() - started) * 1000,
                    details=f"Stage failed: {exc}",
                )
                self.checkpoint_manager.save(
                    blackboard.run_id, AuditStage.FAILED, blackboard.to_checkpoint_payload()
                )
                raise

            ckpt = self.checkpoint_manager.save(
                blackboard.run_id, stage, blackboard.to_checkpoint_payload()
            )
            blackboard.checkpoints.append(ckpt)

        final_stage = (
            AuditStage.DEGRADED
            if blackboard.mode == "degraded_rule_fallback"
            else AuditStage.COMPLETED
        )
        fsm.transition(final_stage)
        total_ms = (time.perf_counter() - started) * 1000
        report = self.report_agent.build_report(
            blackboard,
            final_stage=final_stage,
            total_duration_ms=total_ms,
        )
        self._reports_cache[report.run_id] = report
        self.checkpoint_manager.save_report(report.run_id, report.model_dump_json(indent=2))
        return report
