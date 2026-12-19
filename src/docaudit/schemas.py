"""Strict Pydantic v2 schemas for DocAudit.

All models enforce ``extra='forbid'`` to reject hallucinated or unexpected fields.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def col_index_to_excel_letter(col_index: int) -> str:
    """Convert 1-indexed column number (1 -> 'A', 27 -> 'AA') to Excel letter."""
    if col_index < 1:
        raise ValueError(f"Column index must be >= 1, got {col_index}")
    letters: list[str] = []
    n = col_index
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(ord("A") + rem))
    return "".join(reversed(letters))


def make_cell_ref(row: int, col: int) -> str:
    """Return A1-style spreadsheet reference for 1-indexed (row, col)."""
    if row < 1 or col < 1:
        raise ValueError(f"Row and col must be >= 1, got row={row}, col={col}")
    return f"{col_index_to_excel_letter(col)}{row}"


class StrictModel(BaseModel):
    """Base model forbidding undeclared/hallucinated fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DocumentType(str, Enum):
    PURCHASE_ORDER = "purchase_order"
    INVOICE = "invoice"
    BANK_STATEMENT = "bank_statement"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class FindingCategory(str, Enum):
    AMOUNT_MISMATCH = "amount_mismatch"
    QUANTITY_MISMATCH = "quantity_mismatch"
    DATE_MISMATCH = "date_mismatch"
    ARITHMETIC_ERROR = "arithmetic_error"
    DUPLICATE_PAYMENT = "duplicate_payment"
    DUPLICATE_INVOICE = "duplicate_invoice"
    UNIT_PRICE_DEVIATION = "unit_price_deviation"
    MISSING_FIELD = "missing_field"
    DATE_OUT_OF_BOUNDS = "date_out_of_bounds"
    UNMATCHED_DOCUMENT = "unmatched_document"


class AuditStage(str, Enum):
    INIT = "init"
    INGEST = "ingest"
    MATCH = "match"
    AUDIT = "audit"
    REPORT = "report"
    COMPLETED = "completed"
    DEGRADED = "degraded"
    FAILED = "failed"


class EvidencePointer(StrictModel):
    """Exact provenance pointer to a source document cell/line."""

    doc_id: str = Field(..., min_length=1)
    doc_type: DocumentType
    filename: str = Field(..., min_length=1)
    page: int = Field(default=1, ge=1)
    sheet: str = Field(default="Sheet1", min_length=1)
    row: int = Field(..., ge=1)
    col: int = Field(..., ge=1)
    column_name: str = Field(..., min_length=1)
    cell_ref: str = Field(..., min_length=2)
    raw_value: str = Field(default="")
    note: str = Field(default="")

    @field_validator("cell_ref")
    @classmethod
    def validate_cell_ref(cls, v: str) -> str:
        if not any(ch.isalpha() for ch in v) or not any(ch.isdigit() for ch in v):
            raise ValueError(f"Invalid cell_ref format: {v!r}")
        return v.upper()


class IngestedTable(StrictModel):
    """Structured tabular representation of an ingested source document."""

    doc_id: str = Field(..., min_length=1)
    doc_type: DocumentType
    filename: str = Field(..., min_length=1)
    source_format: str = Field(..., min_length=1)
    page: int = Field(default=1, ge=1)
    sheet: str = Field(default="Sheet1", min_length=1)
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    row_numbers: list[int] = Field(default_factory=list)
    header_row_number: int = Field(default=1, ge=1)
    metadata: dict[str, str] = Field(default_factory=dict)


class NormalizedRecord(StrictModel):
    """Canonical financial line item with per-field cell pointers."""

    record_id: str = Field(..., min_length=1)
    doc_id: str = Field(..., min_length=1)
    doc_type: DocumentType
    filename: str = Field(..., min_length=1)
    page: int = Field(default=1, ge=1)
    sheet: str = Field(default="Sheet1", min_length=1)
    row_number: int = Field(..., ge=1)

    po_number: Optional[str] = None
    invoice_number: Optional[str] = None
    payment_id: Optional[str] = None

    vendor_name: Optional[str] = None
    vendor_canonical: Optional[str] = None
    vendor_tax_id: Optional[str] = None

    item_sku: Optional[str] = None
    item_description: Optional[str] = None

    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    subtotal: Optional[float] = None
    tax_amount: Optional[float] = None
    total_amount: Optional[float] = None
    currency: Optional[str] = None

    doc_date: Optional[date] = None
    due_date: Optional[date] = None
    raw_date_str: Optional[str] = None
    raw_due_date_str: Optional[str] = None
    payment_status: Optional[str] = None

    cell_pointers: dict[str, EvidencePointer] = Field(default_factory=dict)


class MatchGroup(StrictModel):
    """Cross-document 3-way match cluster (PO <-> Invoice <-> Bank Statement)."""

    match_id: str = Field(..., min_length=1)
    match_key: str = Field(..., min_length=1)
    vendor_canonical: Optional[str] = None
    po_record_ids: list[str] = Field(default_factory=list)
    invoice_record_ids: list[str] = Field(default_factory=list)
    statement_record_ids: list[str] = Field(default_factory=list)
    status: Literal["matched_3way", "matched_2way", "discrepancy", "unmatched"]
    confidence: float = Field(..., ge=0.0, le=1.0)
    discrepancy_notes: list[str] = Field(default_factory=list)


class AuditFinding(StrictModel):
    """Auditable conclusion with mandatory verified evidence pointers."""

    finding_id: str = Field(..., min_length=1)
    rule_id: str = Field(..., min_length=1)
    category: FindingCategory
    severity: Severity
    title: str = Field(..., min_length=3)
    description: str = Field(..., min_length=5)
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    financial_impact: float = Field(default=0.0, ge=0.0)
    currency: str = Field(default="USD", min_length=1)
    evidence: list[EvidencePointer] = Field(..., min_length=1)
    recommendation: str = Field(..., min_length=3)
    root_cause: Optional[str] = None
    detection_source: Literal["rule_engine", "llm_enriched"] = "rule_engine"


class FindingAnnotation(StrictModel):
    """Strict schema for per-finding LLM enrichment."""

    finding_id: str = Field(..., min_length=1)
    root_cause: str = Field(..., min_length=3, max_length=500)
    action_item: str = Field(..., min_length=3, max_length=500)


class LLMEnrichmentPayload(StrictModel):
    """Strict schema validating Gemini JSON output; rejects hallucinated keys."""

    executive_summary: str = Field(..., min_length=10, max_length=2000)
    finding_annotations: list[FindingAnnotation] = Field(default_factory=list)


class AgentTraceEntry(StrictModel):
    """Single step in the multi-agent execution trace."""

    timestamp: datetime
    stage: AuditStage
    agent: str = Field(..., min_length=1)
    action: str = Field(..., min_length=1)
    status: Literal["ok", "warning", "retried", "fallback", "blocked", "error"]
    duration_ms: float = Field(default=0.0, ge=0.0)
    details: str = Field(default="")


class CheckpointSummary(StrictModel):
    """Lightweight summary of a persisted FSM checkpoint."""

    stage: AuditStage
    timestamp: datetime
    payload_hash: str
    path: Optional[str] = None


class RunMetrics(StrictModel):
    """Quantitative operational & audit telemetry."""

    total_documents: int = Field(default=0, ge=0)
    total_rows: int = Field(default=0, ge=0)
    total_records: int = Field(default=0, ge=0)
    matched_3way: int = Field(default=0, ge=0)
    matched_2way: int = Field(default=0, ge=0)
    discrepancy_groups: int = Field(default=0, ge=0)
    unmatched_groups: int = Field(default=0, ge=0)
    total_findings: int = Field(default=0, ge=0)
    findings_by_severity: dict[str, int] = Field(default_factory=dict)
    findings_by_category: dict[str, int] = Field(default_factory=dict)
    total_financial_exposure: float = Field(default=0.0, ge=0.0)
    llm_calls: int = Field(default=0, ge=0)
    llm_fallbacks: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    guardrail_blocks: int = Field(default=0, ge=0)
    duration_ms: float = Field(default=0.0, ge=0.0)


class AuditReport(StrictModel):
    """Complete, schema-validated, evidence-traceable audit output."""

    run_id: str = Field(..., min_length=1)
    generated_at: datetime
    mode: Literal["hybrid_llm", "rule_engine_only", "degraded_rule_fallback"]
    final_stage: AuditStage
    executive_summary: str = Field(..., min_length=10)
    metrics: RunMetrics
    documents: list[IngestedTable] = Field(default_factory=list)
    records: list[NormalizedRecord] = Field(default_factory=list)
    match_groups: list[MatchGroup] = Field(default_factory=list)
    findings: list[AuditFinding] = Field(default_factory=list)
    evidence_integrity_verified: bool = Field(default=False)
    agent_trace: list[AgentTraceEntry] = Field(default_factory=list)
    checkpoints: list[CheckpointSummary] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
