"""FastAPI application exposing DocAudit REST API and interactive Audit Workbench UI."""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from docaudit import __version__
from docaudit.agents.report import render_markdown_report
from docaudit.config import AuditConfig, resolve_gemini_api_key
from docaudit.guardrails import GuardrailError, SecurityGuard
from docaudit.orchestrator import AuditOrchestrator
from docaudit.sample_data import (
    generate_clean_baseline_dataset,
    generate_enterprise_anomaly_dataset,
)
from docaudit.schemas import AuditStage

STATIC_DIR = Path(__file__).resolve().parent / "static"
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SAMPLES_DIR = PROJECT_ROOT / "data" / "samples"


class DemoRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: Literal["enterprise_p2p_anomalies", "clean_baseline"] = "enterprise_p2p_anomalies"
    enable_llm: bool = Field(default=False)


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_stage: Literal["ingest", "match", "audit", "report"] = "audit"
    enable_llm: Optional[bool] = None


def _ensure_samples_dir() -> Path:
    """Resolve or generate sample datasets safely across dev, wheel, Docker, and serverless."""
    candidates: list[Path] = []
    env_samples = os.environ.get("DOCAUDIT_SAMPLES_DIR", "").strip()
    if env_samples:
        candidates.append(Path(env_samples))

    cwd_samples = Path.cwd() / "data" / "samples"
    if (cwd_samples / "enterprise_p2p_anomalies" / "purchase_orders.xlsx").is_file() and (
        cwd_samples / "clean_baseline" / "clean_purchase_orders.csv"
    ).is_file():
        return cwd_samples

    if (PROJECT_ROOT / "pyproject.toml").is_file():
        candidates.append(DEFAULT_SAMPLES_DIR)

    candidates.append(Path(tempfile.gettempdir()) / "docaudit_samples")

    for target in candidates:
        try:
            anomaly_dir = target / "enterprise_p2p_anomalies"
            clean_dir = target / "clean_baseline"
            if not (anomaly_dir / "purchase_orders.xlsx").is_file():
                generate_enterprise_anomaly_dataset(anomaly_dir)
            if not (clean_dir / "clean_purchase_orders.csv").is_file():
                generate_clean_baseline_dataset(clean_dir)
            return target
        except OSError:
            continue

    fallback = Path(tempfile.mkdtemp(prefix="docaudit_samples_"))
    generate_enterprise_anomaly_dataset(fallback / "enterprise_p2p_anomalies")
    generate_clean_baseline_dataset(fallback / "clean_baseline")
    return fallback


def create_app(config: Optional[AuditConfig] = None) -> FastAPI:
    base_config = config or AuditConfig()
    orchestrator = AuditOrchestrator(base_config)
    samples_root = _ensure_samples_dir()

    app = FastAPI(
        title="DocAudit — Multi-Agent Enterprise Document Audit API",
        version=__version__,
        description=(
            "Multi-agent enterprise document & operations audit system with 3-way reconciliation, "
            "anomaly detection, cell-level evidence provenance, FSM checkpoints, and guardrails."
        ),
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html_path = STATIC_DIR / "index.html"
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))

    @app.get("/demo.mp4")
    def demo_video() -> FileResponse:
        return FileResponse(STATIC_DIR / "demo.mp4", media_type="video/mp4")

    @app.get("/api/health")
    def health() -> dict[str, object]:
        api_key, key_source = resolve_gemini_api_key(base_config)
        return {
            "status": "ok",
            "version": __version__,
            "llm_key_available": bool(api_key),
            "llm_key_source": key_source,
            "gemini_model": base_config.gemini_model,
            "zero_cost_rule_fallback": True,
        }

    @app.get("/api/datasets")
    def list_datasets() -> list[dict[str, object]]:
        return [
            {
                "id": "enterprise_p2p_anomalies",
                "name": "Enterprise Q4 P2P Audit Pack (Anomalies)",
                "description": (
                    "Multi-format Purchase Orders (.xlsx), Vendor Invoices (.csv), and Bank Statement "
                    "(.json) covering duplicate payments, unit price deviation, quantity & amount "
                    "mismatches, arithmetic errors, missing tax ID, future dates, and unapproved spend."
                ),
                "files": ["purchase_orders.xlsx", "vendor_invoices.csv", "bank_statement.json"],
            },
            {
                "id": "clean_baseline",
                "name": "Clean 3-Way Match Baseline (0 Findings)",
                "description": (
                    "Fully compliant Purchase Orders, Vendor Invoices, and Bank Statements demonstrating "
                    "clean 3-way reconciliation with zero false positives."
                ),
                "files": ["clean_purchase_orders.csv", "clean_vendor_invoices.csv", "clean_bank_statement.json"],
            },
        ]

    @app.post("/api/runs/demo")
    def run_demo(req: DemoRunRequest) -> dict[str, object]:
        dataset_dir = samples_root / req.dataset_id
        files = sorted(p for p in dataset_dir.iterdir() if p.is_file())
        if not files:
            raise HTTPException(status_code=404, detail=f"Dataset {req.dataset_id} not found")

        run_cfg = base_config.model_copy(update={"enable_llm": req.enable_llm})
        run_orch = AuditOrchestrator(
            run_cfg,
            checkpoint_manager=orchestrator.checkpoint_manager,
        )
        report = run_orch.run_audit(files, metadata={"dataset_id": req.dataset_id, "source": "demo"})
        orchestrator._reports_cache[report.run_id] = report
        return report.model_dump(mode="json")

    @app.post("/api/runs/upload")
    async def run_upload(
        files: list[UploadFile] = File(...),
        enable_llm: bool = Form(default=False),
    ) -> dict[str, object]:
        if not files:
            raise HTTPException(status_code=400, detail="Please upload at least one document")

        upload_dir = Path(base_config.runs_dir) / f"uploads-{uuid.uuid4().hex[:8]}"
        try:
            upload_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            upload_dir = Path(tempfile.mkdtemp(prefix="docaudit_upload_"))

        saved_paths: list[Path] = []
        for uf in files:
            safe_name = os.path.basename(uf.filename or "document.csv")
            if not safe_name or safe_name in {".", ".."}:
                raise HTTPException(status_code=400, detail="Invalid filename")
            content = await uf.read()
            if len(content) > base_config.max_file_size_bytes:
                raise HTTPException(status_code=413, detail=f"File {safe_name} exceeds size limit")
            dest = upload_dir / safe_name
            dest.write_bytes(content)
            try:
                SecurityGuard.validate_file(
                    dest,
                    allowed_extensions=base_config.allowed_extensions,
                    max_size_bytes=base_config.max_file_size_bytes,
                )
            except GuardrailError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            saved_paths.append(dest)

        run_cfg = base_config.model_copy(update={"enable_llm": enable_llm})
        run_orch = AuditOrchestrator(
            run_cfg,
            checkpoint_manager=orchestrator.checkpoint_manager,
        )
        try:
            report = run_orch.run_audit(saved_paths, metadata={"source": "upload"})
        except GuardrailError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        orchestrator._reports_cache[report.run_id] = report
        return report.model_dump(mode="json")

    @app.get("/api/runs")
    def list_runs() -> list[dict[str, object]]:
        return orchestrator.list_runs()

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, object]:
        try:
            report = orchestrator.get_report(run_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if report is None:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        return report.model_dump(mode="json")

    @app.post("/api/runs/{run_id}/replay")
    def replay_run(run_id: str, req: ReplayRequest) -> dict[str, object]:
        enable_llm = base_config.enable_llm if req.enable_llm is None else req.enable_llm
        run_cfg = base_config.model_copy(update={"enable_llm": enable_llm})
        run_orch = AuditOrchestrator(
            run_cfg,
            checkpoint_manager=orchestrator.checkpoint_manager,
        )
        try:
            report = run_orch.replay_from_checkpoint(run_id, from_stage=AuditStage(req.from_stage))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (GuardrailError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        orchestrator._reports_cache[report.run_id] = report
        return report.model_dump(mode="json")

    @app.get("/api/runs/{run_id}/report.md", response_class=PlainTextResponse)
    def get_markdown_report(run_id: str) -> PlainTextResponse:
        try:
            report = orchestrator.get_report(run_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if report is None:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        return PlainTextResponse(
            content=render_markdown_report(report),
            media_type="text/markdown; charset=utf-8",
        )

    return app


app = create_app()
