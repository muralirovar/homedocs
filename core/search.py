"""One search over every record (all fields) and every uploaded document (name, folder, caption, text inside PDFs)."""
from __future__ import annotations

import re


def tokens(query: str) -> list[str]:
    return [t for t in re.split(r"\s+", (query or "").lower().strip()) if t]


def _snippet(text: str, toks: list[str], width: int = 70) -> str:
    low = text.lower()
    pos = min((low.find(t) for t in toks if t in low), default=-1)
    if pos < 0:
        return text[: width * 2]
    start = max(0, pos - width // 2)
    piece = re.sub(r"\s+", " ", text[start: start + width * 2]).strip()
    return ("…" if start else "") + piece + ("…" if start + width * 2 < len(text) else "")


def search(store, schema: dict, query: str, section: str | None = None, limit: int = 150) -> dict:
    toks = tokens(query)
    out = {"records": [], "files": []}
    if not toks:
        return out
    titles: dict[tuple[str, int], str] = {}
    for key, mod in schema["modules"].items():
        if section and mod["group"] != section:
            continue
        for rec in store.list(key):
            title = str(rec.get(mod["title_field"]) or "(untitled)")
            titles[(key, rec["id"])] = title
            parts = [(f["label"], str(rec.get(f["key"]))) for f in mod["fields"]
                     if rec.get(f["key"]) not in (None, "")]
            hay = " ".join(v for _, v in parts).lower() + " " + mod["label"].lower() + " " + mod["group"].lower()
            if not all(t in hay for t in toks):
                continue
            score = sum(3 for t in toks if t in title.lower()) + len(toks)
            title_label = mod["field_map"][mod["title_field"]]["label"]
            cands = [(sum(t in val.lower() for t in toks), lab, val) for lab, val in parts if lab != title_label]
            cands = [c for c in cands if c[0]]
            cands.sort(key=lambda c: -c[0])
            snippet = "  ·  ".join(f"{lab}: {_snippet(val, toks)}" for _, lab, val in cands[:2])
            out["records"].append({"module": key, "label": mod["label"], "group": mod["group"], "id": rec["id"],
                                   "title": title, "status": rec.get("status") or "", "score": score,
                                   "snippet": snippet})
    for att in store.attachments():
        mod = schema["modules"].get(att["module"])
        if not mod or (section and mod["group"] != section):
            continue
        title = titles.get((att["module"], att["record_id"])) or str((store.get(att["module"], att["record_id"]) or {}).get(mod["title_field"]) or "")
        content = att.get("content") or ""
        hay = " ".join([att["filename"], att["stored"], att.get("caption") or "", title, mod["label"], content]).lower()
        if not all(t in hay for t in toks):
            continue
        in_text = [t for t in toks if t in content.lower()]
        score = sum(2 for t in toks if t in (att["stored"] + " " + (att.get("caption") or "")).lower()) + len(toks)
        out["files"].append({"id": att["id"], "module": att["module"], "label": mod["label"], "record_id": att["record_id"],
                             "record_title": title, "path": att["stored"], "caption": att.get("caption") or "",
                             "snippet": _snippet(content, toks) if in_text and len(in_text) == len(toks) else "",
                             "score": score, "pdf": att["stored"].endswith(".pdf")})
    out["records"].sort(key=lambda r: (-r["score"], r["title"].lower()))
    out["files"].sort(key=lambda r: (-r["score"], r["path"].lower()))
    out["records"], out["files"] = out["records"][:limit], out["files"][:limit]
    return out
