"""Editable-grid support: turn records into a table, and turn an edited table back into changes.

The Streamlit side (st.data_editor) only shows the table; everything that decides what is saved,
validated or deleted lives here so it can be tested without a browser.
"""
from __future__ import annotations

import pandas as pd

from .validate import validate_record


def py(value):
    """Convert pandas/numpy cell values to plain Python (None for blanks)."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime().date()
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        return value.item()
    return value


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def to_frame(module: dict, records: list[dict], extras: dict[str, list] | None = None) -> pd.DataFrame:
    """ID column first, then one column per field (typed so the grid shows dates, numbers, dropdowns)."""
    data = {"ID": pd.array([r["id"] for r in records], dtype="Int64")}
    for f in module["fields"]:
        values = [r.get(f["key"]) for r in records]
        if f["type"] == "number":
            data[f["label"]] = pd.Series(values, dtype="float64")
        elif f["type"] == "date":
            data[f["label"]] = pd.to_datetime(pd.Series(values, dtype="object"), errors="coerce")
        else:
            data[f["label"]] = pd.Series(values, dtype="object")
    for name, values in (extras or {}).items():
        data[name] = pd.Series(values, dtype="object")
    return pd.DataFrame(data)


def diff(module: dict, records: list[dict], edited: pd.DataFrame) -> dict:
    """Compare the edited grid with the stored records.

    Returns {"adds": [clean,...], "updates": [(id, clean),...], "deletes": [id,...],
             "errors": [str,...], "unchanged": int}.
    `records` must be exactly the rows that were shown (so a filtered grid never deletes hidden rows).
    """
    by_id = {r["id"]: r for r in records}
    keys = [(f["label"], f["key"]) for f in module["fields"]]
    adds, updates, errors, seen = [], [], [], set()
    unchanged = new_rows = 0

    for _, row in edited.iterrows():
        rid = py(row.get("ID"))
        rid = int(rid) if rid is not None else None
        raw = {key: py(row.get(label)) for label, key in keys}
        title = raw.get(module["title_field"])

        if rid is None:
            if all(_blank(v) for v in raw.values()):
                continue  # an empty row the user added and never filled in
            new_rows += 1
            clean, errs = validate_record(module, raw, apply_defaults=True)
            who = f"New row {new_rows} · {title or '(no name)'}"
            if errs:
                errors.extend(f"{who}: {e}" for e in errs)
            else:
                adds.append(clean)
            continue

        if rid not in by_id:
            errors.append(f"#{rid}: this record no longer exists; reload the page.")
            continue
        seen.add(rid)
        clean, errs = validate_record(module, raw)
        if errs:
            errors.extend(f"#{rid} · {title or '(no name)'}: {e}" for e in errs)
            continue
        original = by_id[rid]
        if any(clean[k] != original.get(k) for k in clean):
            updates.append((rid, clean))
        else:
            unchanged += 1

    deletes = [rid for rid in by_id if rid not in seen]
    return {"adds": adds, "updates": updates, "deletes": deletes, "errors": errors, "unchanged": unchanged}


def apply(store, module_key: str, changes: dict) -> dict:
    """Write the changes. Call only when changes['errors'] is empty."""
    for clean in changes["adds"]:
        store.save(module_key, clean)
    for rid, clean in changes["updates"]:
        store.save(module_key, clean, rid)
    for rid in changes["deletes"]:
        store.delete(module_key, rid)
    return {"added": len(changes["adds"]), "updated": len(changes["updates"]), "deleted": len(changes["deletes"])}
