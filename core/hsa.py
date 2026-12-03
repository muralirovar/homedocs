"""Totals for the HSA / FSA register."""
from __future__ import annotations


def _amt(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def summarize(receipts: list[dict], attached_ids: set[int], year: str | None = None) -> dict:
    """receipts = rows of health_receipts; attached_ids = record ids that have a scan/receipt attached."""
    rows = [r for r in receipts if not year or str(r.get("tax_year") or "") == year]
    reimbursed = sum(_amt(r.get("amount")) for r in rows if r.get("reimbursed") == "Yes")
    total = sum(_amt(r.get("amount")) for r in rows)
    by_key: dict[tuple[str, str], dict] = {}
    for r in rows:
        k = (r.get("account") or "(no account)", str(r.get("tax_year") or "(no year)"))
        d = by_key.setdefault(k, {"Account": k[0], "Tax year": k[1], "Expenses": 0.0, "Reimbursed": 0.0, "Not yet reimbursed": 0.0, "Items": 0})
        a = _amt(r.get("amount"))
        d["Expenses"] += a
        d["Items"] += 1
        if r.get("reimbursed") == "Yes":
            d["Reimbursed"] += a
        else:
            d["Not yet reimbursed"] += a
    return {
        "count": len(rows),
        "total": total,
        "reimbursed": reimbursed,
        "unreimbursed": total - reimbursed,
        "needs_details": [r["id"] for r in rows if not r.get("amount") or not r.get("service_date")],
        "no_receipt": [r["id"] for r in rows if r["id"] not in attached_ids and not r.get("doc_link")],
        "table": sorted(by_key.values(), key=lambda d: (d["Tax year"], d["Account"])),
    }
