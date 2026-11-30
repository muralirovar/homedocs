"""Cleaning and validation of form values (used by the forms and the Excel import)."""
from __future__ import annotations

import re
from datetime import date, datetime

SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
LONG_DIGITS_RE = re.compile(r"(?:\d[ -]?){13,19}")
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%Y", "%b %d, %Y")


def parse_date(value):
    """Return a date or None. Accepts date/datetime/Timestamp and common strings."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if hasattr(value, "to_pydatetime"):  # pandas Timestamp
        return value.to_pydatetime().date()
    text = str(value).strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{text}' is not a date (use YYYY-MM-DD)")


def fmt_number(value) -> str:
    if value is None or value == "":
        return ""
    try:
        return ("%f" % float(value)).rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(value)


def _blank(raw) -> bool:
    if raw is None:
        return True
    if isinstance(raw, float) and raw != raw:  # NaN
        return True
    return isinstance(raw, str) and not raw.strip()


def clean_value(field: dict, raw):
    """Return (clean_value, error_or_None)."""
    if _blank(raw):
        return None, None
    t = field["type"]
    try:
        if t == "date":
            return parse_date(raw).isoformat(), None
        if t == "number":
            if isinstance(raw, bool):
                raise ValueError("not a number")
            text = str(raw).strip().replace(",", "").replace("$", "").replace("%", "")
            return float(text), None
        if t == "select":
            if raw is True:
                raw = "Yes"
            elif raw is False:
                raw = "No"
            text = str(raw).strip()
            for opt in field["options"]:
                if opt.lower() == text.lower():
                    return opt, None
            return None, f"'{text}' is not one of: {', '.join(field['options'])}"
        # text-like values
        if isinstance(raw, float) and raw.is_integer():
            raw = int(raw)  # Excel stores 1234 as 1234.0
        text = str(raw).strip()
        if t == "last4":
            if len(text) > 4:
                return None, "enter the last 4 characters only (do not store full account numbers)"
            return text, None
        if t in ("text", "longtext"):
            if SSN_RE.search(text) or LONG_DIGITS_RE.search(text):
                return None, "looks like a full SSN or card number; store only the last 4 digits"
        return text, None
    except ValueError as exc:
        return None, str(exc)


def validate_record(module: dict, raw: dict, apply_defaults: bool = False):
    """Return (clean_dict, errors). Missing keys are treated as blank."""
    clean, errors = {}, []
    for f in module["fields"]:
        value, err = clean_value(f, raw.get(f["key"]))
        if err:
            errors.append(f"{f['label']}: {err}")
        if value is None and apply_defaults and f.get("default") is not None:
            value, _ = clean_value(f, f["default"])
        if value is None and f["required"] and not err:
            errors.append(f"{f['label']}: required")
        clean[f["key"]] = value
    return clean, errors
