# DocAudit 构建与验证报告 (BUILD_REPORT)

- **项目名称**：DocAudit — 多智能体企业文档/运营审计系统（Zyrelyx Global AI Hackathon）
- **构建日期**：2026-12-19
- **预算消耗**：$0.00（完全基于本地 Python 免费开源栈 + 可选 Gemini Free Tier Key + 0 成本纯规则降级）

## 1. 技术栈选型

| 层级 | 技术选型 | 选型理由 |
|---|---|---|
| 语言与运行时 | Python 3.12 (`uv` 虚拟环境管理) | 生态成熟、财务数据处理库完善、与免费档 PaaS 兼容性最佳 |
| Web 服务与 API | FastAPI + Uvicorn + Pydantic v2 | 原生 OpenAPI 文档、高性能 ASGI、Pydantic v2 `extra="forbid"` 提供零幻觉严格 Schema 校验 |
| 文档解析 | `openpyxl` (`.xlsx`)、`csv`、JSON、Markdown/TXT 解析器、`pypdf` (`.pdf`) | 轻量无重型系统依赖，保留精确页/表/行列单元格坐标 |
| LLM 增强与降级 | `httpx` 直连 Gemini REST API (`gemini-3.1-flash-lite`) + `DeterministicEnricher` | 复用 `/home/ddz/apps/gemini/.env` 的免费 Key；不可得/失败/Schema 违规时无缝降级至纯规则引擎 |
| 前端交互工作台 | 自包含零构建 HTML5 / CSS3 / Vanilla JS (`src/docaudit/web/static/index.html`) | 无需 Node 构建流水线，首屏极快；支持状态机可视化、筛选 Findings、点击证据芯片高亮原表单元格、检查点重放与报告导出 |
| 测试框架 | `pytest` + `fastapi.testclient.TestClient` | 覆盖单测、护栏边界测试、状态机重放测试与全链路 API 集成测试 |

## 2. 已交付架构与核心模块

项目根目录：`competitions/zyrelyx-docaudit/`

- **核心内核**：
  - `src/docaudit/config.py`：审计容差配置与安全密钥解析（优先环境变量，其次只读解析 `/home/ddz/apps/gemini/.env`，绝不回显密钥）。
  - `src/docaudit/schemas.py`：严格 Pydantic v2 契约（`StrictModel`、`EvidencePointer`、`IngestedTable`、`NormalizedRecord`、`MatchGroup`、`AuditFinding`、`LLMEnrichmentPayload`、`AuditReport`）。
  - `src/docaudit/guardrails.py`：令牌桶限流（`TokenBucketRateLimiter`）、熔断器（`CircuitBreaker`）、超时与指数退避重试（`execute_with_guardrails`）、安全护栏（`SecurityGuard`：动作白名单、文件安全校验、密钥脱敏）、`SchemaGuard` 与 `EvidenceIntegrityValidator`。
  - `src/docaudit/llm.py`：受护栏保护的 Gemini 客户端与零成本 `DeterministicEnricher`。
  - `src/docaudit/state_machine.py`：显式 FSM（`AuditStateMachine`）与 JSON 检查点持久化/重放管理器（`CheckpointManager`）。
- **多智能体流水线**：
  - `src/docaudit/agents/ingest.py` (`IngestAgent`)
  - `src/docaudit/agents/match.py` (`MatchAgent`)
  - `src/docaudit/agents/audit.py` (`AuditAgent`)
  - `src/docaudit/agents/report.py` (`ReportAgent` + `render_markdown_report`)
  - `src/docaudit/orchestrator.py` (`AuditOrchestrator`)
- **样例数据、CLI 与 Web 服务**：
  - `src/docaudit/sample_data.py` + 预生成的 `data/samples/enterprise_p2p_anomalies/`（`.xlsx` + `.csv` + `.json`）与 `data/samples/clean_baseline/`。
  - `src/docaudit/cli.py`：`docaudit generate-samples` / `docaudit run` / `docaudit serve`。
  - `src/docaudit/web/app.py` + `src/docaudit/web/static/index.html` + `api/index.py`。

## 3. 测试与端到端验证结果

### 3.1 pytest 自动化测试结果

执行命令：`.venv/bin/pytest -v`

- **结果**：**18 passed, 0 failed**（耗时 `0.77s`）
- **覆盖明细**：
  1. `tests/test_schemas_and_guardrails.py`（6 项）：Excel 单元格坐标转换、严格 Schema 拒绝幻觉字段、证据指针完整性正反校验、安全护栏动作白名单与非法/路径穿越/空文件拦截、API Key/Token 脱敏、限流/熔断/超时/瞬态重试。
  2. `tests/test_ingest_and_match.py`（4 项）：供应商名称规范化、多格式（XLSX/CSV/JSON/Markdown）摄取与精确单元格坐标校验、跨文档三单核验差异检测、Key-Value 文本与非法日期容错解析。
  3. `tests/test_anomaly_detection.py`（3 项）：全部 10 类核验与异常规则全覆盖（含空白 `vendor_tax_id` 精确定位至 `D8`）、无共享发票号的时间窗口近似重复付款检测、Mock Gemini 混合增强成功与幻觉字段自动降级回退验证。
  4. `tests/test_state_machine_and_orchestrator.py`（2 项）：FSM 非法状态转移拦截与合法状态链、检查点落盘与 `replay_from_checkpoint` 重放一致性验证。
  5. `tests/test_e2e_and_api.py`（3 项）：异常集与零误报干净基线端到端全流程、FastAPI 全端点（UI / Health / Datasets / Demo / Upload / Replay / Markdown 导出 / 非法 `.exe` 上传拦截）、CLI `generate-samples` 与 `run` 端到端验证。

### 3.2 端到端实测结果（纯规则模式 & 真实 Gemini 混合模式）

| 测试场景 | 执行模式 | 最终状态 | 检出 Findings | 识别财务敞口 | 证据校验 | 耗时 |
|---|---|---|---:|---:|---|---:|
| `enterprise_p2p_anomalies` (`--no-llm`) | `rule_engine_only` | `completed` | 15 | $26,610.00 | `True` (100%) | 42.1 ms |
| `clean_baseline` (`--no-llm`) | `rule_engine_only` | `completed` | 0（零误报） | $0.00 | `True` (100%) | <30 ms |
| `enterprise_p2p_anomalies`（真实 Gemini `gemini-3.1-flash-lite`，复用 `/home/ddz/apps/gemini/.env`） | `hybrid_llm` | `completed` | 15 | $26,610.00 | `True` (100%) | 3997.9 ms |
| 模拟不可用模型（404 降级验证） | `degraded_rule_fallback` | `degraded` | 15 | $26,610.00 | `True` (100%) | 4049.4 ms |

Vercel ASGI 入口验证：`import api.index` 导入成功（`DocAudit — Multi-Agent Enterprise Document Audit API`）。

## 4. 部署方式（0 现金预算免费档）

项目根目录已备齐以下开箱即用部署配置：

1. **Render Free Web Service**（`render.yaml`）：在 Render 创建 Blueprint 或 Web Service，指向 `competitions/zyrelyx-docaudit`，自动执行 `pip install -r requirements.txt && pip install --no-deps .` 与 `uvicorn docaudit.web.app:app --host 0.0.0.0 --port $PORT`，健康检查 `/api/health`。
2. **Vercel Free Tier**（`vercel.json` + `api/index.py`）：以 `competitions/zyrelyx-docaudit` 为 Root Directory 部署，所有路由自动转发至 FastAPI ASGI 入口。
3. **Fly.io Free Tier**（`Dockerfile` + `fly.toml`）：256MB 共享 CPU 免费实例，开启 `auto_stop_machines` 与 HTTPS。
4. **Railway / 任意 Docker 托管**（`Dockerfile` + `railway.json`）：单容器构建即跑。

> 注：以上所有部署方式在**未配置任何 LLM API Key** 时均可直接以 0 成本纯规则引擎模式完整运行；若在托管平台填入 `GEMINI_API_KEY`，即可自动启用 Gemini 混合语义增强。

## 5. 遗留问题与后续迭代建议

1. **云端实网部署链接**：本环境离线完成全部部署配置文件与 ASGI 入口验证，尚未推送至外部公网 Git 仓库并触发 Render/Vercel 实网发布；提交赛题前需执行一次 `git push` 并绑定 Render/Vercel 免费实例获取公开演示 URL。
2. **扫描件图片/复杂合并单元格 PDF OCR**：当前 `IngestAgent` 对文本型 PDF（`pypdf`）及表格文件（XLSX/CSV/JSON/MD/TXT）支持完善；对于纯图片扫描件发票（PNG/JPG/扫描 PDF），后续可挂载视觉多模态（Gemini Vision / Qwen-VL）作为 `IngestAgent` 的可选 OCR 工具，并沿用现有的 `EvidencePointer` 与护栏框架。
3. **多币种汇率换算与跨页汇总**：当前敞口汇总默认按主币种（USD）聚合，后续可引入多币种汇率表并在 `MatchAgent` 中增加跨币种换算核验规则。
4. **演示视频录制**：可基于当前 Web 工作台录制 2–3 分钟端到端演示视频（一键运行企业异常样例 → 点击单元格高亮证据 → 演示检查点重放与 Markdown 报告导出），并搭配 Gemini TTS 配音满足 Zyrelyx 15% 演示权重。
