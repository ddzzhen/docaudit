# 部署说明（DEPLOY）

- 实网 URL：https://docaudit-pi.vercel.app（Vercel 免费档）。
- 健康检查：GET /api/health → 200 {"status":"ok", zero_cost_rule_fallback:true}。
- 仓库：https://github.com/ddzzhen/docaudit。
- 无 LLM 密钥时以纯规则引擎运行（0 成本）；配置 GEMINI_API_KEY 后自动启用 Gemini 混合增强。
- 本地运行：pip install -r requirements.txt && pip install --no-deps . ；python -m docaudit.cli run 或 uvicorn docaudit.web.app:app。