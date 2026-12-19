"""IngestAgent: Multi-format document parsing into structured cell-indexed tables."""

from __future__ import annotations

import csv
import json
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import openpyxl
from pypdf import PdfReader

from docaudit.agents.base import AgentBlackboard, BaseAgent
from docaudit.guardrails import SecurityGuard
from docaudit.schemas import (
    AuditStage,
    DocumentType,
    EvidencePointer,
    IngestedTable,
    NormalizedRecord,
    make_cell_ref,
)

HEADER_ALIASES: dict[str, set[str]] = {
    "po_number": {"po_number", "po_no", "po_id", "po", "order_id", "order_no", "purchase_order", "采购单号", "订单号"},
    "invoice_number": {"invoice_number", "invoice_no", "invoice_id", "inv_no", "inv_id", "invoice", "发票号", "发票编号"},
    "payment_id": {"payment_id", "txn_id", "transaction_id", "ref_id", "bank_ref", "voucher_no", "流水号", "付款编号"},
    "vendor_name": {"vendor_name", "vendor", "supplier", "supplier_name", "payee", "counterparty", "供应商", "收款方"},
    "vendor_tax_id": {"vendor_tax_id", "tax_id", "tin", "ein", "vat_id", "税号"},
    "item_sku": {"item_sku", "sku", "item_code", "product_code", "material_code", "物料编码"},
    "item_description": {"item_description", "description", "item", "item_name", "line_item", "memo", "摘要", "品名"},
    "quantity": {"quantity", "qty", "units", "count", "数量"},
    "unit_price": {"unit_price", "price", "rate", "unit_cost", "单价"},
    "subtotal": {"subtotal", "net_amount", "line_total", "sub_total", "小计"},
    "tax_amount": {"tax_amount", "tax", "vat", "gst", "税额"},
    "total_amount": {
        "total_amount",
        "total",
        "amount",
        "gross_amount",
        "paid_amount",
        "payment_amount",
        "invoice_amount",
        "po_amount",
        "金额",
        "总金额",
        "实付金额",
    },
    "currency": {"currency", "curr", "ccy", "币种"},
    "doc_date": {
        "doc_date",
        "date",
        "po_date",
        "order_date",
        "invoice_date",
        "payment_date",
        "txn_date",
        "posting_date",
        "日期",
        "订单日期",
        "开票日期",
        "付款日期",
    },
    "due_date": {"due_date", "payment_due", "到期日"},
    "payment_status": {"payment_status", "status", "state", "状态"},
}

LEGAL_SUFFIX_RE = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|plc|gmbh|pte)\b\.?",
    re.IGNORECASE,
)


def normalize_header(raw: str) -> str:
    cleaned = raw.strip().lower()
    cleaned = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", cleaned)
    return cleaned.strip("_")


def map_header_to_field(raw_header: str) -> Optional[str]:
    norm = normalize_header(raw_header)
    for field_name, aliases in HEADER_ALIASES.items():
        if norm in aliases:
            return field_name
    return None


def canonicalize_vendor(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    s = LEGAL_SUFFIX_RE.sub("", name)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s.lower()).strip()
    s = re.sub(r"\s+", " ", s)
    return s or None


def normalize_id_token(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    cleaned = val.strip().upper()
    if cleaned in {"", "N/A", "NA", "NONE", "NULL", "-"}:
        return None
    return cleaned


def parse_number(raw: str) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s.upper() in {"N/A", "NA", "NONE", "NULL", "-"}:
        return None
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    s = re.sub(r"[$€£¥,\s]", "", s)
    s = re.sub(r"^(USD|EUR|GBP|CNY|RMB)", "", s, flags=re.IGNORECASE)
    try:
        val = float(s)
        return -val if negative else val
    except ValueError:
        return None


def parse_date(raw: str) -> Optional[date]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s.upper() in {"N/A", "NA", "NONE", "NULL", "-"}:
        return None
    # Strip ISO timestamp suffix if present
    if "T" in s and len(s) >= 10:
        s = s.split("T", 1)[0]
    if " " in s and re.match(r"^\d{4}-\d{2}-\d{2}\s", s):
        s = s.split(" ", 1)[0]
    formats = (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y.%m.%d",
        "%d-%b-%Y",
        "%b %d, %Y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def infer_document_type(filename: str, headers: list[str]) -> DocumentType:
    fname = filename.lower()
    mapped = {map_header_to_field(h) for h in headers}

    if any(k in fname for k in ("statement", "stmt", "bank", "payment", "ledger")):
        return DocumentType.BANK_STATEMENT
    if any(k in fname for k in ("invoice", "inv_", "inv-", "bill")):
        return DocumentType.INVOICE
    if any(k in fname for k in ("purchase_order", "purchase-order", "po_", "po-", "orders")):
        return DocumentType.PURCHASE_ORDER

    if "payment_id" in mapped:
        return DocumentType.BANK_STATEMENT
    if "invoice_number" in mapped:
        return DocumentType.INVOICE
    if "po_number" in mapped:
        return DocumentType.PURCHASE_ORDER
    return DocumentType.UNKNOWN


def _cell_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


class IngestAgent(BaseAgent):
    """Parses CSV, XLSX, JSON, Markdown/TXT, and PDF files into cell-indexed tables."""

    name = "IngestAgent"
    stage = AuditStage.INGEST
    action = "ingest"

    def run(self, blackboard: AgentBlackboard) -> None:
        started = time.perf_counter()
        blackboard.documents.clear()
        blackboard.records.clear()

        doc_counter = 0
        rec_counter = 0

        for raw_path in blackboard.input_files:
            t0 = time.perf_counter()
            validated_path = SecurityGuard.validate_file(
                raw_path,
                allowed_extensions=blackboard.config.allowed_extensions,
                max_size_bytes=blackboard.config.max_file_size_bytes,
                telemetry=blackboard.telemetry,
            )
            tables = self._parse_file(validated_path, start_index=doc_counter + 1)
            for table in tables:
                doc_counter += 1
                table.doc_id = f"DOC-{doc_counter:03d}"
                blackboard.documents.append(table)
                records = self._normalize_table(table, start_index=rec_counter + 1)
                rec_counter += len(records)
                blackboard.records.extend(records)

            blackboard.add_trace(
                stage=self.stage,
                agent=self.name,
                action=f"parse:{validated_path.name}",
                status="ok",
                duration_ms=(time.perf_counter() - t0) * 1000,
                details=(
                    f"Extracted {len(tables)} table(s), "
                    f"{sum(len(t.rows) for t in tables)} row(s) from {validated_path.name}"
                ),
            )

        blackboard.add_trace(
            stage=self.stage,
            agent=self.name,
            action="ingest_complete",
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000,
            details=(
                f"Ingested {len(blackboard.documents)} document table(s) and "
                f"{len(blackboard.records)} normalized record(s)"
            ),
        )

    def _parse_file(self, path: Path, start_index: int) -> list[IngestedTable]:
        ext = path.suffix.lower()
        if ext == ".csv":
            return self._parse_csv(path, start_index)
        if ext == ".xlsx":
            return self._parse_xlsx(path, start_index)
        if ext == ".json":
            return self._parse_json(path, start_index)
        if ext in {".txt", ".md"}:
            return self._parse_text_or_markdown(path, start_index)
        if ext == ".pdf":
            return self._parse_pdf(path, start_index)
        raise ValueError(f"Unsupported extension: {ext}")

    def _parse_csv(self, path: Path, start_index: int) -> list[IngestedTable]:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = list(csv.reader(fh))
        if not reader:
            return []
        headers = [_cell_str(h) for h in reader[0]]
        rows: list[list[str]] = []
        row_numbers: list[int] = []
        for idx, row in enumerate(reader[1:], start=2):
            if not any(_cell_str(c) for c in row):
                continue
            padded = [_cell_str(c) for c in row]
            if len(padded) < len(headers):
                padded.extend([""] * (len(headers) - len(padded)))
            rows.append(padded[: len(headers)])
            row_numbers.append(idx)

        return [
            IngestedTable(
                doc_id=f"DOC-{start_index:03d}",
                doc_type=infer_document_type(path.name, headers),
                filename=path.name,
                source_format="csv",
                page=1,
                sheet="CSV",
                headers=headers,
                rows=rows,
                row_numbers=row_numbers,
                header_row_number=1,
                metadata={"path": str(path)},
            )
        ]

    def _parse_xlsx(self, path: Path, start_index: int) -> list[IngestedTable]:
        wb = openpyxl.load_workbook(path, data_only=True)
        tables: list[IngestedTable] = []
        for sheet_idx, sheet_name in enumerate(wb.sheetnames, start=1):
            ws = wb[sheet_name]
            all_rows = list(ws.iter_rows(values_only=True))
            if not all_rows:
                continue
            header_row_idx = 1
            headers: list[str] = []
            for idx, r in enumerate(all_rows, start=1):
                if any(_cell_str(v) for v in r):
                    header_row_idx = idx
                    headers = [_cell_str(v) for v in r]
                    # Trim trailing empty header columns
                    while headers and headers[-1] == "":
                        headers.pop()
                    break
            if not headers:
                continue

            rows: list[list[str]] = []
            row_numbers: list[int] = []
            for idx, r in enumerate(all_rows[header_row_idx:], start=header_row_idx + 1):
                vals = [_cell_str(r[c] if c < len(r) else "") for c in range(len(headers))]
                if not any(vals):
                    continue
                rows.append(vals)
                row_numbers.append(idx)

            doc_type = infer_document_type(f"{path.name}_{sheet_name}", headers)
            tables.append(
                IngestedTable(
                    doc_id=f"DOC-{start_index + len(tables):03d}",
                    doc_type=doc_type,
                    filename=path.name,
                    source_format="xlsx",
                    page=sheet_idx,
                    sheet=sheet_name,
                    headers=headers,
                    rows=rows,
                    row_numbers=row_numbers,
                    header_row_number=header_row_idx,
                    metadata={"path": str(path), "sheet": sheet_name},
                )
            )
        wb.close()
        return tables

    def _parse_json(self, path: Path, start_index: int) -> list[IngestedTable]:
        raw = json.loads(path.read_text(encoding="utf-8"))
        doc_type_hint: Optional[str] = None
        sheet_name = "JSON"
        records_raw: list[dict[str, Any]] = []

        if isinstance(raw, list):
            records_raw = [item for item in raw if isinstance(item, dict)]
        elif isinstance(raw, dict):
            doc_type_hint = raw.get("document_type") or raw.get("doc_type")
            sheet_name = str(raw.get("sheet") or raw.get("account_name") or "JSON")
            for key in ("records", "rows", "transactions", "items", "invoices", "orders"):
                if isinstance(raw.get(key), list):
                    records_raw = [item for item in raw[key] if isinstance(item, dict)]
                    break
            if not records_raw:
                records_raw = [raw]

        if not records_raw:
            return []

        headers: list[str] = []
        for rec in records_raw:
            for k in rec.keys():
                if k not in headers:
                    headers.append(str(k))

        rows: list[list[str]] = []
        row_numbers: list[int] = []
        for idx, rec in enumerate(records_raw, start=2):
            rows.append([_cell_str(rec.get(h, "")) for h in headers])
            row_numbers.append(idx)

        inferred = infer_document_type(path.name, headers)
        if doc_type_hint:
            try:
                inferred = DocumentType(str(doc_type_hint).lower())
            except ValueError:
                pass

        return [
            IngestedTable(
                doc_id=f"DOC-{start_index:03d}",
                doc_type=inferred,
                filename=path.name,
                source_format="json",
                page=1,
                sheet=sheet_name,
                headers=headers,
                rows=rows,
                row_numbers=row_numbers,
                header_row_number=1,
                metadata={"path": str(path)},
            )
        ]

    def _parse_text_or_markdown(self, path: Path, start_index: int) -> list[IngestedTable]:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        return self._extract_tables_from_lines(
            lines=lines,
            filename=path.name,
            source_format=path.suffix.lstrip("."),
            page=1,
            sheet="TEXT",
            path_str=str(path),
            start_index=start_index,
        )

    def _parse_pdf(self, path: Path, start_index: int) -> list[IngestedTable]:
        reader = PdfReader(str(path))
        tables: list[IngestedTable] = []
        for page_idx, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            lines = text.splitlines()
            page_tables = self._extract_tables_from_lines(
                lines=lines,
                filename=path.name,
                source_format="pdf",
                page=page_idx,
                sheet=f"Page-{page_idx}",
                path_str=str(path),
                start_index=start_index + len(tables),
            )
            tables.extend(page_tables)
        return tables

    def _extract_tables_from_lines(
        self,
        *,
        lines: list[str],
        filename: str,
        source_format: str,
        page: int,
        sheet: str,
        path_str: str,
        start_index: int,
    ) -> list[IngestedTable]:
        # 1. Try pipe-delimited Markdown/ASCII tables
        pipe_lines = [(idx, ln) for idx, ln in enumerate(lines, start=1) if "|" in ln]
        if len(pipe_lines) >= 2:
            headers: list[str] = []
            header_line_no = pipe_lines[0][0]
            rows: list[list[str]] = []
            row_numbers: list[int] = []
            for idx, ln in pipe_lines:
                parts = [p.strip() for p in ln.strip().strip("|").split("|")]
                if all(re.match(r"^:?-{2,}:?$", p) for p in parts if p):
                    continue
                if not headers:
                    headers = parts
                    header_line_no = idx
                else:
                    if len(parts) < len(headers):
                        parts.extend([""] * (len(headers) - len(parts)))
                    rows.append(parts[: len(headers)])
                    row_numbers.append(idx)
            if headers and rows:
                return [
                    IngestedTable(
                        doc_id=f"DOC-{start_index:03d}",
                        doc_type=infer_document_type(filename, headers),
                        filename=filename,
                        source_format=source_format,
                        page=page,
                        sheet=sheet,
                        headers=headers,
                        rows=rows,
                        row_numbers=row_numbers,
                        header_row_number=header_line_no,
                        metadata={"path": path_str},
                    )
                ]

        # 2. Try key: value blocks separated by blank lines
        blocks: list[dict[str, str]] = []
        current: dict[str, str] = {}
        block_lines: list[int] = []
        first_line = 1
        for idx, ln in enumerate(lines, start=1):
            stripped = ln.strip()
            if not stripped:
                if current:
                    blocks.append(current)
                    block_lines.append(first_line)
                    current = {}
                continue
            if ":" in stripped:
                k, v = stripped.split(":", 1)
                if not current:
                    first_line = idx
                current[k.strip()] = v.strip()
        if current:
            blocks.append(current)
            block_lines.append(first_line)

        if blocks:
            headers = []
            for blk in blocks:
                for k in blk:
                    if k not in headers:
                        headers.append(k)
            rows = [[blk.get(h, "") for h in headers] for blk in blocks]
            return [
                IngestedTable(
                    doc_id=f"DOC-{start_index:03d}",
                    doc_type=infer_document_type(filename, headers),
                    filename=filename,
                    source_format=source_format,
                    page=page,
                    sheet=sheet,
                    headers=headers,
                    rows=rows,
                    row_numbers=block_lines,
                    header_row_number=1,
                    metadata={"path": path_str},
                )
            ]
        return []

    def _normalize_table(
        self, table: IngestedTable, start_index: int
    ) -> list[NormalizedRecord]:
        col_field_map: dict[int, str] = {}
        for col_idx, header in enumerate(table.headers, start=1):
            mapped = map_header_to_field(header)
            if mapped and mapped not in col_field_map.values():
                col_field_map[col_idx] = mapped

        records: list[NormalizedRecord] = []
        for idx, (row_vals, row_no) in enumerate(zip(table.rows, table.row_numbers)):
            rec_id = f"REC-{start_index + idx:04d}"
            pointers: dict[str, EvidencePointer] = {}
            raw_fields: dict[str, str] = {}

            for col_idx, field_name in col_field_map.items():
                val = row_vals[col_idx - 1] if col_idx - 1 < len(row_vals) else ""
                raw_fields[field_name] = val
                pointers[field_name] = EvidencePointer(
                    doc_id=table.doc_id,
                    doc_type=table.doc_type,
                    filename=table.filename,
                    page=table.page,
                    sheet=table.sheet,
                    row=row_no,
                    col=col_idx,
                    column_name=table.headers[col_idx - 1],
                    cell_ref=make_cell_ref(row_no, col_idx),
                    raw_value=val,
                )

            # Always record a row anchor pointer at col 1 for fallback referencing
            if "_row_anchor" not in pointers and table.headers:
                pointers["_row_anchor"] = EvidencePointer(
                    doc_id=table.doc_id,
                    doc_type=table.doc_type,
                    filename=table.filename,
                    page=table.page,
                    sheet=table.sheet,
                    row=row_no,
                    col=1,
                    column_name=table.headers[0],
                    cell_ref=make_cell_ref(row_no, 1),
                    raw_value=row_vals[0] if row_vals else "",
                )

            vendor_raw = raw_fields.get("vendor_name") or None
            date_raw = raw_fields.get("doc_date") or None
            due_raw = raw_fields.get("due_date") or None
            currency_raw = (raw_fields.get("currency") or "").strip().upper() or None

            records.append(
                NormalizedRecord(
                    record_id=rec_id,
                    doc_id=table.doc_id,
                    doc_type=table.doc_type,
                    filename=table.filename,
                    page=table.page,
                    sheet=table.sheet,
                    row_number=row_no,
                    po_number=normalize_id_token(raw_fields.get("po_number")),
                    invoice_number=normalize_id_token(raw_fields.get("invoice_number")),
                    payment_id=normalize_id_token(raw_fields.get("payment_id")),
                    vendor_name=vendor_raw,
                    vendor_canonical=canonicalize_vendor(vendor_raw),
                    vendor_tax_id=normalize_id_token(raw_fields.get("vendor_tax_id")),
                    item_sku=normalize_id_token(raw_fields.get("item_sku")),
                    item_description=raw_fields.get("item_description") or None,
                    quantity=parse_number(raw_fields.get("quantity", "")),
                    unit_price=parse_number(raw_fields.get("unit_price", "")),
                    subtotal=parse_number(raw_fields.get("subtotal", "")),
                    tax_amount=parse_number(raw_fields.get("tax_amount", "")),
                    total_amount=parse_number(raw_fields.get("total_amount", "")),
                    currency=currency_raw,
                    doc_date=parse_date(date_raw) if date_raw else None,
                    due_date=parse_date(due_raw) if due_raw else None,
                    raw_date_str=date_raw,
                    raw_due_date_str=due_raw,
                    payment_status=raw_fields.get("payment_status") or None,
                    cell_pointers=pointers,
                )
            )
        return records
