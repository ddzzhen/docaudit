# DocAudit Report — `run-f8c46903b4`

- **Generated At**: 2026-12-19T08:43:06.192667+00:00
- **Execution Mode**: `rule_engine_only`
- **Final FSM Stage**: `completed`
- **Evidence Integrity Verified**: `True`
- **Duration**: `44.1 ms`

## Executive Summary

Audited 3 document(s) covering 24 financial record(s). Detected 15 evidence-backed anomaly finding(s) (6 critical, 8 high, 1 medium) with an estimated gross exposure of $26,610.00. Primary risk clusters: amount mismatch (4), date mismatch (2), unmatched document (2). Immediate payment hold and vendor reconciliation are recommended for critical items.

## Key Metrics

| Metric | Value |
|---|---:|
| Documents Ingested | 3 |
| Normalized Records | 24 |
| Clean 3-Way Matches | 2 |
| Discrepancy Groups | 6 |
| Total Findings | 15 |
| Gross Financial Exposure | $26,610.00 |
| LLM Calls / Fallbacks | 0 / 0 |
| Retries / Guardrail Blocks | 0 / 0 |

## Audit Findings (Evidence-Linked)

### [CRITICAL] FND-001: Duplicate Payment Detected for Invoice INV-9001
- **Rule / Category**: `RULE-A01` / `duplicate_payment`
- **Description**: Invoice INV-9001 was paid multiple times: initial payment PAY-7001 (8,400.00 on 2026-10-18) and duplicate payment PAY-7002 (8,400.00 on 2026-10-20).
- **Expected vs Actual**: `1 settlement per invoice` vs `2 settlements (PAY-7002 duplicates PAY-7001)`
- **Financial Impact**: `$8,400.00` (USD)
- **Root Cause**: Duplicate disbursement likely caused by missing idempotency key or manual re-submission in AP batch.
- **Recommendation**: Initiate immediate bank recall or vendor refund claim for the duplicate disbursement and enforce payment idempotency checks.
- **Evidence Pointers**:
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `A2` / row 2, col 1 `payment_id`): `PAY-7001` — Original bank payment
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `E2` / row 2, col 5 `paid_amount`): `8400.0` — Original paid amount
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `A3` / row 3, col 1 `payment_id`): `PAY-7002` — Duplicate bank payment
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `E3` / row 3, col 5 `paid_amount`): `8400.0` — Duplicate paid amount

### [CRITICAL] FND-002: Bank Disbursement Without Supporting Invoice (PAY-7099)
- **Rule / Category**: `RULE-M04` / `unmatched_document`
- **Description**: Bank statement disbursement PAY-7099 to Shadow Shell Consulting LLC for 6200.0 references invoice INV-8888, which cannot be matched to any invoice.
- **Expected vs Actual**: `Approved matching vendor invoice` vs `Payment=6200.0, InvoiceRef=INV-8888`
- **Financial Impact**: `$6,200.00` (USD)
- **Root Cause**: Missing upstream authorization (PO) or downstream settlement record in the 3-way chain.
- **Recommendation**: Investigate disbursement immediately for unauthorized payment or missing vendor invoice documentation.
- **Evidence Pointers**:
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `A9` / row 9, col 1 `payment_id`): `PAY-7099` — Unmatched bank disbursement
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `E9` / row 9, col 5 `paid_amount`): `6200.0` — Disbursed amount without invoice

### [CRITICAL] FND-003: PO vs Invoice Amount Mismatch on PO-2026-1003
- **Rule / Category**: `RULE-M01` / `amount_mismatch`
- **Description**: Invoiced total (5,832.00) differs from PO PO-2026-1003 authorized total (4,860.00) by +972.00.
- **Expected vs Actual**: `4,860.00` vs `5,832.00`
- **Financial Impact**: `$972.00` (USD)
- **Root Cause**: Invoice or payment settlement diverged from PO authorized total without an approved change order.
- **Recommendation**: Reconcile variance against approved PO amendments or request a vendor credit memo before settlement.
- **Evidence Pointers**:
  - `purchase_orders.xlsx` (sheet `PO_Register`, page 1, cell `I4` / row 4, col 9 `total_amount`): `4860` — PO authorized total (PO-2026-1003)
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `J5` / row 5, col 10 `total_amount`): `5832.00` — Invoiced total (INV-9003)

### [CRITICAL] FND-004: Unit Price Deviation on INV-9003 (20.0%)
- **Rule / Category**: `RULE-A03` / `unit_price_deviation`
- **Description**: Invoice INV-9003 billed unit price 540.00 vs PO PO-2026-1003 contracted rate 450.00 (+20.0% deviation, exceeding 5% policy tolerance).
- **Expected vs Actual**: `450.00 (±5%)` vs `540.00`
- **Financial Impact**: `$900.00` (USD)
- **Root Cause**: Invoiced unit rate deviates from contracted PO rate beyond tolerance threshold.
- **Recommendation**: Reject over-priced line item or obtain procurement rate-override approval with supplier credit note.
- **Evidence Pointers**:
  - `purchase_orders.xlsx` (sheet `PO_Register`, page 1, cell `F4` / row 4, col 6 `unit_price`): `450` — Contracted PO unit price (PO-2026-1003)
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `G5` / row 5, col 7 `unit_price`): `540.00` — Billed invoice unit price (INV-9003)

### [CRITICAL] FND-005: PO vs Invoice Amount Mismatch on PO-2026-1004
- **Rule / Category**: `RULE-M01` / `amount_mismatch`
- **Description**: Invoiced total (3,240.00) differs from PO PO-2026-1004 authorized total (2,592.00) by +648.00.
- **Expected vs Actual**: `2,592.00` vs `3,240.00`
- **Financial Impact**: `$648.00` (USD)
- **Root Cause**: Invoice or payment settlement diverged from PO authorized total without an approved change order.
- **Recommendation**: Reconcile variance against approved PO amendments or request a vendor credit memo before settlement.
- **Evidence Pointers**:
  - `purchase_orders.xlsx` (sheet `PO_Register`, page 1, cell `I5` / row 5, col 9 `total_amount`): `2592` — PO authorized total (PO-2026-1004)
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `J6` / row 6, col 10 `total_amount`): `3240.00` — Invoiced total (INV-9004)

### [CRITICAL] FND-006: Invoice vs Bank Payment Amount Mismatch on PO-2026-1004
- **Rule / Category**: `RULE-M01` / `amount_mismatch`
- **Description**: Bank settlement (3,490.00) differs from invoiced amount (3,240.00) by +250.00.
- **Expected vs Actual**: `3,240.00` vs `3,490.00`
- **Financial Impact**: `$250.00` (USD)
- **Root Cause**: Invoice or payment settlement diverged from PO authorized total without an approved change order.
- **Recommendation**: Verify bank wire remittance advice and recover overpayment or reconcile short-pay deduction.
- **Evidence Pointers**:
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `J6` / row 6, col 10 `total_amount`): `3240.00` — Invoice total (INV-9004)
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `E6` / row 6, col 5 `paid_amount`): `3490.0` — Bank settled amount (PAY-7005)

### [HIGH] FND-007: Unapproved Invoice Without Matching PO (INV-9099)
- **Rule / Category**: `RULE-M04` / `unmatched_document`
- **Description**: Invoice INV-9099 for vendor Kestrel Executive Advisors references PO PO-2026-9999, which does not exist in authorized Purchase Orders.
- **Expected vs Actual**: `Valid authorized PO in Purchase Orders register` vs `PO=PO-2026-9999, Amount=4800.0`
- **Financial Impact**: `$4,800.00` (USD)
- **Root Cause**: Missing upstream authorization (PO) or downstream settlement record in the 3-way chain.
- **Recommendation**: Place payment on hold and obtain retroactive PO approval or reject invoice if unauthorized.
- **Evidence Pointers**:
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `B10` / row 10, col 2 `po_number`): `PO-2026-9999` — Missing or unrecognized PO reference
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `J10` / row 10, col 10 `total_amount`): `4800.00` — Unapproved invoice amount

### [HIGH] FND-008: Duplicate Invoice Entry (INV-9002)
- **Rule / Category**: `RULE-A02` / `duplicate_invoice`
- **Description**: Invoice number INV-9002 appears 2 times in the invoice register (rows 3 and 4).
- **Expected vs Actual**: `Unique invoice number per vendor` vs `Duplicate row 4 for INV-9002`
- **Financial Impact**: `$3,240.00` (USD)
- **Root Cause**: Vendor submitted the same invoice number multiple times or duplicate OCR/ERP import occurred.
- **Recommendation**: Block duplicate invoice in AP ledger and confirm no duplicate disbursement was scheduled.
- **Evidence Pointers**:
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `A3` / row 3, col 1 `invoice_number`): `INV-9002` — First invoice entry
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `A4` / row 4, col 1 `invoice_number`): `INV-9002` — Duplicate invoice entry

### [HIGH] FND-009: PO vs Invoice Quantity Mismatch on PO-2026-1004
- **Rule / Category**: `RULE-M02` / `quantity_mismatch`
- **Description**: Invoice quantity (25) does not match PO PO-2026-1004 authorized quantity (20).
- **Expected vs Actual**: `20` vs `25`
- **Financial Impact**: `$600.00` (USD)
- **Root Cause**: Invoiced quantity exceeds or differs from PO contracted units; receiving confirmation required.
- **Recommendation**: Verify goods receipt note (GRN) against billed units and dispute over-billed quantities.
- **Evidence Pointers**:
  - `purchase_orders.xlsx` (sheet `PO_Register`, page 1, cell `E5` / row 5, col 5 `quantity`): `20` — PO ordered qty (PO-2026-1004)
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `F6` / row 6, col 6 `quantity`): `25` — Invoiced qty (INV-9004)

### [HIGH] FND-010: Subtotal + Tax ≠ Total (INV-9005)
- **Rule / Category**: `RULE-A04` / `arithmetic_error`
- **Description**: Subtotal (3,000.00) + Tax (240.00) = 3,240.00, conflicting with reported total 3,540.00.
- **Expected vs Actual**: `3,240.00` vs `3,540.00`
- **Financial Impact**: `$300.00` (USD)
- **Root Cause**: Line-item subtotal/tax/total formula discrepancy on the source document.
- **Recommendation**: Correct invoice total calculation prior to AP approval.
- **Evidence Pointers**:
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `H7` / row 7, col 8 `subtotal`): `3000.00` — Document subtotal
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `J7` / row 7, col 10 `total_amount`): `3540.00` — Reported total
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `I7` / row 7, col 9 `tax_amount`): `240.00` — Document tax

### [HIGH] FND-011: PO vs Invoice Amount Mismatch on PO-2026-1005
- **Rule / Category**: `RULE-M01` / `amount_mismatch`
- **Description**: Invoiced total (3,540.00) differs from PO PO-2026-1005 authorized total (3,240.00) by +300.00.
- **Expected vs Actual**: `3,240.00` vs `3,540.00`
- **Financial Impact**: `$300.00` (USD)
- **Root Cause**: Invoice or payment settlement diverged from PO authorized total without an approved change order.
- **Recommendation**: Reconcile variance against approved PO amendments or request a vendor credit memo before settlement.
- **Evidence Pointers**:
  - `purchase_orders.xlsx` (sheet `PO_Register`, page 1, cell `I6` / row 6, col 9 `total_amount`): `3240` — PO authorized total (PO-2026-1005)
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `J7` / row 7, col 10 `total_amount`): `3540.00` — Invoiced total (INV-9005)

### [HIGH] FND-012: Future-Dated Document Beyond Audit Cutoff (INV-9007)
- **Rule / Category**: `RULE-A06` / `date_out_of_bounds`
- **Description**: Document INV-9007 carries date 2027-01-15, which is 27 day(s) after the audit cutoff date (2026-12-19).
- **Expected vs Actual**: `<= 2026-12-19` vs `2027-01-15`
- **Root Cause**: Transaction date violates fiscal period boundary, chronology, or audit cutoff date.
- **Recommendation**: Investigate post-dated entry for premature revenue/expense recognition.
- **Evidence Pointers**:
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `L9` / row 9, col 12 `invoice_date`): `2027-01-15` — Future date beyond audit cutoff

### [HIGH] FND-013: Payment Settled Before Invoice Date (PAY-7004)
- **Rule / Category**: `RULE-M03` / `date_mismatch`
- **Description**: Bank payment PAY-7004 settled on 2026-10-20, prior to invoice INV-9003 date 2026-10-25.
- **Expected vs Actual**: `>= 2026-10-25` vs `2026-10-20`
- **Root Cause**: Document sequencing error across PO, invoice, and bank settlement timestamps.
- **Recommendation**: Confirm whether a prepayment/deposit was contractually authorized; otherwise flag control override.
- **Evidence Pointers**:
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `L5` / row 5, col 12 `invoice_date`): `2026-10-25` — Invoice issue date
  - `bank_statement.json` (sheet `Operating_AP_USD_8841`, page 1, cell `G5` / row 5, col 7 `payment_date`): `2026-10-20` — Earlier bank payment date

### [HIGH] FND-014: Invoice Dated Before Purchase Order (INV-9006)
- **Rule / Category**: `RULE-M03` / `date_mismatch`
- **Description**: Invoice INV-9006 is dated 2026-11-10, which is 5 day(s) earlier than PO PO-2026-1006 date 2026-11-15.
- **Expected vs Actual**: `>= 2026-11-15` vs `2026-11-10`
- **Root Cause**: Document sequencing error across PO, invoice, and bank settlement timestamps.
- **Recommendation**: Audit procurement approval timeline for retroactive PO creation (after-the-fact purchasing).
- **Evidence Pointers**:
  - `purchase_orders.xlsx` (sheet `PO_Register`, page 1, cell `K7` / row 7, col 11 `po_date`): `2026-11-15` — PO issue date (PO-2026-1006)
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `L8` / row 8, col 12 `invoice_date`): `2026-11-10` — Earlier invoice date (INV-9006)

### [MEDIUM] FND-015: Missing Required Field 'vendor_tax_id' on INV-9006
- **Rule / Category**: `RULE-A05` / `missing_field`
- **Description**: Required field 'vendor_tax_id' is blank in vendor_invoices.csv (row 8, document INV-9006).
- **Expected vs Actual**: `Non-empty vendor_tax_id` vs `<blank>`
- **Root Cause**: Incomplete vendor/document master data bypassed AP intake validation.
- **Recommendation**: Obtain missing 'vendor_tax_id' from source document or vendor master record before finalizing audit sign-off.
- **Evidence Pointers**:
  - `vendor_invoices.csv` (sheet `CSV`, page 1, cell `D8` / row 8, col 4 `vendor_tax_id`): `<blank>` — Missing required field 'vendor_tax_id'

## 3-Way Match Summary

| Match ID | Key | Vendor | POs | Invoices | Payments | Status | Confidence |
|---|---|---|---:|---:|---:|---|---:|
| MCH-001 | PO-2026-1001 | apex cloud solutions | 1 | 1 | 2 | `matched_3way` | 0.99 |
| MCH-002 | PO-2026-1002 | nordic office logistics | 1 | 2 | 1 | `matched_3way` | 0.99 |
| MCH-003 | PO-2026-1003 | meridian security systems | 1 | 1 | 1 | `discrepancy` | 0.72 |
| MCH-004 | PO-2026-1004 | helios data hardware | 1 | 1 | 1 | `discrepancy` | 0.72 |
| MCH-005 | PO-2026-1005 | atlas consulting group | 1 | 1 | 1 | `discrepancy` | 0.72 |
| MCH-006 | PO-2026-1006 | vanguard freight | 1 | 1 | 1 | `discrepancy` | 0.72 |
| MCH-007 | PO-2026-1007 | cobalt analytics | 1 | 1 | 0 | `matched_2way` | 0.85 |
| MCH-008 | INV-9099 | kestrel executive advisors | 0 | 1 | 0 | `discrepancy` | 0.50 |
| MCH-009 | PAY-7099 | shadow shell consulting | 0 | 0 | 1 | `discrepancy` | 0.50 |

## Agent Execution Trace

| Stage | Agent | Action | Status | Duration (ms) | Details |
|---|---|---|---|---:|---|
| `ingest` | IngestAgent | `parse:purchase_orders.xlsx` | `ok` | 9.9 | Extracted 1 table(s), 7 row(s) from purchase_orders.xlsx |
| `ingest` | IngestAgent | `parse:vendor_invoices.csv` | `ok` | 1.7 | Extracted 1 table(s), 9 row(s) from vendor_invoices.csv |
| `ingest` | IngestAgent | `parse:bank_statement.json` | `ok` | 1.2 | Extracted 1 table(s), 8 row(s) from bank_statement.json |
| `ingest` | IngestAgent | `ingest_complete` | `ok` | 12.9 | Ingested 3 document table(s) and 24 normalized record(s) |
| `match` | MatchAgent | `three_way_match` | `ok` | 1.0 | Formed 9 match group(s) from 7 PO, 9 invoice, and 8 statement record(s); flagged 9 cross-document consistency finding(s) |
| `audit` | AuditAgent | `rule_anomaly_detection` | `ok` | 0.4 | Rule engine detected 6 anomaly finding(s) (total: 15) |
| `audit` | AuditAgent | `llm_enrichment` | `ok` | 0.2 | LLM disabled by config; used deterministic rule engine |
| `report` | ReportAgent | `verify_evidence_and_assemble` | `ok` | 0.2 | Verified 31 cell-level evidence pointer(s) across 15 finding(s) |
