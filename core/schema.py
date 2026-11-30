"""Loads schema.yaml and turns it into plain dictionaries the rest of the app uses."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

TYPES = {"text", "longtext", "date", "number", "select", "path", "url", "phone", "last4"}
RESERVED_KEYS = {"id", "created_at", "updated_at"}
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")

# Added to every form automatically.
COMMON_FIELDS = [
    {"key": "status", "label": "Status", "type": "select",
     "options": ["Active", "Pending", "Expired", "Closed"], "default": "Active"},
    {"key": "owner", "label": "Owner / managed by", "type": "text"},
    {"key": "reminder_days", "label": "Remind me (days before)", "type": "number", "default": 30},
    {"key": "doc_link", "label": "Document link (NAS path or URL)", "type": "path"},
    {"key": "last_reviewed", "label": "Last reviewed", "type": "date"},
    {"key": "notes", "label": "Notes", "type": "longtext"},
]


class SchemaError(ValueError):
    pass


def _option(value) -> str:
    # YAML turns bare Yes/No into booleans; map them back.
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return str(value)


def _field(spec, where: str) -> dict:
    if isinstance(spec, dict):
        f = dict(spec)
    elif isinstance(spec, (list, tuple)) and 3 <= len(spec) <= 5:
        f = {"key": spec[0], "label": spec[1], "type": spec[2]}
        for extra in spec[3:]:
            if isinstance(extra, list):
                f["options"] = extra
            elif isinstance(extra, dict):
                f.update(extra)
            else:
                raise SchemaError(f"{where}: unexpected extra value {extra!r}")
    else:
        raise SchemaError(f"{where}: field must be [key, label, type, ...], got {spec!r}")

    f["key"] = str(f.get("key", ""))
    f["label"] = str(f.get("label", ""))
    f["type"] = str(f.get("type", "text"))
    f.setdefault("required", False)
    f.setdefault("renewal", False)
    f.setdefault("help", "")
    f.setdefault("default", None)

    if not KEY_RE.match(f["key"]):
        raise SchemaError(f"{where}: bad field key {f['key']!r} (use lowercase letters, digits, underscores)")
    if f["key"] in RESERVED_KEYS:
        raise SchemaError(f"{where}: field key {f['key']!r} is reserved")
    if not f["label"]:
        raise SchemaError(f"{where}.{f['key']}: missing label")
    if f["type"] not in TYPES:
        raise SchemaError(f"{where}.{f['key']}: unknown type {f['type']!r}")
    if f["type"] == "select":
        opts = [_option(o) for o in f.get("options", [])]
        if not opts:
            raise SchemaError(f"{where}.{f['key']}: select needs options")
        if any("," in o for o in opts):
            raise SchemaError(f"{where}.{f['key']}: option text must not contain commas")
        f["options"] = opts
    else:
        f["options"] = []
    if f["renewal"] and f["type"] != "date":
        raise SchemaError(f"{where}.{f['key']}: renewal only works on date fields")
    return f


def parse_schema(raw: dict) -> dict:
    if not isinstance(raw, dict) or "groups" not in raw:
        raise SchemaError("schema.yaml needs a top-level 'groups' list")
    modules: dict[str, dict] = {}
    groups = []
    for g in raw["groups"]:
        gname = str(g.get("name", "")).strip() or "Other"
        gmods = []
        for m in g.get("modules", []):
            key = str(m.get("key", ""))
            where = f"module {key or '?'}"
            if not KEY_RE.match(key):
                raise SchemaError(f"{where}: bad module key")
            if key in modules:
                raise SchemaError(f"{where}: duplicate module key")
            fields = [_field(s, where) for s in m.get("fields", [])]
            if not fields:
                raise SchemaError(f"{where}: no fields")
            if m.get("common", True):
                have = {f["key"] for f in fields}
                for cf in COMMON_FIELDS:
                    if cf["key"] in have:
                        raise SchemaError(f"{where}: field key {cf['key']!r} is added automatically; remove it")
                    c = {"required": False, "renewal": False, "help": "", "default": None, **cf}
                    c["options"] = list(c.get("options", []))
                    fields.append(c)
            keys = [f["key"] for f in fields]
            if len(set(keys)) != len(keys):
                raise SchemaError(f"{where}: duplicate field keys")
            labels = [f["label"].lower() for f in fields]
            if len(set(labels)) != len(labels):
                raise SchemaError(f"{where}: duplicate field labels")
            mod = {
                "key": key,
                "label": str(m.get("label", key)),
                "group": gname,
                "title_field": fields[0]["key"],
                "fields": fields,
                "field_map": {f["key"]: f for f in fields},
                "renewal_fields": [f for f in fields if f["renewal"]],
            }
            modules[key] = mod
            gmods.append(mod)
        groups.append({"name": gname, "modules": gmods})
    return {"title": str(raw.get("title", "Home Records")), "groups": groups, "modules": modules}


def load_schema(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return parse_schema(yaml.safe_load(fh))
