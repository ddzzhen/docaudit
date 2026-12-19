# 模型策略（用户确认 2026-12-19）

- 项目不再使用千问（Qwen）系列模型。
- 子智能体自身推理/编码：Gemini Neon、Gemini Helium 等。
- 项目内 LLM 调用：Gemini 系列或 gpt-6-luna 均可。
- 优先复用 /home/ddz/apps/gemini/.env 密钥；0 现金预算内控制用量。
- 不可得密钥时回退纯规则引擎，保证端到端可运行。