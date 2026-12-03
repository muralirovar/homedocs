"""Where uploaded documents live on disk: readable folders, with a year folder for anything yearly.

    Section / Form / Record title / 2026-12-03 file.pdf                (not yearly: IDs, wills, vehicles ...)
    Section / Form / 2026 / 2026-03-02 Record title - file.pdf         (yearly: taxes, HSA, property tax, policies ...)
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

# Forms whose documents belong in a year folder, besides every form in these sections.
YEARLY_SECTIONS = {"Taxes", "Health Savings (HSA / FSA)"}
YEARLY_FORMS = {
    "home_docs_by_year", "property_tax_hoa", "insurance_policies", "insurance_claims", "mortgages", "other_debts",
    "utilities", "telecom_security", "subscriptions", "bank_accounts", "investment_accounts", "credit_cards",
    "business_documents", "business_filings", "business_accounts", "home_improvements", "repair_log",
    "maintenance_schedule", "medical_appointments", "monthly_bills", "education_savings", "charitable_gifts",
    "refunds_claims", "loans_given_taken",
}
YEAR_FIELDS = ["tax_year", "year", "plan_year"]
DATE_FIELDS = ["service_date", "doc_date", "gift_date", "filed_date", "due_date", "renewal_date", "visit_date",
               "date_given", "submitted_on", "start_date"]
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def clean_name(text: str, limit: int = 80) -> str:
    text = _BAD.sub(" ", str(text or "")).replace("..", " ")
    text = re.sub(r"\s+", " ", text).strip(" .")
    return (text[:limit].strip(" .")) or "Untitled"


def is_yearly(module: dict) -> bool:
    return module["group"] in YEARLY_SECTIONS or module["key"] in YEARLY_FORMS


def year_of(module: dict, rec: dict, today: date | None = None) -> str:
    for k in YEAR_FIELDS:
        m = re.search(r"(19|20)\d{2}", str(rec.get(k) or ""))
        if m:
            return m.group(0)
    for k in DATE_FIELDS:
        m = re.match(r"((19|20)\d{2})-\d{2}-\d{2}", str(rec.get(k) or ""))
        if m:
            return m.group(1)
    return str((today or date.today()).year)


def relative_path(module: dict, rec: dict, filename: str, today: date | None = None) -> str:
    """Folder + file name (relative to the documents root) for one attachment."""
    today = today or date.today()
    title = clean_name(rec.get(module["title_field"]) or "Untitled")
    section, form = clean_name(module["group"]), clean_name(module["label"])
    base = clean_name(Path(filename).name, 100)
    stamp = today.isoformat()
    if is_yearly(module):
        return f"{section}/{form}/{year_of(module, rec, today)}/{stamp} {title} - {base}"
    return f"{section}/{form}/{title}/{stamp} {base}"


def unique(root: Path, rel: str, keep: Path | None = None) -> str:
    """Add ' (2)', ' (3)' ... before the extension until the path is free (or is the file itself)."""
    p = Path(rel)
    n, candidate = 1, rel
    while (root / candidate).exists() and (keep is None or (root / candidate).resolve() != keep.resolve()):
        n += 1
        candidate = str(p.with_name(f"{p.stem} ({n}){p.suffix}"))
    return candidate


def inside(root: Path, rel: str) -> Path | None:
    """The absolute path if it stays inside root, else None (blocks ../ tricks)."""
    target = (root / rel).resolve()
    return target if root.resolve() in target.parents else None
