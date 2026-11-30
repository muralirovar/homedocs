"""Renewals, expiries and stale-record detection for the Dashboard."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .validate import parse_date


def renewal_items(store, schema: dict, today: date | None = None, window_days: int | None = None) -> list[dict]:
    """All dated reminders (fields flagged renewal), soonest first.

    Closed records are skipped. With window_days, anything further out is dropped
    (overdue items are always kept).
    """
    today = today or date.today()
    items = []
    for mod in schema["modules"].values():
        if not mod["renewal_fields"]:
            continue
        for rec in store.list(mod["key"]):
            if rec.get("status") == "Closed":
                continue
            for f in mod["renewal_fields"]:
                try:
                    due = parse_date(rec.get(f["key"]))
                except ValueError:
                    due = None
                if due is None:
                    continue
                days_left = (due - today).days
                if window_days is not None and days_left > window_days:
                    continue
                remind = rec.get("reminder_days")
                remind = 30 if remind is None else int(remind)
                items.append({
                    "form": mod["label"],
                    "group": mod["group"],
                    "record": rec.get(mod["title_field"]) or f"#{rec['id']}",
                    "what": f["label"],
                    "due": due,
                    "days_left": days_left,
                    "alert": days_left <= remind,
                    "module_key": mod["key"],
                    "id": rec["id"],
                })
    items.sort(key=lambda i: (i["due"], i["form"]))
    return items


def review_due(store, schema: dict, today: date | None = None, max_age_days: int = 365) -> list[dict]:
    """Records never reviewed, or not reviewed within max_age_days (Closed records skipped)."""
    today = today or date.today()
    cutoff = today - timedelta(days=max_age_days)
    out = []
    for mod in schema["modules"].values():
        for rec in store.list(mod["key"]):
            if rec.get("status") == "Closed":
                continue
            try:
                last = parse_date(rec.get("last_reviewed"))
            except ValueError:
                last = None
            if last is None or last < cutoff:
                out.append({
                    "form": mod["label"],
                    "record": rec.get(mod["title_field"]) or f"#{rec['id']}",
                    "last_reviewed": last,
                    "module_key": mod["key"],
                    "id": rec["id"],
                })
    return out
