"""Unit tests for AuditAgent anomaly rules and LLM enrichment / fallback."""

from __future__ import annotations

import json
from pathlib import Path

from docaudit.agents.audit import AuditAgent
from docaudit.agents.base import AgentBlackboard
from docaudit.agents.ingest import IngestAgent
from docaudit.agents.match import MatchAgent
from docaudit.config import AuditConfig
from docaudit.llm import GeminiAuditEnricher
from docaudit.schemas import FindingCategory


def test_anomaly_detection_rules_cover_all_categories(
    audit_config: AuditConfig, anomaly_dataset_files: list[Path]
) -> None:
    bb = AgentBlackboard(
        run_id="test-audit",
        config=audit_config,
        input_files=anomaly_dataset_files,
    )
    IngestAgent().run(bb)
    MatchAgent().run(bb)
    AuditAgent().run(bb)

    cats = {f.category for f in bb.findings}
    expected = {
        FindingCategory.DUPLICATE_PAYMENT,
        FindingCategory.DUPLICATE_INVOICE,
        FindingCategory.UNIT_PRICE_DEVIATION,
        FindingCategory.ARITHMETIC_ERROR,
        FindingCategory.MISSING_FIELD,
        FindingCategory.DATE_OUT_OF_BOUNDS,
        FindingCategory.AMOUNT_MISMATCH,
        FindingCategory.QUANTITY_MISMATCH,
        FindingCategory.DATE_MISMATCH,
        FindingCategory.UNMATCHED_DOCUMENT,
    }
    assert expected.issubset(cats)

    # Missing vendor_tax_id finding must point to the exact blank cell D8 in vendor_invoices.csv
    missing = next(f for f in bb.findings if f.category == FindingCategory.MISSING_FIELD)
    assert missing.evidence[0].column_name == "vendor_tax_id"
    assert missing.evidence[0].cell_ref == "D8"
    assert missing.evidence[0].raw_value == ""


def test_near_duplicate_payment_without_shared_invoice_ref(
    tmp_path: Path, audit_config: AuditConfig
) -> None:
    stmt = tmp_path / "bank_statement.json"
    stmt.write_text(
        json.dumps(
            {
                "document_type": "bank_statement",
                "transactions": [
                    {
                        "payment_id": "PAY-1",
                        "invoice_number": "",
                        "vendor_name": "Acme Corp.",
                        "paid_amount": 1500.00,
                        "currency": "USD",
                        "payment_date": "2026-11-01",
                    },
                    {
                        "payment_id": "PAY-2",
                        "invoice_number": "",
                        "vendor_name": "ACME INC",
                        "paid_amount": 1500.00,
                        "currency": "USD",
                        "payment_date": "2026-11-03",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    bb = AgentBlackboard(run_id="test-near-dup", config=audit_config, input_files=[stmt])
    IngestAgent().run(bb)
    MatchAgent().run(bb)
    AuditAgent().run(bb)

    dup_findings = [f for f in bb.findings if f.category == FindingCategory.DUPLICATE_PAYMENT]
    assert len(dup_findings) == 1
    assert dup_findings[0].financial_impact == 1500.0


def test_llm_enrichment_success_and_hallucination_fallback(
    audit_config: AuditConfig, anomaly_dataset_files: list[Path], monkeypatch
) -> None:
    # 1. Valid mocked Gemini JSON enriches report in hybrid_llm mode
    cfg_llm = audit_config.model_copy(update={"enable_llm": True, "llm_max_retries": 0})
    enricher = GeminiAuditEnricher(cfg_llm)
    enricher.api_key = "fake-test-key"
    enricher.key_source = "test"

    valid_json = json.dumps(
        {
            "executive_summary": "Mocked Gemini verified executive summary of 15 critical/high audit issues.",
            "finding_annotations": [
                {
                    "finding_id": "FND-001",
                    "root_cause": "AP batch rerun lacked idempotency lock.",
                    "action_item": "Recall duplicate wire immediately.",
                }
            ],
        }
    )
    monkeypatch.setattr(enricher, "_call_gemini_api", lambda prompt: valid_json)

    bb = AgentBlackboard(run_id="test-llm-ok", config=cfg_llm, input_files=anomaly_dataset_files)
    IngestAgent().run(bb)
    MatchAgent().run(bb)
    AuditAgent(llm_enricher=enricher).run(bb)

    assert bb.mode == "hybrid_llm"
    assert "Mocked Gemini" in bb.executive_summary
    assert bb.telemetry.llm_calls == 1
    assert bb.telemetry.llm_fallbacks == 0
    assert bb.findings[0].detection_source == "llm_enriched"

    # 2. Hallucinated extra field in Gemini JSON triggers SchemaGuard rejection & clean rule fallback
    bad_json = json.dumps(
        {
            "executive_summary": "Summary with illegal hallucinated field.",
            "finding_annotations": [],
            "invented_score": 999,
        }
    )
    monkeypatch.setattr(enricher, "_call_gemini_api", lambda prompt: bad_json)

    bb2 = AgentBlackboard(run_id="test-llm-fallback", config=cfg_llm, input_files=anomaly_dataset_files)
    IngestAgent().run(bb2)
    MatchAgent().run(bb2)
    AuditAgent(llm_enricher=enricher).run(bb2)

    assert bb2.mode == "degraded_rule_fallback"
    assert bb2.telemetry.llm_fallbacks == 1
    assert bb2.telemetry.guardrail_blocks >= 1
    assert len(bb2.findings) >= 10
