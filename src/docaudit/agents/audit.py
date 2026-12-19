"""AuditAgent: Deterministic anomaly detection + optional guarded Gemini enrichment."""

from __future__ import annotations

import statistics
import time
from collections import defaultdict
from typing import Optional

from docaudit.agents.base import AgentBlackboard, BaseAgent
from docaudit.llm import GeminiAuditEnricher
from docaudit.schemas import (
    AuditFinding,
    AuditStage,
    DocumentType,
    EvidencePointer,
    FindingCategory,
    IngestedTable,
    NormalizedRecord,
    RunMetrics,
    Severity,
)


def _ptr(record: NormalizedRecord, field_name: str, note: str = "") -> EvidencePointer:
    base = record.cell_pointers.get(field_name) or record.cell_pointers["_row_anchor"]
    return base.model_copy(update={"note": note}) if note else base


class AuditAgent(BaseAgent):
    """Detects financial/operational anomalies and enriches findings with optional LLM synthesis."""

    name = "AuditAgent"
    stage = AuditStage.AUDIT
    action = "audit"

    def __init__(self, llm_enricher: Optional[GeminiAuditEnricher] = None) -> None:
        self._llm_enricher = llm_enricher

    def run(self, blackboard: AgentBlackboard) -> None:
        started = time.perf_counter()
        before_count = len(blackboard.findings)

        table_map = {doc.doc_id: doc for doc in blackboard.documents}
        record_map = {r.record_id: r for r in blackboard.records}

        self._detect_duplicate_payments(blackboard)
        self._detect_duplicate_invoices(blackboard)
        self._detect_unit_price_deviations(blackboard, record_map)
        self._detect_arithmetic_errors(blackboard)
        self._detect_missing_fields(blackboard, table_map)
        self._detect_date_out_of_bounds(blackboard)

        added = len(blackboard.findings) - before_count
        blackboard.add_trace(
            stage=self.stage,
            agent=self.name,
            action="rule_anomaly_detection",
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000,
            details=f"Rule engine detected {added} anomaly finding(s) (total: {len(blackboard.findings)})",
        )

        # Optional LLM enrichment with strict schema validation & 0-cost fallback
        t_llm = time.perf_counter()
        enricher = self._llm_enricher or GeminiAuditEnricher(blackboard.config)
        prelim_metrics = self._compute_preliminary_metrics(blackboard)
        enrichment, mode, reason = enricher.enrich_findings(
            blackboard.findings,
            prelim_metrics,
            telemetry=blackboard.telemetry,
        )
        blackboard.mode = mode
        blackboard.executive_summary = enrichment.executive_summary

        annotation_map = {a.finding_id: a for a in enrichment.finding_annotations}
        for idx, finding in enumerate(blackboard.findings):
            ann = annotation_map.get(finding.finding_id)
            if ann is not None:
                blackboard.findings[idx] = finding.model_copy(
                    update={
                        "root_cause": ann.root_cause,
                        "recommendation": ann.action_item,
                        "detection_source": "llm_enriched" if mode == "hybrid_llm" else "rule_engine",
                    }
                )

        trace_status = "ok" if mode == "hybrid_llm" else ("fallback" if mode == "degraded_rule_fallback" else "ok")
        blackboard.add_trace(
            stage=self.stage,
            agent=self.name,
            action="llm_enrichment",
            status=trace_status,
            duration_ms=(time.perf_counter() - t_llm) * 1000,
            details=reason,
        )

    def _detect_duplicate_payments(self, blackboard: AgentBlackboard) -> None:
        cfg = blackboard.config
        stmts = [r for r in blackboard.records if r.doc_type == DocumentType.BANK_STATEMENT]
        flagged_pairs: set[tuple[str, str]] = set()

        # 1. Duplicate disbursements referencing the same invoice number
        by_inv: dict[str, list[NormalizedRecord]] = defaultdict(list)
        for st in stmts:
            if st.invoice_number and (st.total_amount or 0.0) > 0:
                by_inv[st.invoice_number].append(st)

        for inv_no, group in by_inv.items():
            if len(group) < 2:
                continue
            group_sorted = sorted(group, key=lambda r: (r.doc_date or cfg.fiscal_period_start, r.row_number))
            first = group_sorted[0]
            for dup in group_sorted[1:]:
                pair_key = tuple(sorted((first.record_id, dup.record_id)))
                flagged_pairs.add(pair_key)
                impact = max(0.0, dup.total_amount or 0.0)
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-A01",
                        category=FindingCategory.DUPLICATE_PAYMENT,
                        severity=Severity.CRITICAL,
                        title=f"Duplicate Payment Detected for Invoice {inv_no}",
                        description=(
                            f"Invoice {inv_no} was paid multiple times: initial payment "
                            f"{first.payment_id or first.record_id} ({first.total_amount:,.2f} on "
                            f"{first.raw_date_str or 'unknown'}) and duplicate payment "
                            f"{dup.payment_id or dup.record_id} ({dup.total_amount:,.2f} on "
                            f"{dup.raw_date_str or 'unknown'})."
                        ),
                        expected_value="1 settlement per invoice",
                        actual_value=f"{len(group)} settlements ({dup.payment_id or dup.record_id} duplicates {first.payment_id or first.record_id})",
                        financial_impact=round(impact, 2),
                        currency=dup.currency or "USD",
                        evidence=[
                            _ptr(first, "payment_id", "Original bank payment"),
                            _ptr(first, "total_amount", "Original paid amount"),
                            _ptr(dup, "payment_id", "Duplicate bank payment"),
                            _ptr(dup, "total_amount", "Duplicate paid amount"),
                        ],
                        recommendation=(
                            "Initiate immediate bank recall or vendor refund claim for the "
                            "duplicate disbursement and enforce payment idempotency checks."
                        ),
                    )
                )

        # 2. Near-duplicate payments: same vendor + same amount within duplicate_window_days
        for i in range(len(stmts)):
            for j in range(i + 1, len(stmts)):
                a, b = stmts[i], stmts[j]
                pair_key = tuple(sorted((a.record_id, b.record_id)))
                if pair_key in flagged_pairs:
                    continue
                if not a.vendor_canonical or a.vendor_canonical != b.vendor_canonical:
                    continue
                if a.total_amount is None or b.total_amount is None or a.total_amount <= 0:
                    continue
                if abs(a.total_amount - b.total_amount) > cfg.amount_tolerance_abs:
                    continue
                if a.doc_date and b.doc_date:
                    delta_days = abs((b.doc_date - a.doc_date).days)
                    if delta_days <= cfg.duplicate_window_days:
                        flagged_pairs.add(pair_key)
                        blackboard.findings.append(
                            AuditFinding(
                                finding_id=blackboard.next_finding_id(),
                                rule_id="RULE-A01",
                                category=FindingCategory.DUPLICATE_PAYMENT,
                                severity=Severity.CRITICAL,
                                title=f"Suspected Duplicate Payment to {a.vendor_name or a.vendor_canonical}",
                                description=(
                                    f"Two disbursements of {a.total_amount:,.2f} were made to "
                                    f"{a.vendor_name or a.vendor_canonical} within {delta_days} day(s): "
                                    f"{a.payment_id or a.record_id} ({a.doc_date}) and "
                                    f"{b.payment_id or b.record_id} ({b.doc_date})."
                                ),
                                expected_value="Unique disbursement",
                                actual_value=f"2 matching payments of {a.total_amount:,.2f} in {delta_days}d window",
                                financial_impact=round(b.total_amount, 2),
                                currency=b.currency or "USD",
                                evidence=[
                                    _ptr(a, "total_amount", f"First payment ({a.payment_id or a.record_id})"),
                                    _ptr(b, "total_amount", f"Suspected duplicate ({b.payment_id or b.record_id})"),
                                ],
                                recommendation=(
                                    "Verify whether both disbursements correspond to distinct valid "
                                    "invoices; if not, recover duplicate funds from vendor."
                                ),
                            )
                        )

    def _detect_duplicate_invoices(self, blackboard: AgentBlackboard) -> None:
        invs = [r for r in blackboard.records if r.doc_type == DocumentType.INVOICE]
        by_inv: dict[str, list[NormalizedRecord]] = defaultdict(list)
        for inv in invs:
            if inv.invoice_number:
                by_inv[inv.invoice_number].append(inv)

        for inv_no, group in by_inv.items():
            if len(group) < 2:
                continue
            first = group[0]
            for dup in group[1:]:
                impact = max(0.0, dup.total_amount or 0.0)
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-A02",
                        category=FindingCategory.DUPLICATE_INVOICE,
                        severity=Severity.HIGH,
                        title=f"Duplicate Invoice Entry ({inv_no})",
                        description=(
                            f"Invoice number {inv_no} appears {len(group)} times in the invoice "
                            f"register (rows {first.row_number} and {dup.row_number})."
                        ),
                        expected_value="Unique invoice number per vendor",
                        actual_value=f"Duplicate row {dup.row_number} for {inv_no}",
                        financial_impact=round(impact, 2),
                        currency=dup.currency or "USD",
                        evidence=[
                            _ptr(first, "invoice_number", "First invoice entry"),
                            _ptr(dup, "invoice_number", "Duplicate invoice entry"),
                        ],
                        recommendation=(
                            "Block duplicate invoice in AP ledger and confirm no duplicate "
                            "disbursement was scheduled."
                        ),
                    )
                )

    def _detect_unit_price_deviations(
        self,
        blackboard: AgentBlackboard,
        record_map: dict[str, NormalizedRecord],
    ) -> None:
        cfg = blackboard.config
        checked_invs: set[str] = set()

        # 1. PO vs Invoice unit price check
        for mg in blackboard.match_groups:
            if not mg.po_record_ids or not mg.invoice_record_ids:
                continue
            pos = [record_map[rid] for rid in mg.po_record_ids if rid in record_map]
            invs = [record_map[rid] for rid in mg.invoice_record_ids if rid in record_map]
            po_by_sku = {p.item_sku: p for p in pos if p.item_sku and p.unit_price is not None}
            default_po = next((p for p in pos if p.unit_price is not None), None)

            for inv in invs:
                if inv.unit_price is None:
                    continue
                po = po_by_sku.get(inv.item_sku) if inv.item_sku else default_po
                if po is None:
                    po = default_po
                if po is None or po.unit_price is None or po.unit_price <= 0:
                    continue
                checked_invs.add(inv.record_id)
                pct_diff = abs(inv.unit_price - po.unit_price) / po.unit_price
                if pct_diff > cfg.unit_price_tolerance_pct:
                    sev = Severity.CRITICAL if pct_diff > cfg.unit_price_critical_pct else Severity.HIGH
                    qty = inv.quantity or po.quantity or 1.0
                    impact = abs(inv.unit_price - po.unit_price) * qty
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-A03",
                            category=FindingCategory.UNIT_PRICE_DEVIATION,
                            severity=sev,
                            title=f"Unit Price Deviation on {inv.invoice_number or inv.record_id} ({pct_diff * 100:.1f}%)",
                            description=(
                                f"Invoice {inv.invoice_number or inv.record_id} billed unit price "
                                f"{inv.unit_price:,.2f} vs PO {po.po_number} contracted rate "
                                f"{po.unit_price:,.2f} ({(inv.unit_price - po.unit_price) / po.unit_price * 100:+.1f}% "
                                f"deviation, exceeding {cfg.unit_price_tolerance_pct * 100:.0f}% policy tolerance)."
                            ),
                            expected_value=f"{po.unit_price:,.2f} (±{cfg.unit_price_tolerance_pct * 100:.0f}%)",
                            actual_value=f"{inv.unit_price:,.2f}",
                            financial_impact=round(impact, 2),
                            currency=inv.currency or "USD",
                            evidence=[
                                _ptr(po, "unit_price", f"Contracted PO unit price ({po.po_number})"),
                                _ptr(inv, "unit_price", f"Billed invoice unit price ({inv.invoice_number or inv.record_id})"),
                            ],
                            recommendation=(
                                "Reject over-priced line item or obtain procurement rate-override "
                                "approval with supplier credit note."
                            ),
                        )
                    )

        # 2. Baseline SKU price outlier check for invoices without PO
        sku_prices: dict[str, list[float]] = defaultdict(list)
        for r in blackboard.records:
            if r.item_sku and r.unit_price is not None and r.unit_price > 0:
                sku_prices[r.item_sku].append(r.unit_price)

        for inv in blackboard.records:
            if inv.doc_type != DocumentType.INVOICE or inv.record_id in checked_invs:
                continue
            if not inv.item_sku or inv.unit_price is None:
                continue
            prices = sku_prices.get(inv.item_sku, [])
            if len(prices) < 3:
                continue
            med = statistics.median(prices)
            if med <= 0:
                continue
            pct_diff = abs(inv.unit_price - med) / med
            if pct_diff > max(0.20, cfg.unit_price_critical_pct):
                qty = inv.quantity or 1.0
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-A03",
                        category=FindingCategory.UNIT_PRICE_DEVIATION,
                        severity=Severity.HIGH,
                        title=f"Statistical Unit Price Outlier on SKU {inv.item_sku}",
                        description=(
                            f"Invoice {inv.invoice_number or inv.record_id} unit price "
                            f"{inv.unit_price:,.2f} deviates {pct_diff * 100:.1f}% from dataset "
                            f"median rate {med:,.2f} for SKU {inv.item_sku}."
                        ),
                        expected_value=f"Median {med:,.2f}",
                        actual_value=f"{inv.unit_price:,.2f}",
                        financial_impact=round(abs(inv.unit_price - med) * qty, 2),
                        currency=inv.currency or "USD",
                        evidence=[_ptr(inv, "unit_price", f"Outlier unit price for SKU {inv.item_sku}")],
                        recommendation="Verify vendor price list and contract rate schedule for SKU.",
                    )
                )

    def _detect_arithmetic_errors(self, blackboard: AgentBlackboard) -> None:
        cfg = blackboard.config
        for rec in blackboard.records:
            if rec.doc_type not in (DocumentType.PURCHASE_ORDER, DocumentType.INVOICE):
                continue

            # Check qty * unit_price == subtotal (when subtotal exists)
            if rec.quantity is not None and rec.unit_price is not None:
                expected_sub = round(rec.quantity * rec.unit_price, 2)
                if rec.subtotal is not None and abs(expected_sub - rec.subtotal) > cfg.amount_tolerance_abs:
                    diff = abs(rec.subtotal - expected_sub)
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-A04",
                            category=FindingCategory.ARITHMETIC_ERROR,
                            severity=Severity.HIGH,
                            title=f"Line-Item Subtotal Arithmetic Error ({rec.invoice_number or rec.po_number or rec.record_id})",
                            description=(
                                f"Quantity ({rec.quantity:g}) × Unit Price ({rec.unit_price:,.2f}) = "
                                f"{expected_sub:,.2f}, but document reports subtotal {rec.subtotal:,.2f}."
                            ),
                            expected_value=f"{expected_sub:,.2f}",
                            actual_value=f"{rec.subtotal:,.2f}",
                            financial_impact=round(diff, 2),
                            currency=rec.currency or "USD",
                            evidence=[
                                _ptr(rec, "quantity", "Line quantity"),
                                _ptr(rec, "unit_price", "Line unit price"),
                                _ptr(rec, "subtotal", "Reported subtotal"),
                            ],
                            recommendation="Request corrected document from issuer before posting.",
                        )
                    )
                elif rec.subtotal is None and rec.total_amount is not None:
                    tax = rec.tax_amount or 0.0
                    expected_tot = round(expected_sub + tax, 2)
                    if abs(expected_tot - rec.total_amount) > cfg.amount_tolerance_abs:
                        diff = abs(rec.total_amount - expected_tot)
                        evidence = [
                            _ptr(rec, "quantity", "Line quantity"),
                            _ptr(rec, "unit_price", "Line unit price"),
                            _ptr(rec, "total_amount", "Reported total"),
                        ]
                        if "tax_amount" in rec.cell_pointers:
                            evidence.append(_ptr(rec, "tax_amount", "Reported tax"))
                        blackboard.findings.append(
                            AuditFinding(
                                finding_id=blackboard.next_finding_id(),
                                rule_id="RULE-A04",
                                category=FindingCategory.ARITHMETIC_ERROR,
                                severity=Severity.HIGH,
                                title=f"Document Total Arithmetic Error ({rec.invoice_number or rec.po_number or rec.record_id})",
                                description=(
                                    f"Computed total ({rec.quantity:g} × {rec.unit_price:,.2f} + "
                                    f"tax {tax:,.2f} = {expected_tot:,.2f}) does not match reported "
                                    f"total {rec.total_amount:,.2f}."
                                ),
                                expected_value=f"{expected_tot:,.2f}",
                                actual_value=f"{rec.total_amount:,.2f}",
                                financial_impact=round(diff, 2),
                                currency=rec.currency or "USD",
                                evidence=evidence,
                                recommendation="Hold payment and request a mathematically corrected invoice.",
                            )
                        )

            # Check subtotal + tax == total_amount
            if rec.subtotal is not None and rec.total_amount is not None:
                tax = rec.tax_amount or 0.0
                expected_tot = round(rec.subtotal + tax, 2)
                if abs(expected_tot - rec.total_amount) > cfg.amount_tolerance_abs:
                    diff = abs(rec.total_amount - expected_tot)
                    evidence = [
                        _ptr(rec, "subtotal", "Document subtotal"),
                        _ptr(rec, "total_amount", "Reported total"),
                    ]
                    if "tax_amount" in rec.cell_pointers:
                        evidence.append(_ptr(rec, "tax_amount", "Document tax"))
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-A04",
                            category=FindingCategory.ARITHMETIC_ERROR,
                            severity=Severity.HIGH,
                            title=f"Subtotal + Tax ≠ Total ({rec.invoice_number or rec.po_number or rec.record_id})",
                            description=(
                                f"Subtotal ({rec.subtotal:,.2f}) + Tax ({tax:,.2f}) = "
                                f"{expected_tot:,.2f}, conflicting with reported total {rec.total_amount:,.2f}."
                            ),
                            expected_value=f"{expected_tot:,.2f}",
                            actual_value=f"{rec.total_amount:,.2f}",
                            financial_impact=round(diff, 2),
                            currency=rec.currency or "USD",
                            evidence=evidence,
                            recommendation="Correct invoice total calculation prior to AP approval.",
                        )
                    )

    def _detect_missing_fields(
        self,
        blackboard: AgentBlackboard,
        table_map: dict[str, IngestedTable],
    ) -> None:
        required_by_type: dict[DocumentType, list[tuple[str, Severity]]] = {
            DocumentType.PURCHASE_ORDER: [
                ("po_number", Severity.HIGH),
                ("vendor_name", Severity.HIGH),
                ("doc_date", Severity.MEDIUM),
                ("total_amount", Severity.HIGH),
            ],
            DocumentType.INVOICE: [
                ("invoice_number", Severity.HIGH),
                ("vendor_name", Severity.HIGH),
                ("vendor_tax_id", Severity.MEDIUM),
                ("doc_date", Severity.MEDIUM),
                ("total_amount", Severity.HIGH),
                ("currency", Severity.LOW),
            ],
            DocumentType.BANK_STATEMENT: [
                ("payment_id", Severity.HIGH),
                ("vendor_name", Severity.MEDIUM),
                ("doc_date", Severity.MEDIUM),
                ("total_amount", Severity.HIGH),
            ],
        }

        for rec in blackboard.records:
            checks = required_by_type.get(rec.doc_type, [])
            for field_name, severity in checks:
                # For optional-column checks like vendor_tax_id or currency, only require if column exists in source table
                if field_name in {"vendor_tax_id", "currency"} and field_name not in rec.cell_pointers:
                    continue
                value = getattr(rec, field_name)
                # Don't double-flag malformed date string as missing; DATE_OUT_OF_BOUNDS handles invalid dates
                if field_name == "doc_date" and rec.raw_date_str:
                    continue
                if value is None or (isinstance(value, str) and not value.strip()):
                    doc_label = rec.invoice_number or rec.po_number or rec.payment_id or rec.record_id
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-A05",
                            category=FindingCategory.MISSING_FIELD,
                            severity=severity,
                            title=f"Missing Required Field '{field_name}' on {doc_label}",
                            description=(
                                f"Required field '{field_name}' is blank in {rec.filename} "
                                f"(row {rec.row_number}, document {doc_label})."
                            ),
                            expected_value=f"Non-empty {field_name}",
                            actual_value="<blank>",
                            financial_impact=0.0,
                            currency=rec.currency or "USD",
                            evidence=[
                                _ptr(rec, field_name, f"Missing required field '{field_name}'")
                            ],
                            recommendation=(
                                f"Obtain missing '{field_name}' from source document or vendor "
                                "master record before finalizing audit sign-off."
                            ),
                        )
                    )

    def _detect_date_out_of_bounds(self, blackboard: AgentBlackboard) -> None:
        cfg = blackboard.config
        for rec in blackboard.records:
            doc_label = rec.invoice_number or rec.po_number or rec.payment_id or rec.record_id
            if rec.raw_date_str and rec.doc_date is None:
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-A06",
                        category=FindingCategory.DATE_OUT_OF_BOUNDS,
                        severity=Severity.HIGH,
                        title=f"Invalid/Unparseable Date on {doc_label}",
                        description=(
                            f"Date value {rec.raw_date_str!r} in {rec.filename} row {rec.row_number} "
                            "is not a valid calendar date."
                        ),
                        expected_value="Valid ISO date (YYYY-MM-DD)",
                        actual_value=rec.raw_date_str,
                        financial_impact=0.0,
                        currency=rec.currency or "USD",
                        evidence=[_ptr(rec, "doc_date", "Malformed calendar date")],
                        recommendation="Verify original document timestamp and correct malformed date.",
                    )
                )
                continue

            if rec.doc_date is None:
                continue

            if rec.doc_date > cfg.audit_reference_date:
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-A06",
                        category=FindingCategory.DATE_OUT_OF_BOUNDS,
                        severity=Severity.HIGH,
                        title=f"Future-Dated Document Beyond Audit Cutoff ({doc_label})",
                        description=(
                            f"Document {doc_label} carries date {rec.doc_date.isoformat()}, "
                            f"which is {(rec.doc_date - cfg.audit_reference_date).days} day(s) "
                            f"after the audit cutoff date ({cfg.audit_reference_date.isoformat()})."
                        ),
                        expected_value=f"<= {cfg.audit_reference_date.isoformat()}",
                        actual_value=rec.doc_date.isoformat(),
                        financial_impact=0.0,
                        currency=rec.currency or "USD",
                        evidence=[_ptr(rec, "doc_date", "Future date beyond audit cutoff")],
                        recommendation="Investigate post-dated entry for premature revenue/expense recognition.",
                    )
                )
            elif rec.doc_date < cfg.fiscal_period_start or rec.doc_date > cfg.fiscal_period_end:
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-A06",
                        category=FindingCategory.DATE_OUT_OF_BOUNDS,
                        severity=Severity.MEDIUM,
                        title=f"Document Date Outside Fiscal Period ({doc_label})",
                        description=(
                            f"Document {doc_label} date {rec.doc_date.isoformat()} falls outside "
                            f"fiscal period [{cfg.fiscal_period_start.isoformat()}, {cfg.fiscal_period_end.isoformat()}]."
                        ),
                        expected_value=(
                            f"{cfg.fiscal_period_start.isoformat()} .. {cfg.fiscal_period_end.isoformat()}"
                        ),
                        actual_value=rec.doc_date.isoformat(),
                        financial_impact=0.0,
                        currency=rec.currency or "USD",
                        evidence=[_ptr(rec, "doc_date", "Date outside fiscal window")],
                        recommendation="Confirm accrual cutoff period and reclassify to appropriate fiscal year.",
                    )
                )

    @staticmethod
    def _compute_preliminary_metrics(blackboard: AgentBlackboard) -> RunMetrics:
        by_sev: dict[str, int] = defaultdict(int)
        by_cat: dict[str, int] = defaultdict(int)
        exposure = 0.0
        for f in blackboard.findings:
            by_sev[f.severity.value] += 1
            by_cat[f.category.value] += 1
            exposure += f.financial_impact

        return RunMetrics(
            total_documents=len(blackboard.documents),
            total_rows=sum(len(d.rows) for d in blackboard.documents),
            total_records=len(blackboard.records),
            matched_3way=sum(1 for m in blackboard.match_groups if m.status == "matched_3way"),
            matched_2way=sum(1 for m in blackboard.match_groups if m.status == "matched_2way"),
            discrepancy_groups=sum(1 for m in blackboard.match_groups if m.status == "discrepancy"),
            unmatched_groups=sum(1 for m in blackboard.match_groups if m.status == "unmatched"),
            total_findings=len(blackboard.findings),
            findings_by_severity=dict(by_sev),
            findings_by_category=dict(by_cat),
            total_financial_exposure=round(exposure, 2),
        )
