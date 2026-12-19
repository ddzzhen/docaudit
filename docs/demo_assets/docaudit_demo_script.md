# DocAudit — Technical Walkthrough Video Script & Timing Sheet

Production script and Whisper-verified timing sheet for the Zyrelyx Global AI Hackathon submission (**DocAudit**, `github.com/ddzzhen/docaudit`).

## Video Specifications

- **Deliverable Video**: `docs/demo_assets/docaudit_demo_walkthrough.mp4` (`2m 49.5s`, `24.79 MB`)
- **Subtitle File**: `docs/demo_assets/docaudit_demo_walkthrough.srt` (English, Whisper word-aligned)
- **Format**: 1920×1080 @ 30fps, H.264 High (`yuv420p`, `faststart`), AAC-LC 192 kbps / 48 kHz Stereo (`-16 LUFS`)
- **Voice Narration**: Google Gemini TTS (`gemini-3.8-flash-tts`, voice `Charon`)
- **Subtitle Alignment**: Local offline `faster-whisper-small` word-level timestamps

## Scene Breakdown & English Narration Script

### S01 — Problem & Value Proposition (`0:00.0` – `0:29.7`)

- **Speech Window**: `0:00.2` – `0:29.3` (`29.05s`)
- **Source Clip**: `S01_motion.mp4`
- **Narration (EN)**:
  > Enterprise finance teams lose millions every year to duplicate payments, silent price creep, and unapproved disbursements buried across Excel purchase orders, CSV invoices, and bank statements. Generic LLM wrappers hallucinate numbers and cannot prove where a finding came from. Meet DocAudit: a neuro-symbolic multi-agent audit system built for three-way Procure-to-Pay reconciliation with one hundred percent verified cell-level evidence.

### S02 — Multi-Agent Architecture & Explicit FSM (`0:29.3` – `0:55.0`)

- **Speech Window**: `0:29.5` – `0:54.9` (`25.33s`)
- **Source Clip**: `S02_motion.mp4`
- **Narration (EN)**:
  > Four specialized agents—Ingest, Match, Audit, and Report—collaborate over a shared blackboard, driven by an explicit Finite State Machine from Init through Report to Completed or Degraded. Every stage writes a SHA-256 JSON checkpoint for deterministic replay without re-ingesting files, decoupling zero-hallucination rule verification from optional Gemini semantic enrichment.

### S03 — Production Guardrails & Evidence Integrity (`0:54.7` – `1:19.7`)

- **Speech Window**: `0:54.9` – `1:19.5` (`24.60s`)
- **Source Clip**: `S03_motion.mp4`
- **Narration (EN)**:
  > Execution is wrapped in production guardrails: strict Pydantic v2 schemas rejecting hallucinated fields, isolated timeouts with exponential-backoff retries, a token-bucket rate limiter, a circuit breaker, and a read-only security guard. Before issuing any report, Evidence Integrity Validator checks every finding's document, sheet, row, column, and cell coordinate.

### S04 — Live Workbench Demo — Anomaly Detection & Cell Highlighting (`1:19.3` – `1:57.3`)

- **Speech Window**: `1:19.5` – `1:57.1` (`37.57s`)
- **Source Clip**: `S04_live_ui.mp4`
- **Narration (EN)**:
  > Now let's run DocAudit live on our Q4 enterprise dataset: Excel purchase orders, CSV invoices, and a JSON bank statement. In under fifty milliseconds in zero-cost deterministic mode, it surfaces fifteen verified anomalies across ten rule categories totaling twenty-six thousand six hundred ten dollars, with one hundred percent evidence integrity. Clicking invoice nine zero zero three jumps straight to cell G5, highlighting a twenty percent unit price overcharge. Clicking cell D8 pinpoints a blank missing tax ID. Filtering Critical isolates duplicate and unapproved payments.

### S05 — Live Demo — Checkpoint Replay, Export & Clean Baseline (`1:57.0` – `2:21.7`)

- **Speech Window**: `1:57.2` – `2:21.5` (`24.31s`)
- **Source Clip**: `S05_live_ui.mp4`
- **Narration (EN)**:
  > Because every stage is checkpointed, auditors can replay directly from Audit—toggling Gemini enrichment or tolerances—without re-parsing files. One click exports structured Markdown or JSON reports with cell coordinates. If an LLM call fails or hallucinates, DocAudit degrades seamlessly to deterministic rules. On our clean baseline, it achieves zero false positives.

### S06 — CLI, Verification & Free-Tier Deployment (`2:21.3` – `2:49.5`)

- **Speech Window**: `2:21.5` – `2:47.9` (`26.43s`)
- **Source Clip**: `S06_motion.mp4`
- **Narration (EN)**:
  > DocAudit also ships as a reproducible CLI and REST API. All twenty unit, guardrail, state-machine, API, and end-to-end tests pass in two seconds. Free-tier templates deploy with zero cash to Render, Vercel, Fly dot io, and Railway with Docker. Explore the MIT-licensed source code, synthetic datasets, and full disclosures in the GitHub repository shown on screen. Thanks for watching.
