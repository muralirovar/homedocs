"""Read text-based PDFs (statements, declarations, bills) and suggest values for a form.

Everything runs locally with simple rules - nothing is sent anywhere. The result is only a *suggestion*:
the app shows it in an editable grid and nothing is saved until the user presses Save.
Scanned (image-only) PDFs have no text to read and are reported as such.
"""
from __future__ import annotations

import io
import re
from datetime import date

from .validate import parse_date

MAX_PDF_BYTES = 40 * 1024 * 1024
MAX_PAGES = 60

# --------------------------------------------------------------------------- reading
def extract_text(data: bytes) -> str:
    if not data.lstrip()[:5] == b"%PDF-":
        raise ValueError("This file is not a PDF.")
    if len(data) > MAX_PDF_BYTES:
        raise ValueError(f"PDF is larger than {MAX_PDF_BYTES // (1024 * 1024)} MB.")
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("This PDF is password protected. Remove the password and try again.")
        parts = []
        for page in reader.pages[:MAX_PAGES]:
            parts.append(page.extract_text() or "")
    except ValueError:
        raise
    except Exception:
        raise ValueError("I could not read this PDF (it may be damaged).") from None
    text = "\n".join(parts).replace("\r", "\n").replace("\xa0", " ")
    if len(text.strip()) < 20:
        raise ValueError("This PDF has no readable text (it looks like a scan). Attach it to a record instead, "
                         "or run it through OCR first.")
    return text


# --------------------------------------------------------------------------- detection
KEYWORDS = {
    "insurance_policies": ["policy number", "policy no", "declarations", "premium", "insured", "coverage", "deductible", "policy period", "naic", "id card", "proof of insurance", "effective date", "expiration date"],
    "mortgages": ["mortgage", "escrow", "principal", "loan number", "interest rate", "servicer", "note rate"],
    "bank_accounts": ["statement period", "beginning balance", "ending balance", "checking", "savings", "deposits", "withdrawals"],
    "credit_cards": ["credit card", "minimum payment", "payment due date", "credit limit", "new balance", "previous balance"],
    "utilities": ["kwh", "therms", "gallons", "service address", "amount due", "usage", "electric", "meter"],
    "tax_documents": ["w-2", "1099", "form 1098", "tax year", "internal revenue", "wages, tips", "employer identification"],
    "property_tax_hoa": ["property tax", "assessment", "homeowners association", "hoa", "tax bill", "parcel", "assessed value"],
    "vehicles": ["vin", "vehicle identification", "registration", "license plate", "odometer", "title"],
    "other_debts": ["loan statement", "auto loan", "student loan", "payoff", "loan balance"],
    "investment_accounts": ["brokerage", "portfolio", "401(k)", "ira", "account value", "holdings", "securities"],
    "telecom_security": ["wireless", "internet", "mobile", "data plan", "broadband", "monitoring"],
}
NOUN = {"insurance_policies": "policy", "mortgages": "mortgage", "bank_accounts": "account",
        "credit_cards": "card", "utilities": "bill", "tax_documents": "tax form", "property_tax_hoa": "bill",
        "vehicles": "", "other_debts": "loan", "investment_accounts": "account", "telecom_security": "service"}


def detect_form(text: str) -> tuple[str | None, int]:
    low = text.lower()
    scores = {k: sum(1 for w in words if w in low) for k, words in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return (best, scores[best]) if scores[best] >= 2 else (None, scores[best])


# --------------------------------------------------------------------------- value parsing
MONEY = r"\$?\s*(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+(?:\.\d{2})?)"
DATE_PATS = [
    r"\b(\d{4}-\d{2}-\d{2})\b",
    r"\b(\d{1,2}/\d{1,2}/\d{2,4})\b",
    r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? \d{4})\b",
]
PHONE = r"(\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4})"
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _to_iso(raw: str) -> str | None:
    raw = raw.strip().rstrip(",")
    m = re.match(r"([A-Za-z]+)\.? (\d{1,2}),? (\d{4})", raw)
    if m and m.group(1)[:3].lower() in MONTHS:
        try:
            return date(int(m.group(3)), MONTHS[m.group(1)[:3].lower()], int(m.group(2))).isoformat()
        except ValueError:
            return None
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2})$", raw)
    if m:  # two-digit year
        raw = f"{m.group(1)}/{m.group(2)}/20{m.group(3)}"
    try:
        return parse_date(raw)
    except Exception:
        return None


def _after(text: str, labels: list[str], span: int = 90) -> str | None:
    """Text following the first matching label (same line, then the next line)."""
    for label in labels:
        m = re.search(r"\b" + re.escape(label) + r"\b\.?\s*[:#\-]?[ \t]*", text, re.I)
        if m:
            tail = text[m.end(): m.end() + span]
            first = tail.split("\n")[0].strip()
            if first:
                return first
            nxt = text[m.end():].lstrip().split("\n")[0].strip()
            if nxt:
                return nxt[:span]
    return None


def _money(frag):
    if not frag:
        return None
    m = re.search(MONEY, frag)
    return float(m.group(1).replace(",", "")) if m else None


def _date(frag):
    if not frag:
        return None
    for pat in DATE_PATS:
        m = re.search(pat, frag)
        if m:
            found = _to_iso(m.group(1))
            return found.isoformat() if hasattr(found, "isoformat") else found
    return None


def _last4(frag):
    if not frag:
        return None
    m = re.search(r"([0-9Xx*#\-]{4,24})", frag)
    if not m:
        return None
    digits = re.sub(r"[^0-9A-Za-z]", "", m.group(1))
    return digits[-4:] if len(digits) >= 4 and re.search(r"\d", digits[-4:]) else None


def _phone(frag):
    if not frag:
        return None
    m = re.search(PHONE, frag)
    return m.group(1) if m else None


def _text(frag):
    if not frag:
        return None
    frag = re.split(r"\s{3,}|\t", frag.strip())[0].strip(" :-")
    frag = re.sub(r"\b\d{9,}\b", lambda m: "…" + m.group(0)[-4:], frag)  # never keep long numbers
    return frag[:80] or None


def _percent(frag):
    if not frag:
        return None
    m = re.search(r"(\d{1,2}(?:\.\d{1,4})?)\s*%", frag) or re.search(r"(\d{1,2}\.\d{1,4})\b", frag)
    return float(m.group(1)) if m else None


def _number(frag):
    if not frag:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", frag)
    return float(m.group(1)) if m else None


# --------------------------------------------------------------------------- field hints
H = {  # form -> field -> labels to look for (first match wins)
    "insurance_policies": {
        "carrier": ["insurance company", "insurer", "underwritten by", "carrier", "company"],
        "policy_no": ["policy number", "policy no", "policy #"],
        "coverage_amount": ["dwelling coverage", "coverage a", "liability limit", "bodily injury", "total coverage", "coverage amount", "limit of liability"],
        "deductible": ["deductible", "all other perils deductible"],
        "premium": ["total premium", "annual premium", "premium amount", "policy premium", "premium", "total due"],
        "renewal_date": ["renewal date", "renews on", "expiration date", "expiration", "expires", "exp date", "exp", "policy expires", "policy period to", "effective through"],
        "agent": ["your agent", "agent name", "agent", "producer"],
        "agent_phone": ["agent phone", "agent telephone", "agent"],
        "claims_phone": ["claims phone", "report a claim", "claims"],
    },
    "mortgages": {
        "lender": ["lender", "originating lender"],
        "servicer": ["servicer", "mortgage servicer", "loan servicer", "company"],
        "servicer_phone": ["customer service", "servicer phone", "phone"],
        "loan_no": ["loan number", "loan no", "account number", "loan #"],
        "original_amount": ["original loan amount", "original principal", "original amount", "loan amount"],
        "interest_rate": ["interest rate", "note rate", "rate"],
        "payment_amount": ["total payment", "monthly payment", "regular monthly payment", "amount due", "payment amount"],
        "start_date": ["origination date", "loan date", "note date", "first payment date"],
        "rate_reset_date": ["maturity date", "rate change date", "next rate adjustment"],
    },
    "bank_accounts": {
        "institution": ["bank name", "financial institution"],
        "last4": ["account number", "account no", "account #", "acct"],
        "support_phone": ["customer service", "call us", "phone"],
    },
    "credit_cards": {
        "issuer": ["issuer", "card issuer"],
        "last4": ["account number", "card number", "account ending", "ending in", "acct"],
        "annual_fee_date": ["annual fee"],
        "lost_card_phone": ["lost or stolen", "customer service", "phone"],
    },
    "utilities": {
        "provider": ["utility", "company", "provider"],
        "account_no": ["account number", "account no", "account #", "customer number"],
        "monthly_cost": ["total amount due", "amount due", "total due", "current charges", "new charges", "balance due"],
        "support_phone": ["customer service", "call us", "phone"],
    },
    "other_debts": {
        "lender": ["lender", "servicer", "company"],
        "interest_rate": ["interest rate", "rate"],
        "balance_approx": ["principal balance", "current balance", "loan balance", "unpaid balance", "payoff amount", "remaining balance"],
        "payment_amount": ["monthly payment", "regular payment", "amount due", "payment amount"],
        "pay_from_account": ["account number", "loan number", "loan no"],
        "payoff_date": ["maturity date", "final payment date", "payoff date"],
    },
    "tax_documents": {
        "tax_year": ["tax year", "for calendar year", "form year"],
        "source": ["employer's name", "employer name", "payer's name", "payer", "lender", "from"],
    },
    "property_tax_hoa": {
        "authority": ["taxing authority", "county", "association", "tax collector", "payable to", "pay to"],
        "amount": ["total amount due", "total tax", "amount due", "total due", "annual assessment", "net tax", "assessment"],
        "due_date": ["due date", "due on", "pay by", "payment due"],
        "contact": ["phone", "contact"],
    },
    "vehicles": {
        "vin": ["vin", "vehicle identification number"],
        "plate": ["plate number", "license plate", "plate"],
        "registration_due": ["expiration date", "expires", "registration expires", "valid through"],
        "insurance_policy": ["policy number"],
    },
    "investment_accounts": {
        "institution": ["custodian", "firm", "company"],
        "last4": ["account number", "account no", "acct"],
        "advisor": ["financial advisor", "advisor", "representative"],
        "advisor_phone": ["advisor phone", "phone"],
    },
    "telecom_security": {
        "provider": ["company", "provider"],
        "plan": ["plan", "your plan", "service plan"],
        "monthly_cost": ["total amount due", "amount due", "monthly charge", "total due", "monthly total"],
        "contract_end": ["contract end", "agreement ends", "promotion ends"],
        "support_phone": ["customer service", "call us", "phone"],
    },
}
GENERIC_TITLES = {"statement", "page", "account", "summary", "customer", "billing"}

SELECT_KEYWORDS = {  # form -> field -> option -> words that suggest it
    "insurance_policies": {"type": {"Auto": ["auto policy", "automobile", "vehicle", "personal auto", "id card", "naic", "vin"],
                                    "Home": ["homeowner", "dwelling", "ho-3", "home policy"],
                                    "Umbrella": ["umbrella"], "Renters": ["renters", "renter's"],
                                    "Life": ["life insurance", "term life", "death benefit"],
                                    "Flood": ["flood"], "Health": ["health plan", "medical plan"]}},
    "bank_accounts": {"account_type": {"Checking": ["checking"], "Savings": ["savings"], "Money market": ["money market"],
                                       "Certificate of deposit": ["certificate of deposit"]}},
    "utilities": {"service": {"Electric": ["kwh", "electric"], "Gas": ["therms", "natural gas"], "Water": ["water", "gallons"],
                              "Sewer": ["sewer"], "Trash": ["trash", "waste", "refuse"], "Internet": ["internet", "broadband"]}},
    "tax_documents": {"doc_type": {"W-2": ["form w-2", "wage and tax statement"], "1099": ["1099"],
                                   "Mortgage interest": ["form 1098", "mortgage interest statement"],
                                   "Property tax": ["property tax"]}},
    "mortgages": {"loan_type": {"Fixed": ["fixed rate", "fixed-rate", "30 year fixed", "15 year fixed"],
                                "ARM": ["adjustable", "arm "], "FHA": ["fha"], "VA": [" va loan"]}},
}


def _lines(text: str) -> str:
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n") if ln.strip())


def _issuer(text: str) -> str:
    for ln in _lines(text).split("\n")[:12]:
        clean = re.sub(r"[^A-Za-z0-9&.,' \-]", "", ln).strip()
        if 3 <= len(clean) <= 50 and not re.search(r"\d{3,}", clean) and clean.lower().split()[0] not in GENERIC_TITLES \
                and not re.search(r"statement|page \d|www\.|@", clean, re.I):
            return clean
    return ""


def suggest(module: dict, text: str, filename: str = "") -> dict:
    """Return {field_key: value} suggested from the PDF text for this form (only values that were found)."""
    key = module["key"]
    body = _lines(text)
    hints = H.get(key, {})
    out: dict = {}
    for f in module["fields"]:
        fk, ft = f["key"], f["type"]
        labels = hints.get(fk) or [f["label"].lower()]
        frag = _after(body, labels)
        val = None
        if ft == "number":
            val = _percent(frag) if "rate" in fk else _money(frag) if fk not in ("due_day", "term_years", "year") else _number(frag)
        elif ft == "date":
            val = _date(frag)
        elif ft == "last4":
            val = _last4(frag)
        elif ft == "phone":
            val = _phone(frag)
        elif ft in ("text", "url"):
            if fk in hints:
                val = _text(frag)
        if val not in (None, ""):
            out[fk] = val
    for fk, options in SELECT_KEYWORDS.get(key, {}).items():
        field = module["field_map"].get(fk)
        if not field:
            continue
        low = body.lower()
        for option, words in options.items():
            if option in field["options"] and any(w in low for w in words):
                out[fk] = option
                break
    # the company named at the top of the document fills the lender/carrier/institution field if empty
    company = _issuer(text)
    for fk in ("carrier", "institution", "issuer", "lender", "servicer", "provider"):
        if fk in module["field_map"] and not out.get(fk) and company:
            out[fk] = company
            break
    # title: "<issuer> <noun>" unless the form already found something good
    tf = module["title_field"]
    if not out.get(tf):
        issuer = (out.get("carrier") or out.get("institution") or out.get("issuer") or out.get("lender")
                  or out.get("provider") or _issuer(text))
        noun = NOUN.get(key, "")
        title = f"{issuer} {noun}".strip()
        if key == "tax_documents":
            title = f"{out.get('doc_type', 'Tax form')} {out.get('tax_year', '')} {issuer}".strip()
        if title:
            out[tf] = title[:80]
    out.setdefault("notes", f"Imported from {filename or 'PDF'} on {date.today():%Y-%m-%d}. Check every value against the document.")
    # keep only fields that exist in the form
    names = {f["key"] for f in module["fields"]}
    return {k: v for k, v in out.items() if k in names}
