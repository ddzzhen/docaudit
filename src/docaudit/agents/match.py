"""MatchAgent: Cross-document entity alignment and 3-way consistency verification."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Optional

from docaudit.agents.base import AgentBlackboard, BaseAgent
from docaudit.schemas import (
    AuditFinding,
    AuditStage,
    DocumentType,
    EvidencePointer,
    FindingCategory,
    MatchGroup,
    NormalizedRecord,
    Severity,
)


def _ptr(record: NormalizedRecord, field_name: str, note: str = "") -> EvidencePointer:
    base = record.cell_pointers.get(field_name) or record.cell_pointers["_row_anchor"]
    return base.model_copy(update={"note": note}) if note else base


class MatchAgent(BaseAgent):
    """Links Purchase Orders, Invoices, and Bank Statements and verifies cross-doc consistency."""

    name = "MatchAgent"
    stage = AuditStage.MATCH
    action = "match"

    def run(self, blackboard: AgentBlackboard) -> None:
        started = time.perf_counter()
        blackboard.match_groups.clear()

        pos = [r for r in blackboard.records if r.doc_type == DocumentType.PURCHASE_ORDER]
        invs = [r for r in blackboard.records if r.doc_type == DocumentType.INVOICE]
        stmts = [r for r in blackboard.records if r.doc_type == DocumentType.BANK_STATEMENT]

        po_by_key: dict[str, list[NormalizedRecord]] = defaultdict(list)
        for po in pos:
            if po.po_number:
                po_by_key[po.po_number].append(po)

        inv_by_po: dict[str, list[NormalizedRecord]] = defaultdict(list)
        inv_by_inv_no: dict[str, list[NormalizedRecord]] = defaultdict(list)
        orphan_invs: list[NormalizedRecord] = []

        for inv in invs:
            if inv.invoice_number:
                inv_by_inv_no[inv.invoice_number].append(inv)
            if inv.po_number and inv.po_number in po_by_key:
                inv_by_po[inv.po_number].append(inv)
            else:
                orphan_invs.append(inv)

        stmt_by_inv_no: dict[str, list[NormalizedRecord]] = defaultdict(list)
        stmt_by_po: dict[str, list[NormalizedRecord]] = defaultdict(list)
        used_stmt_ids: set[str] = set()

        for st in stmts:
            if st.invoice_number:
                stmt_by_inv_no[st.invoice_number].append(st)
            if st.po_number:
                stmt_by_po[st.po_number].append(st)

        group_idx = 0

        # 1. Build groups anchored on POs
        for po_no, po_list in po_by_key.items():
            matched_invs = inv_by_po.get(po_no, [])
            matched_stmts: list[NormalizedRecord] = []

            for inv in matched_invs:
                if inv.invoice_number:
                    for st in stmt_by_inv_no.get(inv.invoice_number, []):
                        if st.record_id not in used_stmt_ids:
                            matched_stmts.append(st)
                            used_stmt_ids.add(st.record_id)
            for st in stmt_by_po.get(po_no, []):
                if st.record_id not in used_stmt_ids:
                    matched_stmts.append(st)
                    used_stmt_ids.add(st.record_id)

            group_idx += 1
            group = self._evaluate_group(
                blackboard=blackboard,
                match_id=f"MCH-{group_idx:03d}",
                match_key=po_no,
                pos=po_list,
                invs=matched_invs,
                stmts=matched_stmts,
            )
            blackboard.match_groups.append(group)

        # 2. Build groups for Invoices without a matching PO
        for inv in orphan_invs:
            matched_stmts = []
            if inv.invoice_number:
                for st in stmt_by_inv_no.get(inv.invoice_number, []):
                    if st.record_id not in used_stmt_ids:
                        matched_stmts.append(st)
                        used_stmt_ids.add(st.record_id)

            group_idx += 1
            key = inv.invoice_number or inv.po_number or inv.record_id
            group = self._evaluate_group(
                blackboard=blackboard,
                match_id=f"MCH-{group_idx:03d}",
                match_key=key,
                pos=[],
                invs=[inv],
                stmts=matched_stmts,
            )
            blackboard.match_groups.append(group)

        # 3. Remaining Bank Statement entries with no matching Invoice or PO
        for st in stmts:
            if st.record_id in used_stmt_ids:
                continue
            group_idx += 1
            key = st.payment_id or st.invoice_number or st.record_id
            group = self._evaluate_group(
                blackboard=blackboard,
                match_id=f"MCH-{group_idx:03d}",
                match_key=key,
                pos=[],
                invs=[],
                stmts=[st],
            )
            blackboard.match_groups.append(group)

        blackboard.add_trace(
            stage=self.stage,
            agent=self.name,
            action="three_way_match",
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000,
            details=(
                f"Formed {len(blackboard.match_groups)} match group(s) from "
                f"{len(pos)} PO, {len(invs)} invoice, and {len(stmts)} statement record(s); "
                f"flagged {len(blackboard.findings)} cross-document consistency finding(s)"
            ),
        )

    def _evaluate_group(
        self,
        *,
        blackboard: AgentBlackboard,
        match_id: str,
        match_key: str,
        pos: list[NormalizedRecord],
        invs: list[NormalizedRecord],
        stmts: list[NormalizedRecord],
    ) -> MatchGroup:
        cfg = blackboard.config
        discrepancies: list[str] = []
        vendor = next(
            (r.vendor_canonical for r in (*pos, *invs, *stmts) if r.vendor_canonical),
            None,
        )

        # Case A: Invoice without matching PO
        if not pos and invs:
            for inv in invs:
                impact = max(0.0, inv.total_amount or 0.0)
                discrepancies.append(f"Invoice {inv.invoice_number or inv.record_id} has no matching PO")
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-M04",
                        category=FindingCategory.UNMATCHED_DOCUMENT,
                        severity=Severity.HIGH,
                        title=f"Unapproved Invoice Without Matching PO ({inv.invoice_number or inv.record_id})",
                        description=(
                            f"Invoice {inv.invoice_number or inv.record_id} for vendor "
                            f"{inv.vendor_name or 'UNKNOWN'} references PO {inv.po_number or '<missing>'}, "
                            "which does not exist in authorized Purchase Orders."
                        ),
                        expected_value="Valid authorized PO in Purchase Orders register",
                        actual_value=f"PO={inv.po_number or '<blank>'}, Amount={inv.total_amount}",
                        financial_impact=round(impact, 2),
                        currency=inv.currency or "USD",
                        evidence=[
                            _ptr(inv, "po_number", "Missing or unrecognized PO reference"),
                            _ptr(inv, "total_amount", "Unapproved invoice amount"),
                        ],
                        recommendation=(
                            "Place payment on hold and obtain retroactive PO approval or "
                            "reject invoice if unauthorized."
                        ),
                    )
                )

        # Case B: Bank payment without matching Invoice
        if not invs and stmts:
            for st in stmts:
                impact = max(0.0, st.total_amount or 0.0)
                discrepancies.append(f"Payment {st.payment_id or st.record_id} has no supporting invoice")
                blackboard.findings.append(
                    AuditFinding(
                        finding_id=blackboard.next_finding_id(),
                        rule_id="RULE-M04",
                        category=FindingCategory.UNMATCHED_DOCUMENT,
                        severity=Severity.CRITICAL,
                        title=f"Bank Disbursement Without Supporting Invoice ({st.payment_id or st.record_id})",
                        description=(
                            f"Bank statement disbursement {st.payment_id or st.record_id} to "
                            f"{st.vendor_name or 'UNKNOWN'} for {st.total_amount} references "
                            f"invoice {st.invoice_number or '<missing>'}, which cannot be matched to any invoice."
                        ),
                        expected_value="Approved matching vendor invoice",
                        actual_value=f"Payment={st.total_amount}, InvoiceRef={st.invoice_number or '<blank>'}",
                        financial_impact=round(impact, 2),
                        currency=st.currency or "USD",
                        evidence=[
                            _ptr(st, "payment_id", "Unmatched bank disbursement"),
                            _ptr(st, "total_amount", "Disbursed amount without invoice"),
                        ],
                        recommendation=(
                            "Investigate disbursement immediately for unauthorized payment or "
                            "missing vendor invoice documentation."
                        ),
                    )
                )

        # Case C: PO <-> Invoice consistency (Amount, Quantity, Chronology)
        if pos and invs:
            po_primary = pos[0]
            # Deduplicate identical invoice numbers for aggregate PO comparison to avoid double counting
            seen_inv_nos: set[str] = set()
            unique_invs: list[NormalizedRecord] = []
            for inv in invs:
                if inv.invoice_number and inv.invoice_number in seen_inv_nos:
                    continue
                if inv.invoice_number:
                    seen_inv_nos.add(inv.invoice_number)
                unique_invs.append(inv)

            po_total = sum(p.total_amount for p in pos if p.total_amount is not None)
            inv_total = sum(i.total_amount for i in unique_invs if i.total_amount is not None)
            has_po_amt = any(p.total_amount is not None for p in pos)
            has_inv_amt = any(i.total_amount is not None for i in unique_invs)

            if has_po_amt and has_inv_amt:
                diff = inv_total - po_total
                if abs(diff) > cfg.amount_tolerance_abs:
                    discrepancies.append(f"PO total {po_total:.2f} vs Invoice total {inv_total:.2f}")
                    sev = Severity.CRITICAL if abs(diff) >= 1000 or (po_total > 0 and abs(diff) / po_total > 0.15) else Severity.HIGH
                    evidence = [_ptr(p, "total_amount", f"PO authorized total ({p.po_number})") for p in pos]
                    evidence.extend(
                        _ptr(i, "total_amount", f"Invoiced total ({i.invoice_number or i.record_id})")
                        for i in unique_invs
                    )
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-M01",
                            category=FindingCategory.AMOUNT_MISMATCH,
                            severity=sev,
                            title=f"PO vs Invoice Amount Mismatch on {match_key}",
                            description=(
                                f"Invoiced total ({inv_total:,.2f}) differs from PO {match_key} "
                                f"authorized total ({po_total:,.2f}) by {diff:+,.2f}."
                            ),
                            expected_value=f"{po_total:,.2f}",
                            actual_value=f"{inv_total:,.2f}",
                            financial_impact=round(abs(diff), 2),
                            currency=po_primary.currency or unique_invs[0].currency or "USD",
                            evidence=evidence,
                            recommendation=(
                                "Reconcile variance against approved PO amendments or request a "
                                "vendor credit memo before settlement."
                            ),
                        )
                    )

            # Quantity mismatch
            has_po_qty = all(p.quantity is not None for p in pos)
            has_inv_qty = all(i.quantity is not None for i in unique_invs)
            if has_po_qty and has_inv_qty:
                po_qty = sum(p.quantity or 0.0 for p in pos)
                inv_qty = sum(i.quantity or 0.0 for i in unique_invs)
                if abs(inv_qty - po_qty) > 1e-6:
                    discrepancies.append(f"PO qty {po_qty:g} vs Invoice qty {inv_qty:g}")
                    ref_price = po_primary.unit_price or unique_invs[0].unit_price or 0.0
                    impact = abs(inv_qty - po_qty) * ref_price
                    evidence = [_ptr(p, "quantity", f"PO ordered qty ({p.po_number})") for p in pos]
                    evidence.extend(
                        _ptr(i, "quantity", f"Invoiced qty ({i.invoice_number or i.record_id})")
                        for i in unique_invs
                    )
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-M02",
                            category=FindingCategory.QUANTITY_MISMATCH,
                            severity=Severity.HIGH,
                            title=f"PO vs Invoice Quantity Mismatch on {match_key}",
                            description=(
                                f"Invoice quantity ({inv_qty:g}) does not match PO {match_key} "
                                f"authorized quantity ({po_qty:g})."
                            ),
                            expected_value=f"{po_qty:g}",
                            actual_value=f"{inv_qty:g}",
                            financial_impact=round(impact, 2),
                            currency=po_primary.currency or "USD",
                            evidence=evidence,
                            recommendation=(
                                "Verify goods receipt note (GRN) against billed units and "
                                "dispute over-billed quantities."
                            ),
                        )
                    )

            # Date chronology: Invoice dated before PO
            for inv in unique_invs:
                if po_primary.doc_date and inv.doc_date and inv.doc_date < po_primary.doc_date:
                    discrepancies.append(
                        f"Invoice date {inv.doc_date} precedes PO date {po_primary.doc_date}"
                    )
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-M03",
                            category=FindingCategory.DATE_MISMATCH,
                            severity=Severity.HIGH,
                            title=f"Invoice Dated Before Purchase Order ({inv.invoice_number or inv.record_id})",
                            description=(
                                f"Invoice {inv.invoice_number or inv.record_id} is dated "
                                f"{inv.doc_date.isoformat()}, which is {(po_primary.doc_date - inv.doc_date).days} "
                                f"day(s) earlier than PO {match_key} date {po_primary.doc_date.isoformat()}."
                            ),
                            expected_value=f">= {po_primary.doc_date.isoformat()}",
                            actual_value=inv.doc_date.isoformat(),
                            financial_impact=0.0,
                            currency=inv.currency or "USD",
                            evidence=[
                                _ptr(po_primary, "doc_date", f"PO issue date ({po_primary.po_number})"),
                                _ptr(inv, "doc_date", f"Earlier invoice date ({inv.invoice_number or inv.record_id})"),
                            ],
                            recommendation=(
                                "Audit procurement approval timeline for retroactive PO creation "
                                "(after-the-fact purchasing)."
                            ),
                        )
                    )

        # Case D: Invoice <-> Bank Statement consistency (Amount & Chronology)
        if invs and stmts:
            # Deduplicate duplicate invoices when checking settlement
            inv_unique = []
            seen = set()
            for i in invs:
                k = i.invoice_number or i.record_id
                if k not in seen:
                    seen.add(k)
                    inv_unique.append(i)

            inv_total = sum(i.total_amount for i in inv_unique if i.total_amount is not None)
            stmt_total = sum(s.total_amount for s in stmts if s.total_amount is not None)
            has_inv_amt = any(i.total_amount is not None for i in inv_unique)
            has_stmt_amt = any(s.total_amount is not None for s in stmts)

            # Only raise statement amount mismatch when it's not a pure duplicate payment (handled by RULE-A01)
            # or when a single payment itself disagrees with the invoice total
            if has_inv_amt and has_stmt_amt and len(stmts) == 1:
                diff = stmt_total - inv_total
                if abs(diff) > cfg.amount_tolerance_abs:
                    discrepancies.append(f"Invoice total {inv_total:.2f} vs Paid {stmt_total:.2f}")
                    sev = Severity.CRITICAL if diff > 0 else Severity.MEDIUM
                    evidence = [_ptr(i, "total_amount", f"Invoice total ({i.invoice_number or i.record_id})") for i in inv_unique]
                    evidence.extend(
                        _ptr(s, "total_amount", f"Bank settled amount ({s.payment_id or s.record_id})")
                        for s in stmts
                    )
                    blackboard.findings.append(
                        AuditFinding(
                            finding_id=blackboard.next_finding_id(),
                            rule_id="RULE-M01",
                            category=FindingCategory.AMOUNT_MISMATCH,
                            severity=sev,
                            title=f"Invoice vs Bank Payment Amount Mismatch on {match_key}",
                            description=(
                                f"Bank settlement ({stmt_total:,.2f}) differs from invoiced amount "
                                f"({inv_total:,.2f}) by {diff:+,.2f}."
                            ),
                            expected_value=f"{inv_total:,.2f}",
                            actual_value=f"{stmt_total:,.2f}",
                            financial_impact=round(abs(diff), 2),
                            currency=stmts[0].currency or "USD",
                            evidence=evidence,
                            recommendation=(
                                "Verify bank wire remittance advice and recover overpayment or "
                                "reconcile short-pay deduction."
                            ),
                        )
                    )

            # Payment before invoice date
            earliest_inv_date: Optional[tuple[NormalizedRecord, object]] = None
            for i in inv_unique:
                if i.doc_date is not None:
                    if earliest_inv_date is None or i.doc_date < earliest_inv_date[0].doc_date:  # type: ignore[operator]
                        earliest_inv_date = (i, i.doc_date)

            if earliest_inv_date is not None:
                ref_inv = earliest_inv_date[0]
                assert ref_inv.doc_date is not None
                for st in stmts:
                    if st.doc_date and st.doc_date < ref_inv.doc_date:
                        discrepancies.append(
                            f"Payment {st.payment_id} dated {st.doc_date} before invoice {ref_inv.doc_date}"
                        )
                        blackboard.findings.append(
                            AuditFinding(
                                finding_id=blackboard.next_finding_id(),
                                rule_id="RULE-M03",
                                category=FindingCategory.DATE_MISMATCH,
                                severity=Severity.HIGH,
                                title=f"Payment Settled Before Invoice Date ({st.payment_id or st.record_id})",
                                description=(
                                    f"Bank payment {st.payment_id or st.record_id} settled on "
                                    f"{st.doc_date.isoformat()}, prior to invoice {ref_inv.invoice_number or ref_inv.record_id} "
                                    f"date {ref_inv.doc_date.isoformat()}."
                                ),
                                expected_value=f">= {ref_inv.doc_date.isoformat()}",
                                actual_value=st.doc_date.isoformat(),
                                financial_impact=0.0,
                                currency=st.currency or "USD",
                                evidence=[
                                    _ptr(ref_inv, "doc_date", "Invoice issue date"),
                                    _ptr(st, "doc_date", "Earlier bank payment date"),
                                ],
                                recommendation=(
                                    "Confirm whether a prepayment/deposit was contractually "
                                    "authorized; otherwise flag control override."
                                ),
                            )
                        )

        # Determine final MatchGroup status & confidence
        present_types = sum(1 for grp in (pos, invs, stmts) if grp)
        if discrepancies:
            status = "discrepancy"
            confidence = 0.72 if present_types >= 2 else 0.50
        elif present_types == 3:
            status = "matched_3way"
            confidence = 0.99
        elif present_types == 2:
            status = "matched_2way"
            confidence = 0.85
        else:
            status = "unmatched"
            confidence = 0.40

        return MatchGroup(
            match_id=match_id,
            match_key=match_key,
            vendor_canonical=vendor,
            po_record_ids=[r.record_id for r in pos],
            invoice_record_ids=[r.record_id for r in invs],
            statement_record_ids=[r.record_id for r in stmts],
            status=status,
            confidence=confidence,
            discrepancy_notes=discrepancies,
        )
