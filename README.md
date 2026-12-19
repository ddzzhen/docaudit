# DocAudit — Multi-Agent Enterprise Document & Operations Audit System

Zyrelyx Global AI Hackathon submission (2026-12-31 deadline) · MIT License

**DocAudit** is a production-grade neuro-symbolic multi-agent audit system for enterprise Procure-to-Pay (P2P) workflows. It ingests multi-format Purchase Orders (`.xlsx`/`.csv`), Vendor Invoices (`.csv`/`.md`/`.txt`/`.pdf`), and Bank Statements (`.json`), runs 3-way reconciliation and 10 categories of anomaly detection, enforces **100% verified cell-level evidence provenance**, and ships with an interactive FastAPI Audit Workbench plus zero-cash free-tier cloud deployment configs.

**DocAudit** 面向企业采购到付款（P2P）对账审计场景：自动解析多格式采购订单、供应商发票与银行付款流水，完成三单一致性核验、10 类财务/合规异常检测、**单元格级证据追溯**与结构化报告输出，并支持 0 成本纯规则自动降级与免费档一键云端部署。

## Judging Criteria Mapping (Zyrelyx Global AI Hackathon)

| Criterion | Weight | DocAudit Implementation |
|---|---:|---|
| Technical Architecture & Engineering Depth | 35% | 4 specialized agents (`Ingest`, `Match`, `Audit`, `Report`) + `AuditOrchestrator`, explicit Finite State Machine (FSM) with SHA-256 JSON checkpoints & stage replay, timeouts/exponential-backoff retries, token-bucket rate limiter, circuit breaker, `SecurityGuard` + `run_id` traversal protection, Pydantic v2 `extra="forbid"` strict schemas |
| Innovation & Originality | 25% | **Neuro-Symbolic Hybrid + Cell-Level Evidence Graph**: deterministic zero-hallucination verification core where every finding mandates `(doc_id, filename, page, sheet, row, col, cell_ref)` pointers 100% verified by `EvidenceIntegrityValidator`; interactive Workbench highlights exact source cells (including blank cells like `D8`) on click |
| Real-World Utility & Scalability | 25% | Solves real AP reconciliation leakage: multi-format ingestion (`.xlsx`/`.csv`/`.json`/`.md`/`.txt`/`.pdf`), vendor legal-suffix canonicalization, 3-way amount/quantity/date checks, duplicate payment & invoice detection, unit price deviation, arithmetic verification, missing fields, and date-bounds checks; runs at $0 cash cost |
| Execution & Demo Clarity | 15% | Zero-build FastAPI Audit Workbench, built-in Enterprise Anomaly Pack & Clean Zero-False-Positive Baseline, Markdown/JSON export, free-tier deployment templates (Render/Vercel/Fly.io/Railway/Docker), walkthrough video kit (`docs/DEMO_WALKTHROUGH.md`), and complete architecture/build reports |

## Architecture Overview

```text
Web UI / CLI / REST API
  └─▶ SecurityGuard (extension/size/traversal/action allowlist + secret redaction)
        └─▶ AuditOrchestrator (Explicit FSM + SHA-256 Checkpoints + Guardrails Executor)
              ├─▶ 1. IngestAgent  (.xlsx/.csv/.json/.md/.txt/.pdf -> Cell-Indexed Tables)
              ├─▶ 2. MatchAgent   (Vendor Canonicalization + PO <-> Invoice <-> Bank 3-Way Match)
              ├─▶ 3. AuditAgent   (10 Anomaly Rules + Optional Gemini Enricher / 0-Cost Fallback)
              └─▶ 4. ReportAgent  (EvidenceIntegrityValidator + SchemaGuard -> JSON / Markdown)
```

For full Mermaid architecture/FSM diagrams, guardrail specifications, and rule definitions (`RULE-M01`–`M04`, `RULE-A01`–`A06`), see [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md).

## Quickstart & Local Setup

### 1. Install dependencies (Python 3.11+, recommended Python 3.12 + `uv`)

```bash
cd competitions/zyrelyx-docaudit
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

Or with standard `pip`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Optional LLM configuration (skip for 0-cost deterministic mode):

```bash
cp .env.example .env
# Set GEMINI_API_KEY=... in .env (or export GEMINI_API_KEY / DOCAUDIT_ENV_FILE)
```

> If `GEMINI_API_KEY` is omitted, unreachable, or returns invalid JSON, DocAudit automatically falls back to `DeterministicEnricher` with zero downtime and $0 API cost.

### 2. Run the Full Test Suite (Unit + Guardrails + FSM + API + E2E)

```bash
.venv/bin/pytest -v
# Expected: 20 passed, 0 failed
```

### 3. Launch the Interactive Audit Workbench

```bash
.venv/bin/docaudit serve --host 0.0.0.0 --port 8000
# Open http://localhost:8000
```

Click **Run Enterprise Anomaly Demo** to execute the 4-agent pipeline, click any evidence chip (e.g., `vendor_invoices.csv ! G5` or `D8`) to highlight the exact source cell, click **Replay from Audit Checkpoint** to demonstrate deterministic checkpoint replay, or upload custom financial files.

### 4. CLI Usage

```bash
# Regenerate synthetic multi-format datasets in data/samples/
.venv/bin/docaudit generate-samples --out data/samples

# Run 0-cost deterministic rule engine and export JSON + Markdown reports
.venv/bin/docaudit run \
  data/samples/enterprise_p2p_anomalies/purchase_orders.xlsx \
  data/samples/enterprise_p2p_anomalies/vendor_invoices.csv \
  data/samples/enterprise_p2p_anomalies/bank_statement.json \
  --no-llm \
  --out-json report.json \
  --out-md report.md

# Run with optional Gemini hybrid enrichment (auto-degrades if key/network unavailable)
.venv/bin/docaudit run \
  data/samples/enterprise_p2p_anomalies/purchase_orders.xlsx \
  data/samples/enterprise_p2p_anomalies/vendor_invoices.csv \
  data/samples/enterprise_p2p_anomalies/bank_statement.json
```

## REST API Overview

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Interactive Audit Workbench UI |
| `GET` | `/api/health` | Health check & LLM readiness status (never exposes secrets) |
| `GET` | `/api/datasets` | List built-in synthetic audit datasets |
| `POST` | `/api/runs/demo` | Run built-in dataset (`dataset_id`, `enable_llm`) |
| `POST` | `/api/runs/upload` | Upload custom multi-format files & run audit (guarded) |
| `GET` | `/api/runs` | List completed audit runs |
| `GET` | `/api/runs/{run_id}` | Fetch strict-schema `AuditReport` JSON |
| `POST` | `/api/runs/{run_id}/replay` | Replay from checkpoint stage (`ingest`/`match`/`audit`/`report`) |
| `GET` | `/api/runs/{run_id}/report.md` | Export readable Markdown audit report |

## Free-Tier Deployment ($0 Cash Budget)

All 4 deployment targets work out of the box **without any LLM API key** (deterministic rule mode) and automatically enable Gemini hybrid enrichment when `GEMINI_API_KEY` is added in platform environment settings:

1. **Render Free Web Service (Recommended)**: Connect repository with Root Directory set to `competitions/zyrelyx-docaudit`; Render reads [`render.yaml`](./render.yaml) (`pip install -r requirements.txt && pip install --no-deps .` + `uvicorn docaudit.web.app:app --host 0.0.0.0 --port $PORT`, health check `/api/health`).
2. **Vercel Free Tier (Serverless ASGI)**: Import repository with Root Directory `competitions/zyrelyx-docaudit`; Vercel uses [`vercel.json`](./vercel.json) and [`api/index.py`](./api/index.py).
3. **Fly.io Free Tier**: Run `fly launch --config fly.toml --no-deploy && fly deploy` using [`Dockerfile`](./Dockerfile) and [`fly.toml`](./fly.toml) (256MB shared CPU, auto-stop enabled).
4. **Railway / Docker**: Build and deploy directly from [`Dockerfile`](./Dockerfile) and [`railway.json`](./railway.json).

## Third-Party Libraries, Frameworks & AI Models Disclosure

In compliance with hackathon disclosure rules, all external libraries, frameworks, and AI models used by DocAudit are listed below:

| Component | Package / Model | Verified Version | License | Purpose |
|---|---|---:|---|---|
| Web Framework | `fastapi` (with `starlette`) | `0.168.3` (`1.11.1`) | MIT / BSD-3-Clause | REST API, OpenAPI schema, ASGI routing |
| ASGI Server | `uvicorn[standard]` | `0.58.0` | BSD-3-Clause | Production HTTP/ASGI server |
| Strict Schema Validation | `pydantic` | `2.14.4` | MIT | `extra="forbid"` strict models & JSON validation |
| Excel Parser / Generator | `openpyxl` | `3.1.5` | MIT | `.xlsx` ingestion with cell coordinate preservation & sample generation |
| PDF Parser | `pypdf` | `5.9.0` | BSD-3-Clause | Text-based `.pdf` document ingestion |
| HTTP Client | `httpx` | `0.29.0` | BSD-3-Clause | Guarded REST calls to Gemini API & API test client |
| File Uploads | `python-multipart` | `0.0.37` | Apache-2.0 | FastAPI multipart form file upload parsing |
| Test Runner (Dev) | `pytest`, `pytest-asyncio` | `8.4.2`, `0.26.0` | MIT / Apache-2.0 | Unit, guardrail, FSM, API & E2E test suite |
| Frontend UI | Pure HTML5 / CSS3 / Vanilla JS | Built-in | MIT (Original) | Zero external JS/CSS CDN or npm frameworks |
| Optional LLM Enrichment | Google Gemini REST API (`gemini-3.1-flash-lite`) | REST `v1beta` | Google API Terms | Optional executive summary & root-cause synthesis; auto-degrades to deterministic rules (`Qwen` family is strictly excluded; Gemini / `gpt-6-luna` permitted per project model policy) |

## Documentation & Submission Assets

- Architecture Design: [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md)
- Build, Test & Compliance Report: [`docs/BUILD_REPORT.md`](./docs/BUILD_REPORT.md)
- Technical Walkthrough Video Kit & Storyboard: [`docs/DEMO_WALKTHROUGH.md`](./docs/DEMO_WALKTHROUGH.md)
- Pre-Generated Demo Reports: [`docs/demo_assets/sample_audit_report.md`](./docs/demo_assets/sample_audit_report.md), [`docs/demo_assets/sample_audit_report.json`](./docs/demo_assets/sample_audit_report.json)
- Model Policy: [`docs/MODEL_POLICY.md`](./docs/MODEL_POLICY.md)
- License: [`LICENSE`](./LICENSE)
