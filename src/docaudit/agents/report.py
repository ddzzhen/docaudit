"""ReportAgent: Evidence verification, structured report assembly, and Markdown rendering."""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timezone

from docaudit.agents.base import AgentBlackboard, BaseAgent
from docaudit.guardrails import EvidenceIntegrityValidator, SchemaGuard
from docaudit.schemas import (
    AuditReport,
    AuditStage,
    RunMetrics,
    Severity,
)

SEVERITY_RANK: dict[Severity, int] = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


class ReportAgent(BaseAgent):
    """Validates evidence integrity and assembles the schema-verified AuditReport."""

    name = "ReportAgent"
    stage = AuditStage.REPORT
    action = "report"

    def run(self, blackboard: AgentBlackboard) -> None:
        started = time.perf_counter()

        # Sort findings deterministically by severity then impact descending
        blackboard.findings.sort(
            key=lambda f: (SEVERITY_RANK.get(f.severity, 9), -f.financial_impact, f.rule_id, f.finding_id)
        )
        # Re-number cleanly after sorting so FND-001 is always highest priority
        blackboard.findings = [
            f.model_copy(update={"finding_id": f"FND-{idx:03d}"})
            for idx, f in enumerate(blackboard.findings, start=1)
        ]

        # Enforce 100% evidence pointer integrity (rejects hallucinated citations)
        verified = EvidenceIntegrityValidator.verify(
            blackboard.findings,
            blackboard.documents,
            telemetry=blackboard.telemetry,
        )
        blackboard.evidence_integrity_verified = verified

        blackboard.add_trace(
            stage=self.stage,
            agent=self.name,
            action="verify_evidence_and_assemble",
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000,
            details=(
                f"Verified {sum(len(f.evidence) for f in blackboard.findings)} cell-level "
                f"evidence pointer(s) across {len(blackboard.findings)} finding(s)"
            ),
        )

    @staticmethod
    def build_report(
        blackboard: AgentBlackboard,
        *,
        final_stage: AuditStage,
        total_duration_ms: float,
    ) -> AuditReport:
        by_sev: dict[str, int] = defaultdict(int)
        by_cat: dict[str, int] = defaultdict(int)
        exposure = 0.0
        for f in blackboard.findings:
            by_sev[f.severity.value] += 1
            by_cat[f.category.value] += 1
            exposure += f.financial_impact

        metrics = RunMetrics(
            total_documents=len(blackboard.documents),
            total_rows=sum(len(d.rows) for d in blackboard.documents),
            total_records=len(blackboard.records),
            matched_3way=sum(1 for m in blackboard.match_groups if m.status == "matched_3way"),
            matched_2way=sum(1 for m in blackboard.match_groups if m.status == "matched_2way"),
            discrepancy_groups=sum(1 for m in blackboard.match_groups if m.status == "discrepancy"),
            unmatched_groups=sum(1 for m in blackboard.match_groups if m.status == "unmatched"),
            total_findings=len(blackboard.findings),
            findings_by_severity=dict(by_sev),
            findings_by_category=dict(by_cat),
            total_financial_exposure=round(exposure, 2),
            llm_calls=blackboard.telemetry.llm_calls,
            llm_fallbacks=blackboard.telemetry.llm_fallbacks,
            retries=blackboard.telemetry.retries,
            guardrail_blocks=blackboard.telemetry.guardrail_blocks,
            duration_ms=round(max(0.0, total_duration_ms), 2),
        )

        payload = {
            "run_id": blackboard.run_id,
            "generated_at": datetime.now(timezone.utc),
            "mode": blackboard.mode,
            "final_stage": final_stage,
            "executive_summary": blackboard.executive_summary
            or "Audit completed with deterministic verification.",
            "metrics": metrics,
            "documents": blackboard.documents,
            "records": blackboard.records,
            "match_groups": blackboard.match_groups,
            "findings": blackboard.findings,
            "evidence_integrity_verified": blackboard.evidence_integrity_verified,
            "agent_trace": blackboard.trace,
            "checkpoints": blackboard.checkpoints,
            "metadata": blackboard.metadata,
        }
        return SchemaGuard.validate(AuditReport, payload, telemetry=blackboard.telemetry)


def render_markdown_report(report: AuditReport) -> str:
    """Render an AuditReport as a human-readable Markdown document with cell pointers."""
    lines: list[str] = [
        f"# DocAudit Report — `{report.run_id}`",
        "",
        f"- **Generated At**: {report.generated_at.isoformat()}",
        f"- **Execution Mode**: `{report.mode}`",
        f"- **Final FSM Stage**: `{report.final_stage.value}`",
        f"- **Evidence Integrity Verified**: `{report.evidence_integrity_verified}`",
        f"- **Duration**: `{report.metrics.duration_ms:.1f} ms`",
        "",
        "## Executive Summary",
        "",
        report.executive_summary,
        "",
        "## Key Metrics",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Documents Ingested | {report.metrics.total_documents} |",
        f"| Normalized Records | {report.metrics.total_records} |",
        f"| Clean 3-Way Matches | {report.metrics.matched_3way} |",
        f"| Discrepancy Groups | {report.metrics.discrepancy_groups} |",
        f"| Total Findings | {report.metrics.total_findings} |",
        f"| Gross Financial Exposure | ${report.metrics.total_financial_exposure:,.2f} |",
        f"| LLM Calls / Fallbacks | {report.metrics.llm_calls} / {report.metrics.llm_fallbacks} |",
        f"| Retries / Guardrail Blocks | {report.metrics.retries} / {report.metrics.guardrail_blocks} |",
        "",
        "## Audit Findings (Evidence-Linked)",
        "",
    ]

    if not report.findings:
        lines.append("_No anomalies detected._")
    else:
        for f in report.findings:
            lines.extend(
                [
                    f"### [{f.severity.value.upper()}] {f.finding_id}: {f.title}",
                    f"- **Rule / Category**: `{f.rule_id}` / `{f.category.value}`",
                    f"- **Description**: {f.description}",
                ]
            )
            if f.expected_value is not None or f.actual_value is not None:
                lines.append(
                    f"- **Expected vs Actual**: `{f.expected_value}` vs `{f.actual_value}`"
                )
            if f.financial_impact > 0:
                lines.append(f"- **Financial Impact**: `${f.financial_impact:,.2f}` ({f.currency})")
            if f.root_cause:
                lines.append(f"- **Root Cause**: {f.root_cause}")
            lines.append(f"- **Recommendation**: {f.recommendation}")
            lines.append("- **Evidence Pointers**:")
            for ptr in f.evidence:
                note = f" — {ptr.note}" if ptr.note else ""
                lines.append(
                    f"  - `{ptr.filename}` (sheet `{ptr.sheet}`, page {ptr.page}, "
                    f"cell `{ptr.cell_ref}` / row {ptr.row}, col {ptr.col} `{ptr.column_name}`): "
                    f"`{ptr.raw_value or '<blank>'}`{note}"
                )
            lines.append("")

    lines.extend(
        [
            "## 3-Way Match Summary",
            "",
            "| Match ID | Key | Vendor | POs | Invoices | Payments | Status | Confidence |",
            "|---|---|---|---:|---:|---:|---|---:|",
        ]
    )
    for mg in report.match_groups:
        lines.append(
            f"| {mg.match_id} | {mg.match_key} | {mg.vendor_canonical or '-'} | "
            f"{len(mg.po_record_ids)} | {len(mg.invoice_record_ids)} | "
            f"{len(mg.statement_record_ids)} | `{mg.status}` | {mg.confidence:.2f} |"
        )

    lines.extend(
        [
            "",
            "## Agent Execution Trace",
            "",
            "| Stage | Agent | Action | Status | Duration (ms) | Details |",
            "|---|---|---|---|---:|---|",
        ]
    )
    for tr in report.agent_trace:
        lines.append(
            f"| `{tr.stage.value}` | {tr.agent} | `{tr.action}` | `{tr.status}` | "
            f"{tr.duration_ms:.1f} | {tr.details} |"
        )
    lines.append("")
    return "\n".join(lines)
