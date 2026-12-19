"""Command-line interface for DocAudit."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

from docaudit.agents.report import render_markdown_report
from docaudit.config import AuditConfig
from docaudit.orchestrator import AuditOrchestrator
from docaudit.sample_data import (
    generate_clean_baseline_dataset,
    generate_enterprise_anomaly_dataset,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="docaudit",
        description="DocAudit: Multi-agent enterprise document & operations audit system",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate-samples", help="Generate synthetic multi-format P2P audit samples")
    gen.add_argument("--out", default="data/samples", help="Output directory for sample datasets")

    run_p = sub.add_parser("run", help="Run a multi-agent audit on input files")
    run_p.add_argument("files", nargs="+", help="Paths to PO/Invoice/Statement documents")
    run_p.add_argument("--no-llm", action="store_true", help="Disable Gemini LLM enrichment (pure 0-cost rule mode)")
    run_p.add_argument("--out-json", help="Optional output path for JSON audit report")
    run_p.add_argument("--out-md", help="Optional output path for Markdown audit report")

    srv = sub.add_parser("serve", help="Start the DocAudit FastAPI web service and interactive UI")
    srv.add_argument("--host", default="0.0.0.0")
    srv.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)

    if args.command == "generate-samples":
        base = Path(args.out)
        anomaly_files = generate_enterprise_anomaly_dataset(base / "enterprise_p2p_anomalies")
        clean_files = generate_clean_baseline_dataset(base / "clean_baseline")
        print(f"Generated {len(anomaly_files)} anomaly sample files in {base / 'enterprise_p2p_anomalies'}")
        print(f"Generated {len(clean_files)} clean baseline files in {base / 'clean_baseline'}")
        return 0

    if args.command == "run":
        cfg = AuditConfig(enable_llm=not args.no_llm)
        orch = AuditOrchestrator(cfg)
        report = orch.run_audit(args.files)
        md = render_markdown_report(report)
        if args.out_json:
            Path(args.out_json).write_text(report.model_dump_json(indent=2), encoding="utf-8")
        if args.out_md:
            Path(args.out_md).write_text(md, encoding="utf-8")
        print(
            f"[DocAudit] run_id={report.run_id} mode={report.mode} stage={report.final_stage.value} "
            f"findings={report.metrics.total_findings} exposure=${report.metrics.total_financial_exposure:,.2f} "
            f"evidence_verified={report.evidence_integrity_verified}"
        )
        return 0

    if args.command == "serve":
        uvicorn.run("docaudit.web.app:app", host=args.host, port=args.port, reload=False)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
