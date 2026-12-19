# DocAudit 系统架构设计

本文档描述 **DocAudit**（多智能体企业文档/运营审计系统）的工程架构、状态机与检查点机制、护栏设计、单元格级证据追溯模型与部署拓扑，直接对应 Zyrelyx Global AI Hackathon 评审维度（工程 35% / 创新 25% / 实用 25% / 演示 15%）。

## 1. 总体架构（神经-符号混合多智能体）

DocAudit 采用 **Neuro-Symbolic Multi-Agent + Shared Blackboard** 架构，将“确定性财务算术/核验与证据绑定”和“可选 LLM 语义归因/摘要”彻底解耦：

- **确定性内核（零幻觉、零成本）**：负责多格式表格解析、单元格坐标建立、供应商实体规范化、三单对齐、10 类异常规则检测与证据完整性校验。
- **可选 LLM 语义层（受护栏保护）**：调用 Gemini REST API 对已验证的规则结论生成高管摘要、根因分析与处置建议；输出经严格 Pydantic v2 Schema（`extra="forbid"`）校验，任何超时、网络错误、配额不足或幻觉字段都会自动回退到 `DeterministicEnricher`，确保服务永不中断。

```mermaid
flowchart LR
    User["Web UI / CLI / REST API"] --> SecGuard["SecurityGuard\n文件类型/大小/路径穿越/动作白名单"]
    SecGuard --> Orch["AuditOrchestrator\n显式 FSM + 检查点管理 + 护栏执行器"]

    subgraph Pipeline["Multi-Agent Pipeline (Shared AgentBlackboard)"]
        direction LR
        A1["IngestAgent\nCSV/XLSX/JSON/MD/TXT/PDF\n→ Cell-Indexed Tables"]
        A2["MatchAgent\n供应商规范化 + 3-Way Match\nPO ↔ Invoice ↔ Statement"]
        A3["AuditAgent\n确定性异常规则 + 可选 Gemini 增强\n自动降级至 DeterministicEnricher"]
        A4["ReportAgent\nEvidenceIntegrityValidator\nSchemaGuard → AuditReport"]
        A1 --> A2 --> A3 --> A4
    end

    Orch --> A1
    A4 --> Store["CheckpointManager\nStage JSON Checkpoints + report.json"]
    A4 --> Out["Interactive Workbench\nMarkdown / JSON 报告 + 单元格高亮"]
```

## 2. 智能体分工与数据契约

| 组件 | 模块路径 | 职责 | 输入 / 输出（Blackboard） |
|---|---|---|---|
| `IngestAgent` | `src/docaudit/agents/ingest.py` | 多格式解析（`.xlsx`/`.csv`/`.json`/`.md`/`.txt`/`.pdf`）、文档类型推断、表头多语言别名映射、为每个字段（含空白单元格）生成 `EvidencePointer` | `input_files` → `documents: list[IngestedTable]`, `records: list[NormalizedRecord]` |
| `MatchAgent` | `src/docaudit/agents/match.py` | 供应商法律后缀规范化（如 `Inc.`/`LLC` 统一）、PO↔Invoice↔Bank Statement 三单聚合、跨文档金额/数量/时序/缺失单据核验（`RULE-M01`~`M04`） | `records` → `match_groups`, 跨文档一致性 `findings` |
| `AuditAgent` | `src/docaudit/agents/audit.py` | 重复付款、重复发票、单价偏离（合同价+统计中位数）、算术核验、必填字段缺失、日期越界检测（`RULE-A01`~`A06`）；调用受护栏保护的 `GeminiAuditEnricher` | `records`, `match_groups` → 全部 `findings`, `executive_summary`, `mode` |
| `ReportAgent` | `src/docaudit/agents/report.py` | 按严重度与财务敞口排序、运行 `EvidenceIntegrityValidator` 校验 100% 证据指针有效性、汇总 `RunMetrics`、通过 `SchemaGuard` 组装最终 `AuditReport` 并支持 Markdown 渲染 | `blackboard` → `AuditReport` |
| `AuditOrchestrator` | `src/docaudit/orchestrator.py` | 驱动显式状态机、在每阶段前执行动作白名单检查、通过 `execute_with_guardrails` 包裹执行、阶段落盘检查点、支持 `replay_from_checkpoint` | `input_files` / `run_id` → `AuditReport` |

## 3. 显式状态机与检查点重放（对应 35% 工程深度）

```mermaid
stateDiagram-v2
    [*] --> init
    init --> ingest
    ingest --> match
    match --> audit
    audit --> report
    report --> completed : 全流程正常 (hybrid_llm / rule_engine_only)
    report --> degraded : LLM 降级为规则引擎 (degraded_rule_fallback)
    init --> failed
    ingest --> failed
    match --> failed
    audit --> failed
    report --> failed
    failed --> ingest : replay_from_checkpoint
    failed --> match : replay_from_checkpoint
    failed --> audit : replay_from_checkpoint
    failed --> report : replay_from_checkpoint
```

- **合法转移强约束**：`AuditStateMachine`（`src/docaudit/state_machine.py`）维护 `ALLOWED_TRANSITIONS`，任何非法跳跃（如 `INIT → REPORT`）抛出 `InvalidStateTransitionError`。
- **内容哈希检查点**：`CheckpointManager` 在每个阶段完成后将 `AgentBlackboard` 序列化为 `runs/{run_id}/checkpoints/{stage}.json` 并记录 SHA-256 摘要（在只读 Serverless 文件系统如 Vercel 中自动降级为内存存储）。
- **零重复摄取重放**：调用 `replay_from_checkpoint(run_id, from_stage=AuditStage.AUDIT)` 或 `POST /api/runs/{run_id}/replay` 可直接从前置检查点恢复状态并重跑后续智能体（例如切换 LLM 开关或调整容差阈值后重跑）。

## 4. 单元格级证据追溯模型（对应 25% 创新性）

每条 `AuditFinding` 必须包含至少 1 个 `EvidencePointer`：

```json
{
  "doc_id": "DOC-002",
  "doc_type": "invoice",
  "filename": "vendor_invoices.csv",
  "page": 1,
  "sheet": "CSV",
  "row": 5,
  "col": 7,
  "column_name": "unit_price",
  "cell_ref": "G5",
  "raw_value": "540.00",
  "note": "Billed invoice unit price (INV-9003)"
}
```

- **空白单元格定位**：`IngestAgent` 对映射表头的所有列均建立指针，因此即使 `vendor_tax_id` 为空，缺失字段告警也能精确指向 `vendor_invoices.csv ! D8`。
- **零幻觉证据校验**：`EvidenceIntegrityValidator.verify()` 在报告签发前逐一校验每个指针的 `doc_id` 存在性、`row` 在源表真实行号集合内、`col` 不越界且 `cell_ref == make_cell_ref(row, col)`，否则抛出 `EvidenceIntegrityError`。
- **交互式可视化**：前端工作台点击任意证据芯片，自动切换右侧文档标签页并滚动高亮精确 `(row, col)` 单元格。

## 5. 可靠性与安全护栏矩阵

| 护栏类别 | 实现位置 | 机制与效果 |
|---|---|---|
| 严格 Schema 校验 | `schemas.py` / `SchemaGuard` | 所有模型继承 `StrictModel(extra="forbid")`，拒绝 LLM 返回的任何未声明幻觉字段 |
| 超时与重试 | `guardrails.py` (`execute_with_guardrails`) | 独立线程池超时隔离 + 指数退避带抖动重试，区分可重试瞬态错误与不可重试护栏异常 |
| 令牌桶限流 | `TokenBucketRateLimiter` | 线程安全 RPM 速率与突发容量控制，防止上游 API 过载 |
| 熔断器 | `CircuitBreaker` | 连续失败达到阈值自动打开并冷却，避免雪崩阻塞 |
| 自动降级 | `GeminiAuditEnricher` + `DeterministicEnricher` | 密钥缺失、模型不可用、超时或 Schema 违规时无缝降级至纯规则引擎，0 成本保证可用 |
| 安全护栏 | `SecurityGuard` / `validate_run_id` | 只读审计动作白名单（拦截 `execute_shell`/`delete_file` 等未授权动作）、文件扩展名/大小/路径穿越/空字节拦截、`run_id` 严格字符集校验防存储目录穿越、日志与错误栈自动脱敏 API Key / Bearer Token |

## 6. 审计规则清单

| 规则 ID | 类别 | 检测逻辑 |
|---|---|---|
| `RULE-M01` | `amount_mismatch` | PO 总金额 vs 发票总金额、发票总金额 vs 银行实付金额超出容差 |
| `RULE-M02` | `quantity_mismatch` | PO 采购数量 vs 发票开票数量不一致 |
| `RULE-M03` | `date_mismatch` | 发票日期早于 PO 日期、或银行付款日期早于发票日期 |
| `RULE-M04` | `unmatched_document` | 无匹配 PO 的未审批发票（High）、无匹配发票的异常银行付款（Critical） |
| `RULE-A01` | `duplicate_payment` | 同发票号多笔银行付款，或时间窗口内同供应商同金额近似重复付款 |
| `RULE-A02` | `duplicate_invoice` | 发票台账中同一发票号重复入账 |
| `RULE-A03` | `unit_price_deviation` | 发票单价相对 PO 合同单价偏离 >5%（>15% 升为 Critical），或无 PO 时相对同 SKU 中位数偏离 >20% |
| `RULE-A04` | `arithmetic_error` | `qty × unit_price ≠ subtotal` 或 `subtotal + tax ≠ total_amount` |
| `RULE-A05` | `missing_field` | 缺失必填核心字段（如 `vendor_tax_id`、金额、日期等），直指空白单元格 |
| `RULE-A06` | `date_out_of_bounds` | 晚于审计截止日的未来日期、超出财年范围日期、或无法解析的非法历法日期 |

## 7. 部署与扩展性

- **无状态 Web 层**：FastAPI 单进程同时提供 REST API 与零构建依赖静态前端，镜像体积小、冷启动快，完美适配 Render / Vercel / Fly.io / Railway 免费档。
- **生产扩展路径**：可将 `CheckpointManager` 替换为 PostgreSQL/Redis 持久化、将大批量文档摄取异步化至任务队列（Celery/ARQ）、并在 `IngestAgent` 中扩展多模态 VLM 扫描件 OCR 适配器（如 Gemini Vision / `gpt-6-luna` 进行页图解析与表格单元格坐标回归，再经确定性核验引擎复核）。
