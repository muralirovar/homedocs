"""Checks document links (NAS paths or URLs) and builds shareable links."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote


def link_info(value, nas_root: str | None, share_base: str | None = None) -> dict:
    """Return {kind, status, url}.

    kind:   'none' | 'url' | 'path'
    status: ''  (nothing to check) | 'ok' | 'missing' | 'unchecked'
    url:    something clickable, or ''
    Only paths inside nas_root are ever probed.
    """
    text = (str(value).strip() if value else "")
    if not text:
        return {"kind": "none", "status": "", "url": ""}
    if text.lower().startswith(("http://", "https://")):
        return {"kind": "url", "status": "", "url": text}

    root = Path(nas_root).resolve() if nas_root and Path(nas_root).is_dir() else None
    if root is None:
        return {"kind": "path", "status": "unchecked", "url": ""}

    candidate = Path(text)
    candidate = (candidate if candidate.is_absolute() else root / candidate).resolve()
    try:
        rel = candidate.relative_to(root)
    except ValueError:
        return {"kind": "path", "status": "unchecked", "url": ""}  # outside the NAS mount: never probe

    share_url = ""
    if share_base:
        share_url = share_base.rstrip("/") + "/" + quote(str(rel).replace("\\", "/"))
    return {"kind": "path", "status": "ok" if candidate.exists() else "missing", "url": share_url}
