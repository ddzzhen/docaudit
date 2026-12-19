# DocAudit 构建、验证与 Zyrelyx 规则自查报告 (BUILD_REPORT)

- **项目名称**：DocAudit — 多智能体企业文档/运营审计系统（Zyrelyx Global AI Hackathon）
- **构建与验证日期**：2026-12-19
- **预算消耗**：$0.00（完全基于本地 Python 开源栈 + 可选 Gemini Free Tier Key + 0 成本纯规则降级）

## 1. 技术栈与所用库披露

| 层级 | 包 / 模型 | 实测版本 | 许可证 | 用途说明 |
|---|---|---:|---|---|
| 语言与运行时 | Python (`uv` 虚拟环境) | `3.12.14` | PSF | 轻量稳定，适配 Render/Vercel/Fly.io/Railway 免费档 |
| Web 服务与 API | `fastapi` (`starlette`) + `uvicorn[standard]` | `0.168.3` (`1.11.1`) / `0.58.0` | MIT / BSD-3-Clause | 原生 OpenAPI、ASGI 服务与零构建静态页面托管 |
| 严格 Schema 校验 | `pydantic` | `2.14.4` | MIT | `extra="forbid"` 零幻觉契约与 JSON 校验 |
| 文档解析 | `openpyxl`、`pypdf`、Python 标准库 `csv`/`json`/`re` | `3.1.5` / `5.9.0` | MIT / BSD-3-Clause | 多格式解析并保留精确页/表/行列单元格坐标 |
| HTTP 与文件上传 | `httpx`、`python-multipart` | `0.29.0` / `0.0.37` | BSD-3-Clause / Apache-2.0 | 受护栏保护的 Gemini REST 调用与表单文件上传 |
| 测试框架（开发依赖） | `pytest`、`pytest-asyncio` | `8.4.2` / `0.26.0` | MIT / Apache-2.0 | 单测、护栏边界测试、FSM 检查点重放与 E2E/API 测试 |
| 前端交互工作台 | 纯 HTML5 / CSS3 / Vanilla JS (`src/docaudit/web/static/index.html`) | 原创零外部库 | MIT | 无 Node/CDN 依赖，支持状态机可视化、证据芯片点击高亮单元格与重放 |
| LLM 增强与降级 | Google Gemini REST (`gemini-3.1-flash-lite`) + `DeterministicEnricher` | REST `v1beta` | Google API Terms / MIT | 可选语义增强；不可得/超时/Schema 违规时自动降级至 0 成本纯规则引擎。**模型策略合规：全仓库严格禁用千问（Qwen）系列，仅使用 Gemini（亦允许 `gpt-6-luna`）。** |

## 2. 已交付架构与核心模块（竞赛窗口内全新编写）

项目根目录：`competitions/zyrelyx-docaudit/`（全部核心源码与测试均于 `2026-12-19` 竞赛窗口内从零新建，无任何历史项目代码拷贝）：

- **核心内核**：
  - `src/docaudit/config.py`：审计容差配置与可移植安全密钥解析（优先环境变量 `GEMINI_API_KEY` 等，其次 `DOCAUDIT_ENV_FILE` / 本地 `.env` / 用户目录回退，绝不硬编码个人用户名或回显密钥）。
  - `src/docaudit/schemas.py`：严格 Pydantic v2 契约（`StrictModel`、`EvidencePointer`、`IngestedTable`、`NormalizedRecord`、`MatchGroup`、`AuditFinding`、`LLMEnrichmentPayload`、`AuditReport`）。
  - `src/docaudit/guardrails.py`：令牌桶限流（`TokenBucketRateLimiter`）、熔断器（`CircuitBreaker`）、超时与指数退避重试（`execute_with_guardrails`）、安全护栏（`SecurityGuard`：动作白名单、文件安全校验、密钥脱敏）、`SchemaGuard` 与 `EvidenceIntegrityValidator`。
  - `src/docaudit/llm.py`：受护栏保护的 Gemini 客户端与零成本 `DeterministicEnricher`。
  - `src/docaudit/state_machine.py`：显式 FSM（`AuditStateMachine`）、`validate_run_id`（防路径穿越校验）与 JSON 检查点持久化/重放管理器（`CheckpointManager`）。
- **多智能体流水线**：
  - `src/docaudit/agents/ingest.py` (`IngestAgent`)
  - `src/docaudit/agents/match.py` (`MatchAgent`)
  - `src/docaudit/agents/audit.py` (`AuditAgent`)
  - `src/docaudit/agents/report.py` (`ReportAgent` + `render_markdown_report`)
  - `src/docaudit/orchestrator.py` (`AuditOrchestrator`)
- **样例数据、CLI、Web 服务与演示素材**：
  - `src/docaudit/sample_data.py` + `data/samples/enterprise_p2p_anomalies/` 与 `data/samples/clean_baseline/`。
  - `src/docaudit/cli.py`：`docaudit generate-samples` / `docaudit run` / `docaudit serve`。
  - `src/docaudit/web/app.py` + `src/docaudit/web/static/index.html` + `api/index.py`。
  - `docs/DEMO_WALKTHROUGH.md` + `docs/demo_assets/sample_audit_report.{md,json}`。

## 3. 测试、打包与端到端验证结果

### 3.1 pytest 自动化测试结果

执行命令：

```bash
cd competitions/zyrelyx-docaudit && .venv/bin/pytest -v
```

- **结果**：**20 passed, 0 failed**（耗时 `~1.0s`）
- **覆盖明细**：
  1. `tests/test_schemas_and_guardrails.py`（6 项）：Excel 单元格坐标转换、严格 Schema 拒绝幻觉字段、证据指针完整性正反校验、安全护栏动作白名单与非法/路径穿越/空文件拦截、API Key/Token 脱敏、限流/熔断/超时/瞬态重试。
  2. `tests/test_ingest_and_match.py`（4 项）：供应商名称规范化、多格式（XLSX/CSV/JSON/Markdown）摄取与精确单元格坐标校验、跨文档三单核验差异检测、Key-Value 文本与非法日期容错解析。
  3. `tests/test_anomaly_detection.py`（3 项）：全部 10 类核验与异常规则全覆盖（含空白 `vendor_tax_id` 精确定位至 `D8`）、无共享发票号的时间窗口近似重复付款检测、Mock Gemini 混合增强成功与幻觉字段自动降级回退验证。
  4. `tests/test_state_machine_and_orchestrator.py`（3 项）：FSM 非法状态转移拦截与合法状态链、检查点落盘与 `replay_from_checkpoint` 重放一致性、`CheckpointManager` 非法 `run_id` 路径穿越拦截。
  5. `tests/test_e2e_and_api.py`（4 项）：异常集与零误报干净基线端到端全流程、FastAPI 全端点（UI / Health / Datasets / Demo / Upload / Runs / 404 & 400 / Replay / Markdown 导出 / 非法 `.exe` 拦截）、Vercel ASGI 入口 `api/index.py` 导入与静态 UI 校验、CLI `generate-samples` 与 `run` 端到端验证。

### 3.2 端到端与真实部署形态冒烟验证

| 验证场景 | 执行模式 / 形态 | 最终状态 | 检出 Findings | 识别财务敞口 | 证据校验 | 关键观测 |
|---|---|---|---:|---:|---|---|
| `enterprise_p2p_anomalies` (`docaudit run --no-llm`) | `rule_engine_only` | `completed` | 15 | $26,610.00 | `True` (100%) | 零成本纯规则全检出，已导出至 `docs/demo_assets/` |
| `clean_baseline` (`docaudit run --no-llm`) | `rule_engine_only` | `completed` | 0（零误报） | $0.00 | `True` (100%) | 2 组三单匹配全通过 |
| `enterprise_p2p_anomalies`（真实 Gemini `gemini-3.1-flash-lite`） | `hybrid_llm` | `completed` | 15 | $26,610.00 | `True` (100%) | `4244.4 ms`，通过免费 Key 实测 |
| 不可用模型降级实测（`nonexistent-model-404`） | `degraded_rule_fallback` | `degraded` | 15 | $26,610.00 | `True` (100%) | `llm_fallbacks=1`，业务结果无损 |
| 实盘 Uvicorn HTTP 冒烟（`docaudit serve`） | 真实进程 HTTP | `200 OK` | 15 | $26,610.00 | `True` (100%) | `/`, `/api/health`, `/api/runs/demo`, `/replay`, `/report.md` (16226 bytes) 全通过 |
| 独立非 editable Wheel 打包与 `/tmp` 隔离安装冒烟 | 模拟 Render/Docker 安装 | `200 OK` | 15 | $26,610.00 | `True` (100%) | 已修复 `pyproject.toml` `package-data` 确保 `docaudit/web/static/index.html` 与 `LICENSE` 打入 wheel |

> **收尾阶段修复的关键隐患**：
> 1. `pyproject.toml` 补齐 `[tool.setuptools.package-data] "docaudit.web" = ["static/*"]` 并规范 SPDX `license = "MIT"` + 补充 `LICENSE` 文件——彻底解决 Docker/Render 非 editable 安装时缺失 `index.html` 导致首页 500 的部署缺陷。
> 2. `src/docaudit/web/app.py` 增强 `_ensure_samples_dir()`，兼容 editable 开发、非 editable `site-packages` 安装、Docker 与只读 Serverless 文件系统。
> 3. `src/docaudit/state_machine.py` 与 `web/app.py` 增加 `validate_run_id()`，阻止 `run_id` 路径穿越攻击（HTTP 400）。
> 4. `src/docaudit/config.py` 移除硬编码个人路径 `/home/ddz/...`，改为可移植 `DOCAUDIT_ENV_FILE` / 本地 `.env` / `Path.home()` 策略；清理全部文档中的千问（Qwen）提及。

## 4. 部署方式（0 现金预算免费档）

项目根目录 `competitions/zyrelyx-docaudit/` 已备齐 4 套零现金免费档配置：

1. **Render Free Web Service（推荐）**：[`render.yaml`](../render.yaml) — 连接 Git 仓库并设置 Root Directory 为 `competitions/zyrelyx-docaudit`，自动执行 `pip install -r requirements.txt && pip install --no-deps .` 与 `uvicorn docaudit.web.app:app --host 0.0.0.0 --port $PORT`，健康检查 `/api/health`。
2. **Vercel Free Tier（Serverless ASGI）**：[`vercel.json`](../vercel.json) + [`api/index.py`](../api/index.py) — Root Directory 设为 `competitions/zyrelyx-docaudit`，自动路由至 FastAPI ASGI 入口。
3. **Fly.io Free Tier**：[`Dockerfile`](../Dockerfile) + [`fly.toml`](../fly.toml) — 256MB 共享 CPU，开启 `auto_stop_machines` 与 HTTPS。
4. **Railway / 任意 Docker 托管**：[`Dockerfile`](../Dockerfile) + [`railway.json`](../railway.json) — 单容器开箱即跑。

> 所有平台在**未填任何 LLM API Key** 时均可直接以 0 成本纯规则模式完整对外服务；填入 `GEMINI_API_KEY` 即可自动升级为 Gemini 混合语义增强模式。

## 5. Zyrelyx 规则自查表

| 规则核查项 | 状态 | 实证依据 |
|---|---|---|
| 1. 工作构建可运行 | **PASS** | `pytest` 20/20 全绿；CLI、实时 Uvicorn HTTP、Vercel ASGI 入口、以及独立非 editable Wheel 隔离安装均实测通过 |
| 2. 可检查的部署与源码访问 | **READY（待公网推送绑定）** | 独立完整目录 `competitions/zyrelyx-docaudit/`（含 `LICENSE`、`.env.example`、`.gitignore`、4 套免费档部署配置），源码无个人绝对路径或密钥硬编码；推送至公开 Git 仓库并绑定 Render/Vercel 即可获得公网 URL |
| 3. 技术走查视频可用素材 | **PASS** | 已交付 [`docs/DEMO_WALKTHROUGH.md`](./DEMO_WALKTHROUGH.md)（2 分 45 秒双语分镜脚本与录制命令）及预生成样例报告 [`docs/demo_assets/sample_audit_report.md`](./demo_assets/sample_audit_report.md) / [`sample_audit_report.json`](./demo_assets/sample_audit_report.json) |
| 4. 架构与设置概述 | **PASS** | [`README.md`](../README.md)（双语概览、快速安装、CLI/API/部署指南）+ [`docs/ARCHITECTURE.md`](./ARCHITECTURE.md)（Mermaid 总体架构图、FSM 状态图、护栏矩阵、10 类规则清单） |
| 5. 核心代码为窗口内新建 | **PASS** | `src/docaudit/`、`tests/`、`api/` 全部文件创建于 `2026-12-19` 竞赛窗口内，原创实现，无既有项目文件拷贝 |
| 6. 披露所用库与模型策略 | **PASS** | `README.md` 与本报告第 1 节完整披露全部第三方库版本/许可证及 AI 模型；全仓库扫描确认零千问（Qwen）调用或依赖 |

## 6. 遗留问题与提交前动作

1. **公网仓库推送与云端实网 URL 绑定（需用户凭据）**：当前已在离线/本地完成全部构建、wheel 打包与 ASGI/HTTP 验证，尚未推送至外部公网 GitHub 仓库或绑定 Render/Vercel 账号获取公网演示 URL；提交赛题前需由用户推送代码并触发 Render/Vercel 免费档部署。
2. **技术走查视频录屏与配音**：脚本、操作步骤与样例报告素材已就绪（`docs/DEMO_WALKTHROUGH.md`），需用户（或使用录屏 + Gemini TTS）基于本地或上线后的 Web Workbench 录制 2–3 分钟视频上传。
3. **可选后续增强（非阻塞）**：纯图片扫描件发票（PNG/JPG/扫描 PDF）可作为后续迭代挂载多模态视觉解析器（Gemini Vision / `gpt-6-luna`）；多币种汇率换算可在 `MatchAgent` 中按需扩展。
