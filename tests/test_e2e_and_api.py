"""End-to-end pipeline and FastAPI REST API integration tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from docaudit.agents.report import render_markdown_report
from docaudit.config import AuditConfig
from docaudit.orchestrator import AuditOrchestrator
from docaudit.schemas import AuditReport, AuditStage
from docaudit.web.app import create_app


def test_e2e_full_pipeline_anomalies_and_clean(
    audit_config: AuditConfig,
    anomaly_dataset_files: list[Path],
    clean_dataset_files: list[Path],
) -> None:
    orch = AuditOrchestrator(audit_config)

    # 1. Anomaly dataset full flow
    report = orch.run_audit(anomaly_dataset_files)
    # Re-validate serialized JSON against strict AuditReport schema
    reloaded = AuditReport.model_validate_json(report.model_dump_json())
    assert reloaded.final_stage == AuditStage.COMPLETED
    assert reloaded.evidence_integrity_verified is True
    assert reloaded.metrics.total_documents == 3
    assert reloaded.metrics.total_findings >= 12
    assert reloaded.metrics.total_financial_exposure > 20000.0

    md = render_markdown_report(reloaded)
    assert "DocAudit Report" in md
    assert "purchase_orders.xlsx" in md
    assert "vendor_invoices.csv" in md
    assert "bank_statement.json" in md

    # 2. Clean baseline yields zero false positives
    clean_report = orch.run_audit(clean_dataset_files)
    assert clean_report.final_stage == AuditStage.COMPLETED
    assert clean_report.evidence_integrity_verified is True
    assert clean_report.metrics.total_findings == 0
    assert clean_report.metrics.matched_3way == 2
    assert clean_report.metrics.total_financial_exposure == 0.0


def test_fastapi_endpoints_end_to_end(audit_config: AuditConfig) -> None:
    app = create_app(audit_config)
    client = TestClient(app)

    # Workbench HTML UI
    r_ui = client.get("/")
    assert r_ui.status_code == 200
    assert "DocAudit Workbench" in r_ui.text

    # Health check (must not expose secrets)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    health_data = r_health.json()
    assert health_data["status"] == "ok"
    assert health_data["zero_cost_rule_fallback"] is True
    assert "AIza" not in r_health.text

    # Datasets listing
    r_ds = client.get("/api/datasets")
    assert r_ds.status_code == 200
    assert len(r_ds.json()) == 2

    # Run demo audit via API
    r_demo = client.post(
        "/api/runs/demo",
        json={"dataset_id": "enterprise_p2p_anomalies", "enable_llm": False},
    )
    assert r_demo.status_code == 200
    demo_report = AuditReport.model_validate(r_demo.json())
    assert demo_report.metrics.total_findings >= 12
    assert demo_report.evidence_integrity_verified is True

    # Fetch saved run & Markdown export
    r_get = client.get(f"/api/runs/{demo_report.run_id}")
    assert r_get.status_code == 200
    r_md = client.get(f"/api/runs/{demo_report.run_id}/report.md")
    assert r_md.status_code == 200
    assert demo_report.run_id in r_md.text

    # Replay from checkpoint via API
    r_replay = client.post(
        f"/api/runs/{demo_report.run_id}/replay",
        json={"from_stage": "audit", "enable_llm": False},
    )
    assert r_replay.status_code == 200
    assert r_replay.json()["metadata"]["replayed_from"] == "audit"

    # Custom file upload audit
    csv_po = b"po_number,vendor_name,quantity,unit_price,total_amount,po_date\nPO-1,Acme,2,100,200,2026-10-01\n"
    csv_inv = b"invoice_number,po_number,vendor_name,quantity,unit_price,total_amount,invoice_date\nINV-1,PO-1,Acme,2,150,300,2026-10-05\n"
    r_up = client.post(
        "/api/runs/upload",
        files=[
            ("files", ("purchase_orders.csv", csv_po, "text/csv")),
            ("files", ("vendor_invoices.csv", csv_inv, "text/csv")),
        ],
        data={"enable_llm": "false"},
    )
    assert r_up.status_code == 200
    up_report = AuditReport.model_validate(r_up.json())
    assert up_report.metrics.total_findings >= 2

    # Disallowed file type upload blocked by SecurityGuard
    r_bad = client.post(
        "/api/runs/upload",
        files=[("files", ("malware.exe", b"MZ...", "application/octet-stream"))],
        data={"enable_llm": "false"},
    )
    assert r_bad.status_code == 400

    # List runs reflects completed demo + upload audits
    r_list = client.get("/api/runs")
    assert r_list.status_code == 200
    assert len(r_list.json()) >= 2

    # Missing run returns 404; invalid run_id returns 400
    assert client.get("/api/runs/nonexistent-run-id").status_code == 404
    assert client.get("/api/runs/bad..run").status_code == 400


def test_vercel_asgi_entrypoint_and_static_ui() -> None:
    import importlib.util

    project_root = Path(__file__).resolve().parents[1]
    entrypoint = project_root / "api" / "index.py"
    spec = importlib.util.spec_from_file_location("docaudit_vercel_index", entrypoint)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    client = TestClient(mod.app)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_ui = client.get("/")
    assert r_ui.status_code == 200
    assert "DocAudit Workbench" in r_ui.text


def test_cli_run_and_generate_samples(tmp_path: Path) -> None:
    from docaudit.cli import main as cli_main

    sample_dir = tmp_path / "samples"
    assert cli_main(["generate-samples", "--out", str(sample_dir)]) == 0

    anomaly_dir = sample_dir / "enterprise_p2p_anomalies"
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    rc = cli_main(
        [
            "run",
            str(anomaly_dir / "purchase_orders.xlsx"),
            str(anomaly_dir / "vendor_invoices.csv"),
            str(anomaly_dir / "bank_statement.json"),
            "--no-llm",
            "--out-json",
            str(out_json),
            "--out-md",
            str(out_md),
        ]
    )
    assert rc == 0
    assert out_json.is_file()
    assert out_md.is_file()
    rep = AuditReport.model_validate_json(out_json.read_text(encoding="utf-8"))
    assert rep.evidence_integrity_verified is True
    assert rep.metrics.total_findings >= 12

