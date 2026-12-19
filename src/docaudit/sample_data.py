"""Deterministic synthetic enterprise Procure-to-Pay (P2P) audit dataset generator."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import openpyxl


def generate_enterprise_anomaly_dataset(output_dir: str | Path) -> list[Path]:
    """Generate a realistic multi-format P2P dataset containing clean & anomalous records.

    Produces:
      1. purchase_orders.xlsx  (Excel workbook)
      2. vendor_invoices.csv   (CSV ledger)
      3. bank_statement.json   (JSON bank settlement feed)
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # 1. Purchase Orders (.xlsx)
    po_path = out / "purchase_orders.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO_Register"
    po_headers = [
        "po_number",
        "vendor_name",
        "item_sku",
        "item_description",
        "quantity",
        "unit_price",
        "subtotal",
        "tax_amount",
        "total_amount",
        "currency",
        "po_date",
    ]
    ws.append(po_headers)
    po_rows = [
        ["PO-2026-1001", "Apex Cloud Solutions Inc.", "CLD-GPU-01", "Reserved GPU Compute Cluster", 10, 777.78, 7777.80, 622.20, 8400.00, "USD", "2026-10-01"],
        ["PO-2026-1002", "Nordic Office Logistics Ltd.", "OFF-DSK-02", "Ergonomic Standing Desks", 15, 200.00, 3000.00, 240.00, 3240.00, "USD", "2026-10-05"],
        ["PO-2026-1003", "Meridian Security Systems Corp.", "SEC-FW-03", "Enterprise Firewall Appliance", 10, 450.00, 4500.00, 360.00, 4860.00, "USD", "2026-10-12"],
        ["PO-2026-1004", "Helios Data Hardware LLC", "HW-SSD-04", "NVMe Enterprise Storage Pack", 20, 120.00, 2400.00, 192.00, 2592.00, "USD", "2026-10-18"],
        ["PO-2026-1005", "Atlas Consulting Group", "CNS-AUD-05", "SOC2 Readiness Advisory", 5, 600.00, 3000.00, 240.00, 3240.00, "USD", "2026-11-01"],
        ["PO-2026-1006", "Vanguard Freight Co.", "FRT-AIR-06", "Priority Air Freight", 8, 250.00, 2000.00, 160.00, 2160.00, "USD", "2026-11-15"],
        ["PO-2026-1007", "Cobalt Analytics Inc.", "SW-BI-07", "Annual Telemetry License", 12, 150.00, 1800.00, 144.00, 1944.00, "USD", "2026-12-01"],
    ]
    for row in po_rows:
        ws.append(row)
    wb.save(po_path)
    wb.close()

    # 2. Vendor Invoices (.csv)
    inv_path = out / "vendor_invoices.csv"
    inv_headers = [
        "invoice_number",
        "po_number",
        "vendor_name",
        "vendor_tax_id",
        "item_sku",
        "quantity",
        "unit_price",
        "subtotal",
        "tax_amount",
        "total_amount",
        "currency",
        "invoice_date",
        "due_date",
    ]
    inv_rows = [
        # Clean invoice (though paid twice in bank statement -> DUPLICATE_PAYMENT)
        ["INV-9001", "PO-2026-1001", "Apex Cloud Solutions LLC", "US-94-3310291", "CLD-GPU-01", "10", "777.78", "7777.80", "622.20", "8400.00", "USD", "2026-10-10", "2026-11-09"],
        # Clean invoice
        ["INV-9002", "PO-2026-1002", "Nordic Office Logistics Ltd.", "EU-55-8829104", "OFF-DSK-02", "15", "200.00", "3000.00", "240.00", "3240.00", "USD", "2026-10-14", "2026-11-13"],
        # Duplicate invoice submission of INV-9002 -> DUPLICATE_INVOICE
        ["INV-9002", "PO-2026-1002", "Nordic Office Logistics Ltd.", "EU-55-8829104", "OFF-DSK-02", "15", "200.00", "3000.00", "240.00", "3240.00", "USD", "2026-10-16", "2026-11-15"],
        # Unit price deviation (+20% vs PO 450 -> 540) + PO vs Invoice amount mismatch
        ["INV-9003", "PO-2026-1003", "Meridian Security Systems", "US-77-1182930", "SEC-FW-03", "10", "540.00", "5400.00", "432.00", "5832.00", "USD", "2026-10-25", "2026-11-24"],
        # Quantity mismatch (25 billed vs 20 ordered) + PO vs Invoice amount mismatch
        ["INV-9004", "PO-2026-1004", "Helios Data Hardware LLC", "US-81-4429103", "HW-SSD-04", "25", "120.00", "3000.00", "240.00", "3240.00", "USD", "2026-10-26", "2026-11-25"],
        # Arithmetic error: 3000 + 240 = 3240, but reported total is 3540 (+300 error)
        ["INV-9005", "PO-2026-1005", "Atlas Consulting Group", "US-63-9028114", "CNS-AUD-05", "5", "600.00", "3000.00", "240.00", "3540.00", "USD", "2026-11-08", "2026-12-08"],
        # Invoice dated before PO (2026-11-10 < 2026-11-15) + Missing vendor_tax_id
        ["INV-9006", "PO-2026-1006", "Vanguard Freight Co.", "", "FRT-AIR-06", "8", "250.00", "2000.00", "160.00", "2160.00", "USD", "2026-11-10", "2026-12-10"],
        # Date out of bounds (future date 2027-01-15 beyond audit cutoff 2026-12-19)
        ["INV-9007", "PO-2026-1007", "Cobalt Analytics Inc.", "US-42-7730198", "SW-BI-07", "12", "150.00", "1800.00", "144.00", "1944.00", "USD", "2027-01-15", "2027-02-14"],
        # Unapproved invoice referencing non-existent PO -> UNMATCHED_DOCUMENT
        ["INV-9099", "PO-2026-9999", "Kestrel Executive Advisors", "US-19-5501928", "ADV-EXT-99", "4", "1200.00", "4800.00", "0.00", "4800.00", "USD", "2026-11-22", "2026-12-22"],
    ]
    with inv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(inv_headers)
        writer.writerows(inv_rows)

    # 3. Bank Statement (.json)
    stmt_path = out / "bank_statement.json"
    stmt_payload = {
        "document_type": "bank_statement",
        "account_name": "Operating_AP_USD_8841",
        "period": "2026-Q4",
        "transactions": [
            {
                "payment_id": "PAY-7001",
                "invoice_number": "INV-9001",
                "po_number": "PO-2026-1001",
                "vendor_name": "Apex Cloud Solutions Inc.",
                "paid_amount": 8400.00,
                "currency": "USD",
                "payment_date": "2026-10-18",
                "status": "SETTLED",
            },
            # Duplicate payment for INV-9001 two days later!
            {
                "payment_id": "PAY-7002",
                "invoice_number": "INV-9001",
                "po_number": "PO-2026-1001",
                "vendor_name": "Apex Cloud Solutions Inc.",
                "paid_amount": 8400.00,
                "currency": "USD",
                "payment_date": "2026-10-20",
                "status": "SETTLED",
            },
            # Clean payment for INV-9002
            {
                "payment_id": "PAY-7003",
                "invoice_number": "INV-9002",
                "po_number": "PO-2026-1002",
                "vendor_name": "Nordic Office Logistics Ltd.",
                "paid_amount": 3240.00,
                "currency": "USD",
                "payment_date": "2026-10-28",
                "status": "SETTLED",
            },
            # Settled BEFORE invoice date (2026-10-20 < 2026-10-25)
            {
                "payment_id": "PAY-7004",
                "invoice_number": "INV-9003",
                "po_number": "PO-2026-1003",
                "vendor_name": "Meridian Security Systems Corp.",
                "paid_amount": 5832.00,
                "currency": "USD",
                "payment_date": "2026-10-20",
                "status": "SETTLED",
            },
            # Overpayment vs INV-9004 (paid 3490 vs invoiced 3240, +250)
            {
                "payment_id": "PAY-7005",
                "invoice_number": "INV-9004",
                "po_number": "PO-2026-1004",
                "vendor_name": "Helios Data Hardware LLC",
                "paid_amount": 3490.00,
                "currency": "USD",
                "payment_date": "2026-11-05",
                "status": "SETTLED",
            },
            # Payment matching INV-9005 reported total (which had arithmetic error)
            {
                "payment_id": "PAY-7006",
                "invoice_number": "INV-9005",
                "po_number": "PO-2026-1005",
                "vendor_name": "Atlas Consulting Group",
                "paid_amount": 3540.00,
                "currency": "USD",
                "payment_date": "2026-11-18",
                "status": "SETTLED",
            },
            # Clean settlement for INV-9006
            {
                "payment_id": "PAY-7007",
                "invoice_number": "INV-9006",
                "po_number": "PO-2026-1006",
                "vendor_name": "Vanguard Freight Co.",
                "paid_amount": 2160.00,
                "currency": "USD",
                "payment_date": "2026-11-25",
                "status": "SETTLED",
            },
            # Unsupported disbursement with NO matching invoice -> UNMATCHED_DOCUMENT (CRITICAL)
            {
                "payment_id": "PAY-7099",
                "invoice_number": "INV-8888",
                "po_number": "",
                "vendor_name": "Shadow Shell Consulting LLC",
                "paid_amount": 6200.00,
                "currency": "USD",
                "payment_date": "2026-12-03",
                "status": "SETTLED",
            },
        ],
    }
    stmt_path.write_text(json.dumps(stmt_payload, indent=2), encoding="utf-8")

    return [po_path, inv_path, stmt_path]


def generate_clean_baseline_dataset(output_dir: str | Path) -> list[Path]:
    """Generate a 100% compliant 3-way matched dataset expected to yield 0 findings."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    po_path = out / "clean_purchase_orders.csv"
    with po_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["po_number", "vendor_name", "item_sku", "quantity", "unit_price", "subtotal", "tax_amount", "total_amount", "currency", "po_date"])
        w.writerow(["PO-CLEAN-01", "Alpha Supply Inc.", "SKU-A1", "10", "100.00", "1000.00", "80.00", "1080.00", "USD", "2026-10-01"])
        w.writerow(["PO-CLEAN-02", "Beta Logistics Ltd.", "SKU-B2", "5", "400.00", "2000.00", "160.00", "2160.00", "USD", "2026-10-10"])

    inv_path = out / "clean_vendor_invoices.csv"
    with inv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["invoice_number", "po_number", "vendor_name", "vendor_tax_id", "item_sku", "quantity", "unit_price", "subtotal", "tax_amount", "total_amount", "currency", "invoice_date"])
        w.writerow(["INV-CLEAN-01", "PO-CLEAN-01", "Alpha Supply LLC", "US-11-1111111", "SKU-A1", "10", "100.00", "1000.00", "80.00", "1080.00", "USD", "2026-10-05"])
        w.writerow(["INV-CLEAN-02", "PO-CLEAN-02", "Beta Logistics Ltd.", "US-22-2222222", "SKU-B2", "5", "400.00", "2000.00", "160.00", "2160.00", "USD", "2026-10-15"])

    stmt_path = out / "clean_bank_statement.json"
    stmt_path.write_text(
        json.dumps(
            {
                "document_type": "bank_statement",
                "account_name": "Clean_AP_Account",
                "transactions": [
                    {
                        "payment_id": "PAY-CLEAN-01",
                        "invoice_number": "INV-CLEAN-01",
                        "po_number": "PO-CLEAN-01",
                        "vendor_name": "Alpha Supply Inc.",
                        "paid_amount": 1080.00,
                        "currency": "USD",
                        "payment_date": "2026-10-20",
                        "status": "SETTLED",
                    },
                    {
                        "payment_id": "PAY-CLEAN-02",
                        "invoice_number": "INV-CLEAN-02",
                        "po_number": "PO-CLEAN-02",
                        "vendor_name": "Beta Logistics Ltd.",
                        "paid_amount": 2160.00,
                        "currency": "USD",
                        "payment_date": "2026-10-28",
                        "status": "SETTLED",
                    },
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return [po_path, inv_path, stmt_path]
