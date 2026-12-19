# DocAudit — Devpost 提交草稿（Zyrelyx Global AI Hackathon）

## 标题
DocAudit — 证据可追溯的多智能体企业文档/运营审计系统

## 一句话简介
读取订单/发票/对账单，跨文档核验、异常检测，每个结论都链接到原文单元格的可追溯审计 Agent。

## 项目描述（概述）
企业财务对账依赖人工逐行核对订单、发票与对账单，耗时且易漏。DocAudit 用多智能体编排（Ingest/Match/Audit/Report + Orchestrator）自动完成结构化摄取、三单一致性核验、10 类异常检测，并生成带证据指针（文档/页/行列）的审计报告。支持纯规则引擎与 Gemini 语义增强混合模式，密钥缺失时自动降级，保证 0 成本可运行。

## 如何构建（built with）
Python 3.12 / FastAPI / Pydantic / openpyxl / httpx / pypdf；多智能体状态机+检查点重放；Gemini (gemini-3.1-flash-lite) 混合增强；规则引擎降级；Vercel 免费档部署。

## 评审对应
工程 35%：状态机/护栏/重试/限流/降级/schema 校验；创新 25%：证据级可追溯；实用 25%：真实对账痛点、0 成本可跑；演示 15%：在线部署+技术走查视频。

## 链接
仓库 https://github.com/ddzzhen/docaudit ；实网 https://docaudit-pi.vercel.app ；视频 docs/demo_assets/docaudit_demo_walkthrough.mp4。

## 设置/运行
见 README 与 BUILD_REPORT；`pip install -r requirements.txt && pip install --no-deps .`；`python -m docaudit.cli run` 或 uvicorn 启动 Web。