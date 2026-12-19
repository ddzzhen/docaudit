"""Optional Gemini LLM integration with strict schema validation and 0-cost rule fallback."""

from __future__ import annotations

import json
from typing import Literal, Optional

import httpx

from docaudit.config import AuditConfig, resolve_gemini_api_key
from docaudit.guardrails import (
    CircuitBreaker,
    GuardrailTelemetry,
    SchemaGuard,
    SecurityGuard,
    TokenBucketRateLimiter,
    execute_with_guardrails,
)
from docaudit.schemas import (
    AuditFinding,
    FindingAnnotation,
    LLMEnrichmentPayload,
    RunMetrics,
    Severity,
)


class DeterministicEnricher:
    """Zero-cost deterministic synthesizer used when LLM is disabled or unavailable."""

    @staticmethod
    def enrich(findings: list[AuditFinding], metrics: RunMetrics) -> LLMEnrichmentPayload:
        if not findings:
            summary = (
                f"Audited {metrics.total_documents} document(s) and {metrics.total_records} "
                f"normalized financial record(s) with {metrics.matched_3way} clean 3-way match(es). "
                "No policy, reconciliation, or data-integrity anomalies were detected."
            )
            return LLMEnrichmentPayload(executive_summary=summary, finding_annotations=[])

        crit = metrics.findings_by_severity.get(Severity.CRITICAL.value, 0)
        high = metrics.findings_by_severity.get(Severity.HIGH.value, 0)
        med = metrics.findings_by_severity.get(Severity.MEDIUM.value, 0)
        top_cats = sorted(
            metrics.findings_by_category.items(), key=lambda kv: kv[1], reverse=True
        )[:3]
        cat_text = ", ".join(f"{k.replace('_', ' ')} ({v})" for k, v in top_cats)

        summary = (
            f"Audited {metrics.total_documents} document(s) covering {metrics.total_records} "
            f"financial record(s). Detected {len(findings)} evidence-backed anomaly finding(s) "
            f"({crit} critical, {high} high, {med} medium) with an estimated gross exposure of "
            f"${metrics.total_financial_exposure:,.2f}. Primary risk clusters: {cat_text}. "
            "Immediate payment hold and vendor reconciliation are recommended for critical items."
        )

        annotations: list[FindingAnnotation] = []
        for f in findings:
            root_cause = DeterministicEnricher._infer_root_cause(f)
            annotations.append(
                FindingAnnotation(
                    finding_id=f.finding_id,
                    root_cause=root_cause,
                    action_item=f.recommendation,
                )
            )
        return LLMEnrichmentPayload(executive_summary=summary, finding_annotations=annotations)

    @staticmethod
    def _infer_root_cause(finding: AuditFinding) -> str:
        mapping = {
            "duplicate_payment": "Duplicate disbursement likely caused by missing idempotency key or manual re-submission in AP batch.",
            "duplicate_invoice": "Vendor submitted the same invoice number multiple times or duplicate OCR/ERP import occurred.",
            "amount_mismatch": "Invoice or payment settlement diverged from PO authorized total without an approved change order.",
            "quantity_mismatch": "Invoiced quantity exceeds or differs from PO contracted units; receiving confirmation required.",
            "unit_price_deviation": "Invoiced unit rate deviates from contracted PO rate beyond tolerance threshold.",
            "arithmetic_error": "Line-item subtotal/tax/total formula discrepancy on the source document.",
            "missing_field": "Incomplete vendor/document master data bypassed AP intake validation.",
            "date_out_of_bounds": "Transaction date violates fiscal period boundary, chronology, or audit cutoff date.",
            "date_mismatch": "Document sequencing error across PO, invoice, and bank settlement timestamps.",
            "unmatched_document": "Missing upstream authorization (PO) or downstream settlement record in the 3-way chain.",
        }
        return mapping.get(
            finding.category.value,
            "Control discrepancy detected during automated multi-document reconciliation.",
        )


class GeminiAuditEnricher:
    """Guarded Gemini REST client with automatic fallback to DeterministicEnricher."""

    API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        config: AuditConfig,
        *,
        rate_limiter: Optional[TokenBucketRateLimiter] = None,
        circuit_breaker: Optional[CircuitBreaker] = None,
    ) -> None:
        self.config = config
        self.api_key, self.key_source = resolve_gemini_api_key(config)
        self.rate_limiter = rate_limiter or TokenBucketRateLimiter(
            rate_per_minute=config.rate_limit_rpm
        )
        self.circuit_breaker = circuit_breaker or CircuitBreaker(
            failure_threshold=config.circuit_breaker_threshold,
            cooldown_seconds=config.circuit_breaker_cooldown_seconds,
        )

    @property
    def is_llm_available(self) -> bool:
        return bool(self.config.enable_llm and self.api_key)

    def enrich_findings(
        self,
        findings: list[AuditFinding],
        metrics: RunMetrics,
        telemetry: Optional[GuardrailTelemetry] = None,
    ) -> tuple[
        LLMEnrichmentPayload,
        Literal["hybrid_llm", "rule_engine_only", "degraded_rule_fallback"],
        str,
    ]:
        """Enrich verified rule findings via Gemini; always falls back safely to deterministic engine."""
        if not self.is_llm_available:
            payload = DeterministicEnricher.enrich(findings, metrics)
            reason = (
                "LLM disabled by config; used deterministic rule engine"
                if not self.config.enable_llm
                else "No Gemini API key configured; used 0-cost rule engine"
            )
            return payload, "rule_engine_only", reason

        SecurityGuard.validate_action("llm_enrich", telemetry=telemetry)
        prompt = self._build_prompt(findings, metrics)

        try:
            if telemetry:
                telemetry.llm_calls += 1
            raw_text = execute_with_guardrails(
                lambda: self._call_gemini_api(prompt),
                timeout_seconds=self.config.llm_timeout_seconds,
                max_retries=self.config.llm_max_retries,
                base_backoff_seconds=0.3,
                rate_limiter=self.rate_limiter,
                circuit_breaker=self.circuit_breaker,
                telemetry=telemetry,
            )
            validated = SchemaGuard.validate(LLMEnrichmentPayload, raw_text, telemetry=telemetry)
            return validated, "hybrid_llm", f"Enriched with {self.config.gemini_model} ({self.key_source})"
        except Exception as exc:
            if telemetry:
                telemetry.llm_fallbacks += 1
            safe_err = SecurityGuard.redact_secrets(str(exc))[:220]
            payload = DeterministicEnricher.enrich(findings, metrics)
            return (
                payload,
                "degraded_rule_fallback",
                f"Gemini call failed ({safe_err}); cleanly degraded to rule engine",
            )

    def _build_prompt(self, findings: list[AuditFinding], metrics: RunMetrics) -> str:
        compact_findings = [
            {
                "finding_id": f.finding_id,
                "category": f.category.value,
                "severity": f.severity.value,
                "title": f.title,
                "expected": f.expected_value,
                "actual": f.actual_value,
                "financial_impact": f.financial_impact,
                "evidence_cells": [f"{e.filename}!{e.cell_ref}" for e in f.evidence[:4]],
            }
            for f in findings[:25]
        ]
        instructions = {
            "task": (
                "You are a senior financial audit lead. Based ONLY on the verified rule-engine "
                "findings below, synthesize a concise executive summary and per-finding root cause "
                "and remediation action. Do NOT invent new numbers, findings, or extra JSON keys."
            ),
            "required_json_schema": {
                "executive_summary": "string (10-1200 chars)",
                "finding_annotations": [
                    {
                        "finding_id": "exact finding_id from input",
                        "root_cause": "concise root cause (<=300 chars)",
                        "action_item": "concrete remediation action (<=300 chars)",
                    }
                ],
            },
            "metrics": {
                "total_documents": metrics.total_documents,
                "total_records": metrics.total_records,
                "total_findings": metrics.total_findings,
                "total_financial_exposure": metrics.total_financial_exposure,
            },
            "findings": compact_findings,
        }
        return json.dumps(instructions, ensure_ascii=False)

    def _call_gemini_api(self, prompt: str) -> str:
        assert self.api_key is not None
        url = f"{self.API_BASE}/{self.config.gemini_model}:generateContent"
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        with httpx.Client(timeout=self.config.llm_timeout_seconds) as client:
            resp = client.post(
                url,
                params={"key": self.api_key},
                headers={"Content-Type": "application/json"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        candidates = data.get("candidates") or []
        if not candidates:
            raise ValueError("Gemini response contained no candidates")
        parts = candidates[0].get("content", {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        if not text.strip():
            raise ValueError("Gemini response contained empty text")
        return text
