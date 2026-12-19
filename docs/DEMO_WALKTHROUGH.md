# DocAudit — Technical Walkthrough Video Kit (Zyrelyx Global AI Hackathon)

This guide provides ready-to-record assets, exact commands, and a 2.5–3 minute shot-by-shot technical walkthrough storyboard for the **Execution & Demo Clarity (15%)** judging criterion.

## Pre-Generated Demo Assets

- Sample Markdown audit report (15 findings, `$26,610.00` exposure, 100% verified cell pointers): [`docs/demo_assets/sample_audit_report.md`](./demo_assets/sample_audit_report.md)
- Sample strict-schema JSON audit report: [`docs/demo_assets/sample_audit_report.json`](./demo_assets/sample_audit_report.json)
- Built-in multi-format datasets:
  - `data/samples/enterprise_p2p_anomalies/` (`purchase_orders.xlsx`, `vendor_invoices.csv`, `bank_statement.json`)
  - `data/samples/clean_baseline/` (`clean_purchase_orders.csv`, `clean_vendor_invoices.csv`, `clean_bank_statement.json`)

## Recording Setup (1920x1080, 30fps)

```bash
cd competitions/zyrelyx-docaudit
.venv/bin/docaudit serve --host 127.0.0.1 --port 8000
# Open http://127.0.0.1:8000 in a clean browser window (100% zoom)
```

Optional terminal overlay commands for technical proof:

```bash
# 1. Automated test suite (unit + guardrail + FSM + API + E2E)
.venv/bin/pytest -v

# 2. CLI audit run with deterministic 0-cost rule engine
.venv/bin/docaudit run \
  data/samples/enterprise_p2p_anomalies/purchase_orders.xlsx \
  data/samples/enterprise_p2p_anomalies/vendor_invoices.csv \
  data/samples/enterprise_p2p_anomalies/bank_statement.json \
  --no-llm
```

---

## Shot-by-Shot Technical Walkthrough Storyboard (2 min 45 sec)

### Scene 1 — Problem & Value Proposition (0:00 – 0:25)
- **Visual**: Open `http://127.0.0.1:8000` (DocAudit Workbench header & empty state) + quick flash of `docs/ARCHITECTURE.md` pipeline diagram.
- **Narration (EN)**:
  > "Enterprise finance teams lose millions every year to duplicate vendor payments, contract price creep, and unapproved invoices buried across Excel, CSV, and bank statements. Generic LLM wrappers hallucinate numbers and can't prove where a finding came from. **DocAudit** is a production-grade neuro-symbolic multi-agent audit system that performs 3-way Procure-to-Pay reconciliation with 100% cell-level evidence provenance."
- **中文提示**：展示首页与总体架构图，突出「不是薄壳 LLM Wrapper，而是零幻觉神经-符号多智能体审计系统」。

### Scene 2 — Architecture, FSM & Guardrails (0:25 – 0:55)
- **Visual**: Show `docs/ARCHITECTURE.md` Mermaid diagrams (4-Agent Blackboard Pipeline + Explicit FSM) and briefly highlight `src/docaudit/orchestrator.py` and `src/docaudit/guardrails.py`.
- **Narration (EN)**:
  > "Under the hood, four specialized agents—Ingest, Match, Audit, and Report—collaborate over a shared blackboard coordinated by an explicit Finite State Machine: `INIT -> INGEST -> MATCH -> AUDIT -> REPORT -> COMPLETED` or `DEGRADED`. Every stage writes a SHA-256 hashed JSON checkpoint for deterministic replay. Execution is wrapped in timeouts, exponential-backoff retries, a token-bucket rate limiter, a circuit breaker, strict Pydantic v2 `extra='forbid'` schemas, and a read-only security guardrail."
- **中文提示**：强调 35% 工程深度权重——显式 FSM、SHA-256 检查点、限流/熔断/重试/安全白名单/严格 Schema。

### Scene 3 — Live Multi-Format Audit & Cell-Level Evidence Highlighting (0:55 – 1:45)
- **Visual**:
  1. Click **Run Enterprise Anomaly Demo** in the Workbench.
  2. Show the FSM progress strip turning green and KPIs updating: **15 findings**, **$26,610.00 exposure**, **100% Evidence Verified**.
  3. Click an evidence chip on a Unit Price Deviation finding (e.g., `vendor_invoices.csv ! G5`) -> right-hand table jumps to `vendor_invoices.csv` and highlights cell `G5` (`540.00`).
  4. Click an evidence chip on Missing Tax ID (`vendor_invoices.csv ! D8`) -> highlights the exact blank cell `D8`.
  5. Filter findings by `CRITICAL` severity (duplicate payment & unapproved bank disbursement).
- **Narration (EN)**:
  > "Let's run the Enterprise Q4 P2P pack—an Excel PO workbook, a CSV invoice ledger, and a JSON bank statement. In under 50 milliseconds in deterministic mode—or ~4 seconds with optional Gemini hybrid enrichment—DocAudit detects 15 verified anomalies totaling $26,610 in exposure across 10 rule categories. Every finding carries verified cell pointers checked by `EvidenceIntegrityValidator`. Clicking `vendor_invoices.csv ! G5` jumps straight to the overbilled unit price; clicking `D8` pinpoints the exact missing vendor tax ID cell."
- **中文提示**：核心高光时刻！务必慢速演示点击证据芯片后右侧原表自动切换标签页并高亮精确单元格（`G5`、`D8`）。

### Scene 4 — Checkpoint Replay, Graceful Degradation & Zero False Positives (1:45 – 2:20)
- **Visual**:
  1. Click **Replay from Audit Checkpoint** -> show replay trace (`replayed_from: audit`) executing without re-ingesting files.
  2. Click **Export Markdown** -> preview formatted audit report with evidence coordinates.
  3. Click **Run Clean Baseline** -> show **0 findings**, **$0.00 exposure**, **2 clean 3-way matches**.
- **Narration (EN)**:
  > "Because every stage is checkpointed, auditors can replay directly from the `AUDIT` stage—for example, toggling Gemini enrichment or adjusting tolerances—without re-ingesting documents. If the LLM API fails, times out, or returns a hallucinated JSON field, `SchemaGuard` blocks it and seamlessly degrades to our zero-cost deterministic rule engine. And on a compliant baseline dataset, DocAudit achieves 0 false positives."
- **中文提示**：依次演示「检查点重放」「Markdown 导出」「零误报基线集」。

### Scene 5 — Verification, Disclosure & Free-Tier Deployment (2:20 – 2:45)
- **Visual**: Terminal showing `.venv/bin/pytest -v` (**20 passed, 0 failed**) + quick pan over `render.yaml`, `vercel.json`, `Dockerfile`, and `README.md` library disclosure table.
- **Narration (EN)**:
  > "All 20 unit, guardrail, FSM, API, and end-to-end tests pass in about one second, and the non-editable wheel build is smoke-tested for container and serverless deployment. DocAudit ships with zero-cash free-tier configs for Render, Vercel, Fly.io, and Railway, with full third-party library and model disclosure in the README. Thanks for watching!"
- **中文提示**：展示 `pytest` 全绿终端截图与免费档部署配置文件，收尾。
