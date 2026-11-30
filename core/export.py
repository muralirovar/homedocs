"""Excel export / import. One sheet per form; the first column (ID) links rows to database records."""
from __future__ import annotations

import re
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .reminders import renewal_items
from .validate import parse_date, validate_record

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
MAX_ROWS = 2000  # rows covered by dropdowns in the template


def sheet_names(schema: dict) -> dict[str, str]:
    """module key -> Excel sheet name (<=31 chars, unique, no forbidden characters)."""
    names, used = {}, {"readme", "renewals"}
    for key, mod in schema["modules"].items():
        base = re.sub(r"[\[\]:*?/\\]", "-", mod["label"]).strip()[:31] or key
        name, n = base, 2
        while name.lower() in used:
            suffix = f" {n}"
            name = base[: 31 - len(suffix)] + suffix
            n += 1
        used.add(name.lower())
        names[key] = name
    return names


def _put(ws, row: int, col: int, value):
    cell = ws.cell(row=row, column=col)
    cell.value = value
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        cell.data_type = "s"  # never let user text turn into an Excel formula
    return cell


def build_workbook(store, schema: dict, template: bool = False) -> bytes:
    wb = Workbook()
    readme = wb.active
    readme.title = "README"
    lines = [
        "Home Records workbook",
        "",
        "One sheet per form. Column A (ID) ties a row to its record in the app.",
        "To import: edit rows (keep ID), add new rows with a blank ID, then use Export / Import in the app.",
        "Dates: YYYY-MM-DD. Dropdown columns accept only the listed values.",
        "Store only the LAST 4 digits of account, policy and card numbers. Never store passwords or SSNs.",
        "",
        "Sheets:",
    ]
    names = sheet_names(schema)
    for key, mod in schema["modules"].items():
        lines.append(f"  {names[key]}  -  {mod['group']}")
    for i, text in enumerate(lines, start=1):
        _put(readme, i, 1, text)
    readme["A1"].font = Font(bold=True, size=14)
    readme.column_dimensions["A"].width = 100

    if not template:
        ws = wb.create_sheet("Renewals")
        headers = ["Due", "Days left", "Form", "Record", "What", "Alert"]
        _write_header(ws, headers)
        for r, it in enumerate(renewal_items(store, schema), start=2):
            _put(ws, r, 1, it["due"]).number_format = "yyyy-mm-dd"
            _put(ws, r, 2, it["days_left"])
            _put(ws, r, 3, it["form"])
            _put(ws, r, 4, it["record"])
            _put(ws, r, 5, it["what"])
            _put(ws, r, 6, "YES" if it["alert"] else "")
        _finish_sheet(ws, headers)

    for key, mod in schema["modules"].items():
        ws = wb.create_sheet(names[key])
        headers = ["ID"] + [f["label"] for f in mod["fields"]]
        _write_header(ws, headers)
        if not template:
            for r, rec in enumerate(store.list(key), start=2):
                _put(ws, r, 1, rec["id"])
                for c, f in enumerate(mod["fields"], start=2):
                    _put(ws, r, c, _cell_value(f, rec.get(f["key"])))
        for c, f in enumerate(mod["fields"], start=2):
            letter = get_column_letter(c)
            if f["type"] == "date":
                ws.column_dimensions[letter].number_format = "yyyy-mm-dd"  # also covers new rows
            if f["type"] == "select":
                formula = '"' + ",".join(f["options"]) + '"'
                if len(formula) <= 255:
                    dv = DataValidation(type="list", formula1=formula, allow_blank=True)
                    dv.add(f"{letter}2:{letter}{MAX_ROWS + 1}")
                    ws.add_data_validation(dv)
        _finish_sheet(ws, headers)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cell_value(field: dict, value):
    if value is None:
        return None
    if field["type"] == "date":
        try:
            return parse_date(value)
        except ValueError:
            return str(value)
    if field["type"] == "number":
        return float(value)
    return value


def _write_header(ws, headers):
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")


def _finish_sheet(ws, headers):
    for c, h in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(c)].width = min(max(len(h) + 4, 14), 40)
    ws.freeze_panes = "B2" if headers and headers[0] == "ID" else "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"


def import_workbook(store, schema: dict, data: bytes, dry_run: bool = True) -> dict:
    """Read an exported (and edited) workbook. Rows with a known ID update that record;
    everything else is inserted. Invalid rows are skipped and reported."""
    wb = load_workbook(BytesIO(data), data_only=True, read_only=True)
    names = sheet_names(schema)
    report = {"inserted": 0, "updated": 0, "skipped": 0, "errors": [], "sheets": [], "ignored_sheets": []}
    known = {n.lower(): k for k, n in names.items()}
    for sheet in wb.sheetnames:
        if sheet.lower() not in known:
            if sheet.lower() not in ("readme", "renewals"):
                report["ignored_sheets"].append(sheet)
            continue
        key = known[sheet.lower()]
        mod = schema["modules"][key]
        rows = wb[sheet].iter_rows(values_only=True)
        header = next(rows, None)
        if not header or str(header[0]).strip().lower() != "id":
            report["errors"].append(f"{sheet}: first column must be 'ID'; sheet skipped")
            continue
        by_label = {f["label"].lower(): f["key"] for f in mod["fields"]}
        col_to_key = {i: by_label.get(str(h).strip().lower()) for i, h in enumerate(header) if i > 0 and h}
        report["sheets"].append(sheet)
        for line, row in enumerate(rows, start=2):
            if all(v is None or (isinstance(v, str) and not v.strip()) for v in row):
                continue
            raw = {k: row[i] for i, k in col_to_key.items() if k and i < len(row)}
            rid = _as_id(row[0])
            existing = store.get(key, rid) if rid else None
            clean, errors = validate_record(mod, raw, apply_defaults=existing is None)
            if errors:
                report["skipped"] += 1
                report["errors"].extend(f"{sheet} row {line}: {e}" for e in errors)
                continue
            if existing:
                report["updated"] += 1
                if not dry_run:
                    store.save(key, clean, rid)
            else:
                report["inserted"] += 1
                if not dry_run:
                    store.save(key, clean)
    wb.close()
    return report


def _as_id(value):
    try:
        n = int(float(value))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None
