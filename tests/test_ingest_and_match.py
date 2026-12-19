"""Unit tests for multi-format IngestAgent and 3-way MatchAgent."""

from __future__ import annotations

from pathlib import Path

from docaudit.agents.base import AgentBlackboard
from docaudit.agents.ingest import IngestAgent, canonicalize_vendor
from docaudit.agents.match import MatchAgent
from docaudit.config import AuditConfig
from docaudit.schemas import DocumentType, FindingCategory


def test_vendor_canonicalization() -> None:
    assert canonicalize_vendor("Apex Cloud Solutions Inc.") == "apex cloud solutions"
    assert canonicalize_vendor("APEX CLOUD SOLUTIONS LLC") == "apex cloud solutions"


def test_ingest_multi_format_csv_xlsx_json_markdown(
    tmp_path: Path, audit_config: AuditConfig, anomaly_dataset_files: list[Path]
) -> None:
    md_path = tmp_path / "extra_invoices.md"
    md_path.write_text(
        "# Supplemental Invoices\n\n"
        "| invoice_number | po_number | vendor_name | total_amount | invoice_date |\n"
        "|---|---|---|---|---|\n"
        "| INV-MD-01 | PO-MD-01 | Delta Services Inc. | 500.00 | 2026-11-12 |\n",
        encoding="utf-8",
    )

    bb = AgentBlackboard(
        run_id="test-ingest",
        config=audit_config,
        input_files=[*anomaly_dataset_files, md_path],
    )
    IngestAgent().run(bb)

    assert len(bb.documents) == 4
    formats = {d.source_format for d in bb.documents}
    assert formats == {"xlsx", "csv", "json", "md"}

    doc_types = {d.doc_type for d in bb.documents}
    assert {
        DocumentType.PURCHASE_ORDER,
        DocumentType.INVOICE,
        DocumentType.BANK_STATEMENT,
    }.issubset(doc_types)

    # Check cell-level evidence pointer precision on INV-9003 unit_price
    inv_9003 = next(r for r in bb.records if r.invoice_number == "INV-9003")
    ptr = inv_9003.cell_pointers["unit_price"]
    assert ptr.filename == "vendor_invoices.csv"
    assert ptr.row == 5
    assert ptr.col == 7
    assert ptr.cell_ref == "G5"
    assert ptr.raw_value == "540.00"


def test_match_agent_detects_cross_doc_discrepancies(
    audit_config: AuditConfig, anomaly_dataset_files: list[Path]
) -> None:
    bb = AgentBlackboard(
        run_id="test-match",
        config=audit_config,
        input_files=anomaly_dataset_files,
    )
    IngestAgent().run(bb)
    MatchAgent().run(bb)

    categories = {f.category for f in bb.findings}
    assert FindingCategory.AMOUNT_MISMATCH in categories
    assert FindingCategory.QUANTITY_MISMATCH in categories
    assert FindingCategory.DATE_MISMATCH in categories
    assert FindingCategory.UNMATCHED_DOCUMENT in categories

    # Every MatchAgent finding must include concrete cell-level evidence
    for f in bb.findings:
        assert len(f.evidence) >= 2
        for ptr in f.evidence:
            assert ptr.row >= 2
            assert ptr.col >= 1


def test_ingest_text_key_value_and_malformed_date_handling(
    tmp_path: Path, audit_config: AuditConfig
) -> None:
    txt = tmp_path / "vendor_invoices.txt"
    txt.write_text(
        "invoice_number: INV-TXT-01\n"
        "po_number: PO-TXT-01\n"
        "vendor_name: Aurora Labs Inc.\n"
        "total_amount: $1,250.50\n"
        "invoice_date: 2026-02-30\n",
        encoding="utf-8",
    )
    bb = AgentBlackboard(run_id="test-txt", config=audit_config, input_files=[txt])
    IngestAgent().run(bb)

    assert len(bb.documents) == 1
    assert len(bb.records) == 1
    rec = bb.records[0]
    assert rec.invoice_number == "INV-TXT-01"
    assert rec.total_amount == 1250.50
    assert rec.doc_date is None
    assert rec.raw_date_str == "2026-02-30"

