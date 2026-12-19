# DocAudit — Multi-Agent Enterprise Document & Operations Audit System

Zyrelyx Global AI Hackathon 参赛项目（截止 2026-12-31）。

**DocAudit** 是一个面向企业采购到付款（Procure-to-Pay, P2P）场景的多智能体文档审计系统：自动解析多格式采购订单（PO）、供应商发票（Invoice）与银行付款对账单（Bank Statement），完成三单一致性核验、全类型异常检测、**单元格级证据追溯**与结构化可审计报告生成，并提供零成本纯规则降级与一键免费档云端部署能力。

## 评审权重映射

| 评审维度 | 权重 | 本项目实现亮点 |
|---|---:|---|
| Technical Architecture & Engineering Depth | 35% | 4 专业智能体 + `AuditOrchestrator`、显式有限状态机（FSM）+ JSON 检查点重放、超时/指数退避重试/令牌桶限流/熔断器/安全操作白名单、Pydantic v2 `extra="forbid"` 严格 Schema 校验 |
| Innovation & Originality | 25% | **神经-符号混合架构 + 单元格级证据图谱**：确定性引擎零幻觉完成财务核验，每条结论强制附带 `(doc_id, filename, page, sheet, row, col, cell_ref)` 证据指针并经 `EvidenceIntegrityValidator` 100% 校验；Web 工作台点击证据芯片即时高亮原表单元格 |
| Real-World Utility & Scalability | 25% | 直击企业 AP 财务对账痛点：支持 `.xlsx`/`.csv`/`.json`/`.md`/`.txt`/`.pdf` 多格式摄取、供应商名称规范化、三单金额/数量/日期核验、重复付款/重复发票/单价偏离/算术错误/缺失字段/日期越界检测；0 现金成本可运行 |
| Execution & Demo Clarity | 15% | 开箱即用交互式 FastAPI Audit Workbench、内置企业异常样例与零误报基线样例、Markdown/JSON 报告导出、Render/Railway/Fly.io/Vercel/Docker 免费档部署模板与完整架构文档 |

## 核心功能

- **多格式文档摄取 (`IngestAgent`)**：解析 `.xlsx`、`.csv`、`.json`、`.md`/`.txt`、`.pdf` 为带精确页/表/行列坐标的结构化表格与规范化财务记录。
- **跨文档三单核验 (`MatchAgent`)**：按 PO/Invoice/Bank Statement 自动实体对齐与供应商名规范化，交叉核验金额、数量、单据日期时序及缺失上游授权/下游凭证。
- **规则 + LLM 异常检测 (`AuditAgent`)**：
  - 重复付款（同发票号重复付款 + 时间窗口内同供应商同金额近似重复付款）
  - 重复发票提交
  - 单价偏离（相对 PO 合同单价超阈值、以及无 PO 场景下的同 SKU 统计中位数偏离）
  - 内部算术错误（`quantity × unit_price ≠ subtotal` 或 `subtotal + tax ≠ total`）
  - 必填字段缺失（精确定位到源表空白单元格，如 `vendor_invoices.csv!D8`）
  - 日期越界与非法日期（晚于审计截止日、超出财年范围或非法历法日期）
  - 可选 Gemini 语义增强（自动读取 `GEMINI_API_KEY` 或本地 `/home/ddz/apps/gemini/.env`），失败/超时/幻觉字段自动降级至 0 成本确定性规则引擎。
- **证据完整性与结构化报告 (`ReportAgent`)**：校验每条结论的每个证据指针均指向真实存在的行列坐标，输出严格 Schema 校验的 JSON 与可读 Markdown 报告。
- **显式状态机与护栏 (`Orchestrator` / `Guardrails`)**：`INIT → INGEST → MATCH → AUDIT → REPORT → COMPLETED | DEGRADED | FAILED`，每阶段落盘检查点支持 `replay` 重放；未授权操作与非法上传自动拦截，日志自动脱敏密钥。

## 快速开始

### 1. 安装依赖（推荐 `uv` + Python 3.12）

```bash
cd competitions/zyrelyx-docaudit
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

或使用标准 `pip`：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. 运行测试套件（单测 + 端到端 + API）

```bash
.venv/bin/pytest -v
```

### 3. 启动交互式 Web 工作台

```bash
.venv/bin/docaudit serve --host 0.0.0.0 --port 8000
# 浏览器访问 http://localhost:8000
```

在页面中点击 **Run Enterprise Anomaly Demo** 即可一键跑完 4 智能体审计流程，点击任意 Finding 的证据芯片（如 `vendor_invoices.csv ! G5`）即可在右侧原表高亮定位对应单元格；也可点击 **Replay from Audit Checkpoint** 演示检查点重放，或上传自定义财务文件。

### 4. CLI 命令行使用

```bash
# 重新生成合成样例数据（data/samples/）
.venv/bin/docaudit generate-samples --out data/samples

# 0 成本纯规则引擎模式跑全流程并导出 JSON / Markdown 报告
.venv/bin/docaudit run \
  data/samples/enterprise_p2p_anomalies/purchase_orders.xlsx \
  data/samples/enterprise_p2p_anomalies/vendor_invoices.csv \
  data/samples/enterprise_p2p_anomalies/bank_statement.json \
  --no-llm \
  --out-json report.json \
  --out-md report.md

# 启用 Gemini 混合增强模式（若无 Key 或网络异常会自动降级）
.venv/bin/docaudit run \
  data/samples/enterprise_p2p_anomalies/purchase_orders.xlsx \
  data/samples/enterprise_p2p_anomalies/vendor_invoices.csv \
  data/samples/enterprise_p2p_anomalies/bank_statement.json
```

## REST API 概览

| Method | Endpoint | 说明 |
|---|---|---|
| `GET` | `/` | 交互式 Audit Workbench 前端 |
| `GET` | `/api/health` | 健康检查与 LLM 就绪状态（绝不泄露密钥） |
| `GET` | `/api/datasets` | 获取内置合成样例数据集列表 |
| `POST` | `/api/runs/demo` | 运行内置样例审计（`dataset_id`, `enable_llm`） |
| `POST` | `/api/runs/upload` | 上传多格式文档并执行审计（受安全护栏保护） |
| `GET` | `/api/runs` | 列出历史审计运行摘要 |
| `GET` | `/api/runs/{run_id}` | 获取完整结构化 `AuditReport` JSON |
| `POST` | `/api/runs/{run_id}/replay` | 从指定检查点阶段（`match`/`audit`/`report`）重放 |
| `GET` | `/api/runs/{run_id}/report.md` | 导出可读 Markdown 审计报告 |

## 免费档部署指南（0 现金预算）

项目内置 4 种免费档托管配置，任选其一即可上线（无需配置 `GEMINI_API_KEY` 也能以 0 成本规则模式完整运行；如需启用 Gemini 增强，仅需在平台环境变量中填入 `GEMINI_API_KEY`）：

- **Render（推荐免费档）**：连接仓库并选择本目录作为 Root Directory，自动识别 [`render.yaml`](./render.yaml) 一键创建 Free Web Service。
- **Vercel（Serverless 免费档）**：以本目录为 Root Directory 导入 Vercel，自动使用 [`vercel.json`](./vercel.json) 与 [`api/index.py`](./api/index.py) 部署 FastAPI ASGI 服务。
- **Fly.io（容器免费档）**：`fly launch --config fly.toml --no-deploy && fly deploy`（使用 [`Dockerfile`](./Dockerfile) 与 [`fly.toml`](./fly.toml)）。
- **Railway**：直接基于 [`Dockerfile`](./Dockerfile) 与 [`railway.json`](./railway.json) 部署。

## 文档索引

- 架构设计：[docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md)
- 构建与验证报告：[docs/BUILD_REPORT.md](./docs/BUILD_REPORT.md)
