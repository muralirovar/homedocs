"""Home Records - a private household records tracker (Streamlit).

Look, feel and navigation follow Ledgerly: navy sidebar with grouped sections, white cards,
eyebrow + title page headers, centered sign-in.
"""
from __future__ import annotations

import base64
import hashlib
import os
from datetime import date
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from core.auth import (auth_disabled, current_user, logout_button, require_login, user_management)
from core import grid
from core.db import Store
from core.export import build_workbook, import_workbook
from core.links import link_info
from core.pdfimport import detect_form, extract_text, suggest
from core.hsa import summarize as hsa_summarize
from core.photos import ACCEPTED_DOCS, process_document
from core.reminders import renewal_items, review_due
from core.schema import load_schema
from core.search import search as search_all
from core.users import UserStore
from core.validate import fmt_number, parse_date, validate_record

BASE = Path(__file__).parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE / "data"))
DOCS_DIR = Path(os.environ.get("DOCS_DIR", DATA_DIR / "documents"))
SCHEMA_PATH = Path(os.environ.get("SCHEMA_PATH", BASE / "schema.yaml"))
ASSETS_DIR = BASE / "assets"
NAS_ROOT = os.environ.get("NAS_ROOT", "/nas")
NAS_SHARE_BASE = os.environ.get("NAS_SHARE_BASE", "")
APP_TITLE = os.environ.get("APP_TITLE", "Home Records")
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _asset_b64(name: str) -> str:
    try:
        return base64.b64encode((ASSETS_DIR / name).read_bytes()).decode()
    except OSError:
        return ""


LOGO_B64 = _asset_b64("logo.png")  # optional: drop assets/logo.png to show your own logo in the sidebar

st.set_page_config(page_title=f"{APP_TITLE} · Household records", page_icon="🏠", layout="wide",
                   initial_sidebar_state="expanded")
st.markdown("""
<style>
  :root {
    --ink: #12141d; --muted: #6a6a6a; --line: #dde4ea; --paper: #ffffff;
    --canvas: #f2f5f6; --teal: #1778ba; --teal-soft: #e6f1f8;
    --gold: #f0b73f; --gold-soft: #fff4d6; --rose: #c05264; --rose-soft: #fdeff1;
  }
  @import url('https://fonts.googleapis.com/css2?family=Barlow:wght@300;400;600;700&family=Barlow+Condensed:wght@600;700&display=swap');
  html, body, [class*="css"] {font-family: Barlow, Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;}
  [data-testid="stAppViewContainer"] {background: var(--canvas); color: var(--ink);}
  header[data-testid="stHeader"] {background:transparent; height:2.2rem;}
  [data-testid="stToolbar"] {visibility:visible;}
  [data-testid="stSidebarCollapseButton"] {
    display:flex !important; visibility:visible !important; opacity:1 !important;
  }
  [data-testid="stExpandSidebarButton"],
  [data-testid="stSidebarCollapsedControl"] {
    display:flex !important; visibility:visible !important; opacity:1 !important;
    position:fixed !important; top:.65rem !important; left:.75rem !important;
    z-index:1000000 !important;
  }
  button[data-testid="stExpandSidebarButton"],
  [data-testid="stSidebarCollapsedControl"] button {
    width:42px !important; height:42px !important; border-radius:11px !important;
    color:#fff !important; background:#0d3a5c !important;
    border:1px solid rgba(255,255,255,.18) !important;
    box-shadow:0 6px 18px rgba(20,42,67,.22) !important;
  }
  button[data-testid="stExpandSidebarButton"] span {color:#fff !important;}
  body:has([data-testid="stSidebarCollapseButton"] button[aria-expanded="true"])
    button[data-testid="stExpandSidebarButton"] {display:none !important;}
  [data-testid="stMainBlockContainer"] {max-width: 2000px; padding: 3rem 2rem 4rem;}
  [data-testid="stSidebar"] {background: linear-gradient(180deg, #0d3a5c 0%, #0b3150 62%, #12141d 100%); border-right: 0;}
  [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap: .72rem;}
  [data-testid="stSidebar"] label, [data-testid="stSidebar"] p, [data-testid="stSidebar"] span {color: #dce7ef;}
  [data-testid="stSidebar"] [role="radiogroup"] {gap: .25rem;}
  [data-testid="stSidebar"] [role="radiogroup"] label {padding: .3rem .7rem; border-radius: 10px; transition: .15s ease;}
  [data-testid="stSidebar"] label[data-testid="stRadioOption"] > div > div:first-child {display:none;}
  [data-testid="stSidebar"] [role="radiogroup"] label:hover {background: rgba(255,255,255,.08);}
  [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {background: rgba(255,255,255,.14); box-shadow: inset 3px 0 0 #f0b73f;}
  [data-testid="stSidebar"] [data-baseweb="select"] > div {background: rgba(255,255,255,.1); border-color: rgba(255,255,255,.15);}
  [data-testid="stSidebar"] [data-testid="stExpander"] {border:0; background:transparent;}
  [data-testid="stSidebar"] [data-testid="stExpander"] summary {padding:.35rem .4rem; background:transparent !important;}
  [data-testid="stSidebar"] [data-testid="stExpander"] summary span, [data-testid="stSidebar"] [data-testid="stExpander"] summary svg {color:#9fc3dc !important;}
  [data-testid="stSidebar"] [data-testid="stExpander"] summary p {font-size:.72rem; font-weight:700; letter-spacing:.12em; text-transform:uppercase; color:#9fc3dc;}
  [data-testid="stSidebar"] [data-testid="stExpander"] [data-testid="stVerticalBlock"] {gap:.15rem;}
  [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] {background:rgba(255,255,255,.1); border:1px solid rgba(255,255,255,.18); border-radius:10px;}
  [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] p {color:#fff; font-weight:650;}
  [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]:hover {background:rgba(255,255,255,.18);}
  [data-testid="stSidebar"] hr {border-color: rgba(255,255,255,.12);}
  .brand {padding: .45rem .2rem 1.15rem; display:flex; align-items:center; gap:.8rem;}
  .brand-logo {background:#fff; border-radius:12px; padding:.55rem .8rem; box-shadow:0 8px 24px rgba(0,0,0,.22); display:flex; align-items:center;}
  .brand-logo img {height:40px; display:block;}
  .brand-mark {width:40px; height:40px; border-radius:12px; display:grid; place-items:center; color:#0d3a5c; background:#f0b73f; font-size:1.35rem; font-weight:900; box-shadow:0 8px 24px rgba(0,0,0,.22);}
  .brand-name {color:#fff; font-size:1.1rem; font-weight:760; letter-spacing:-.02em;}
  .brand-sub {color:#9fc3dc; font-size:.72rem; text-transform:uppercase; letter-spacing:.12em; margin-top:.1rem;}
  [data-testid="stSidebarUserContent"] {padding-top:.4rem !important;}
  .eyebrow {font-size:.73rem; font-weight:750; color:var(--teal); text-transform:uppercase; letter-spacing:.14em; margin-bottom:.45rem;}
  .page-title {font-family: "Barlow Condensed", Barlow, sans-serif; font-weight:700; font-size:2.35rem; line-height:1.08; color:var(--ink); letter-spacing:-.035em; margin:0;}
  .page-sub {color:var(--muted); font-size:.98rem; margin-top:.55rem; max-width:760px; line-height:1.55;}
  .metric-card {background:var(--paper); border:1px solid var(--line); border-radius:16px; padding:1.15rem 1.2rem; min-height:132px; box-shadow:0 4px 18px rgba(19,37,61,.045); position:relative; overflow:hidden;}
  .metric-card:after {content:""; position:absolute; width:70px; height:70px; border-radius:50%; right:-25px; top:-27px; background:var(--tint);}
  .metric-icon {width:32px; height:32px; border-radius:9px; display:grid; place-items:center; background:var(--tint); color:var(--accent); font-weight:800; margin-bottom:.75rem;}
  .metric-label {font-size:.72rem; color:var(--muted); text-transform:uppercase; letter-spacing:.1em; font-weight:720;}
  .metric-value {font-family:"Barlow Condensed", Barlow, sans-serif; font-weight:700; font-size:clamp(1.35rem,2vw,1.75rem); color:var(--ink); letter-spacing:-.03em; margin-top:.2rem; white-space:nowrap;}
  .metric-note {font-size:.78rem; color:var(--muted); margin-top:.25rem;}
  .card {background:var(--paper); border:1px solid var(--line); border-radius:16px; padding:1.25rem 1.35rem; box-shadow:0 4px 18px rgba(19,37,61,.04);}
  .record-card {background:linear-gradient(135deg,#0d3a5c,#1778ba); color:#fff; border-radius:18px; padding:1.45rem 1.55rem; box-shadow:0 12px 34px rgba(20,42,67,.18); margin:.4rem 0 1rem;}
  .record-card .meta {color:#bcdcf0; text-transform:uppercase; letter-spacing:.1em; font-size:.7rem; font-weight:700;}
  .record-card .desc {font-family:"Barlow Condensed", Barlow, sans-serif; font-weight:700; font-size:1.9rem; letter-spacing:-.02em; margin:.5rem 0 .4rem; color:#fff;}
  .record-card .account {color:#cfe6f5; font-size:.84rem; margin-top:.2rem;}
  .section-kicker {font-size:.74rem; text-transform:uppercase; letter-spacing:.11em; color:var(--muted); font-weight:750; margin:1.75rem 0 .65rem;}
  div[data-testid="stForm"] {background:var(--paper); border:1px solid var(--line); border-radius:16px; padding:1.2rem 1.3rem 1.35rem; box-shadow:0 4px 18px rgba(19,37,61,.04);}
  div[data-testid="stDataFrame"] {border:1px solid var(--line); border-radius:14px; overflow:hidden; box-shadow:0 3px 14px rgba(19,37,61,.035);}
  .stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {border-radius:10px; min-height:2.65rem; font-weight:680; border:1px solid #d8e0e8; background:#fff; color:var(--ink);}
  .stButton > button:hover, .stDownloadButton > button:hover, .stFormSubmitButton > button:hover {border-color:#9fb1c1; color:#0d3a5c;}
  .stButton > button[kind="primary"], .stDownloadButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {background:var(--teal); color:#fff; border-color:var(--teal); box-shadow:0 5px 15px rgba(23,120,186,.22);}
  .stButton > button[kind="primary"]:hover, .stDownloadButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primary"]:hover {background:#0b7069; border-color:#0d3a5c; color:#fff;}
  [data-baseweb="select"] > div, .stTextInput input, .stNumberInput input, .stTextArea textarea {border-radius:10px !important; border-color:#dce3eb !important; background:#fff !important;}
  [data-testid="stAlert"] {border-radius:12px;}
  hr {border-color:var(--line); margin:2rem 0;}
  @media (max-width: 900px) {
    [data-testid="stMainBlockContainer"] {padding:1.5rem 1.1rem 3rem;}
    .page-title{font-size:1.9rem;}
    [data-testid="stHorizontalBlock"] {flex-wrap:wrap; gap:.8rem !important;}
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {min-width:210px; flex:1 1 calc(50% - .8rem) !important; width:auto !important;}
  }
  @media (max-width: 560px) {
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {min-width:100%; flex-basis:100% !important;}
  }
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def get_store():
    schema = load_schema(SCHEMA_PATH)
    store = Store(DATA_DIR / "home_records.db", schema, docs_dir=DOCS_DIR)
    store.init()
    store.daily_backup()
    return schema, store


@st.cache_resource
def get_users():
    return UserStore(DATA_DIR / "home_records.db")


# --------------------------------------------------------------------------- shared look
def page_header(title: str, subtitle: str = "", eyebrow: str = "Workspace") -> None:
    sub = f'<div class="page-sub">{escape(subtitle)}</div>' if subtitle else ""
    st.markdown(f'<div class="eyebrow">{escape(eyebrow)}</div><h1 class="page-title">{escape(title)}</h1>{sub}',
                unsafe_allow_html=True)


def section_label(text: str) -> None:
    st.markdown(f'<div class="section-kicker">{escape(text)}</div>', unsafe_allow_html=True)


def metric_card(label: str, value: str, note: str, icon: str, tone: str = "teal") -> None:
    colors = {
        "teal": ("#1778ba", "#e6f1f8"), "navy": ("#0d3a5c", "#e6edf3"),
        "gold": ("#c98a10", "#fff4d6"), "rose": ("#b84e60", "#fdeff1"),
    }
    accent, tint = colors[tone]
    st.markdown(
        f'<div class="metric-card" style="--accent:{accent};--tint:{tint}">'
        f'<div class="metric-icon">{escape(icon)}</div><div class="metric-label">{escape(label)}</div>'
        f'<div class="metric-value">{escape(value)}</div><div class="metric-note">{escape(note)}</div></div>',
        unsafe_allow_html=True)


def record_card(meta: str, title: str, line: str = "") -> None:
    extra = f'<div class="account">{escape(line)}</div>' if line else ""
    st.markdown(f'<div class="record-card"><div class="meta">{escape(meta)}</div>'
                f'<div class="desc">{escape(title)}</div>{extra}</div>', unsafe_allow_html=True)


def sidebar_brand() -> None:
    if LOGO_B64:
        mark = f'<div class="brand-logo"><img src="data:image/png;base64,{LOGO_B64}" alt="logo"></div>'
    else:
        mark = '<div class="brand-mark">⌂</div>'
    st.sidebar.markdown(
        f'<div class="brand">{mark}<div><div class="brand-name">{escape(APP_TITLE)}</div>'
        f'<div class="brand-sub">Household records</div></div></div>', unsafe_allow_html=True)


# --------------------------------------------------------------------------- helpers
def flash(message: str) -> None:
    st.session_state["_flash"] = message


def show_flash() -> None:
    message = st.session_state.pop("_flash", None)
    if message:
        st.success(message)


def record_title(module: dict, rec: dict) -> str:
    return str(rec.get(module["title_field"]) or "(untitled)")


def link_label(value) -> str:
    info = link_info(value, NAS_ROOT, NAS_SHARE_BASE)
    return {
        ("none", ""): "",
        ("url", ""): "🔗 link",
        ("path", "ok"): "✅ found",
        ("path", "missing"): "⚠️ not found",
        ("path", "unchecked"): "📁 path (NAS not mounted)",
    }.get((info["kind"], info["status"]), "")


def records_frame(module: dict, records: list[dict]) -> pd.DataFrame:
    rows = []
    for rec in records:
        row = {"ID": rec["id"]}
        for f in module["fields"]:
            value = rec.get(f["key"])
            row[f["label"]] = fmt_number(value) if f["type"] == "number" else (value or "")
        row["Link check"] = link_label(rec.get("doc_link"))
        rows.append(row)
    return pd.DataFrame(rows)


def render_field(f: dict, current, key: str):
    label = f["label"] + (" *" if f["required"] else "")
    help_text = f["help"] or None
    t = f["type"]
    if t == "longtext":
        return st.text_area(label, value=current or "", key=key, help=help_text)
    if t == "select":
        options = [""] + list(f["options"])
        if current and current not in options:
            options.append(current)  # keep legacy values visible
        index = options.index(current) if current in options else 0
        return st.selectbox(label, options, index=index, key=key, help=help_text)
    if t == "date":
        try:
            value = parse_date(current)
        except ValueError:
            value = None
        return st.date_input(label, value=value, key=key, help=help_text,
                             min_value=date(1900, 1, 1), max_value=date(2100, 12, 31), format="YYYY-MM-DD")
    if t == "number":
        shown = fmt_number(current) if current is not None else ""
        return st.text_input(label, value=shown, key=key, help=help_text or "Numbers only")
    if t == "last4":
        return st.text_input(label, value=current or "", key=key, max_chars=4,
                             help=help_text or "Last 4 characters only")
    if t == "path":
        return st.text_input(label, value=current or "", key=key,
                             help=help_text or "Path inside the NAS (e.g. Home/Insurance/policy.pdf) or a share URL")
    return st.text_input(label, value=current or "", key=key, help=help_text)


# --------------------------------------------------------------------------- pages
def dashboard(schema, store) -> None:
    page_header("Dashboard", "Renewals, expiries and records that need a look.", "Overview")
    window = st.slider("Show reminders due within (days)", 7, 365, 90, step=7)
    items = renewal_items(store, schema, window_days=window)
    overdue = [i for i in items if i["days_left"] < 0]
    soon = [i for i in items if i["days_left"] >= 0]
    stale = review_due(store, schema)
    total = sum(store.count(k) for k in schema["modules"])

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        metric_card("Records", f"{total:,}", f"in {len(schema['modules'])} forms", "▦", "teal")
    with c2:
        metric_card("Overdue", str(len(overdue)), "past their date", "!", "rose")
    with c3:
        metric_card(f"Due in {window} days", str(len(soon)), "coming up", "◷", "gold")
    with c4:
        metric_card("Needs review", str(len(stale)), "not reviewed in a year", "✓", "navy")

    def table(rows):
        return pd.DataFrame([{
            "Due": r["due"].isoformat(), "Days left": r["days_left"], "Form": r["form"],
            "Record": r["record"], "What": r["what"], "Alert": "🔔" if r["alert"] else "",
        } for r in rows])

    if overdue:
        section_label("Overdue")
        st.dataframe(table(overdue), hide_index=True, width="stretch")
    section_label("Coming up")
    if soon:
        st.dataframe(table(soon), hide_index=True, width="stretch")
    else:
        st.info("Nothing due in this window. Add dates to fields marked as renewals (insurance renewal, warranty end, ...).")

    section_label(f"Records not reviewed in over a year ({len(stale)})")
    if stale:
        st.dataframe(pd.DataFrame([{
            "Form": s["form"], "Record": s["record"],
            "Last reviewed": s["last_reviewed"].isoformat() if s["last_reviewed"] else "never",
        } for s in stale]), hide_index=True, width="stretch")
    else:
        st.write("All records have been reviewed within a year.")

    section_label("Records per form")
    st.dataframe(pd.DataFrame([{
        "Section": m["group"], "Form": m["label"], "Records": store.count(k),
    } for k, m in schema["modules"].items()]), hide_index=True, width="stretch")


def grid_config(module: dict) -> dict:
    """Map each field type to a st.data_editor column so the grid shows dropdowns, dates and numbers."""
    cfg = {"ID": st.column_config.NumberColumn("ID", disabled=True, pinned=True, width="small",
                                                help="Assigned automatically. Leave blank on new rows."),
           "Link check": st.column_config.TextColumn("Link check", disabled=True),
           "Files": st.column_config.TextColumn("Files", disabled=True, width="small",
                                                help="Documents and pictures uploaded to this row (Detail form tab)")}
    for f in module["fields"]:
        label, t, h = f["label"], f["type"], (f["help"] or None)
        req = f["required"]
        pin = f["key"] == module["title_field"]
        if t == "select":
            cfg[label] = st.column_config.SelectboxColumn(label, options=list(f["options"]), required=False, help=h, pinned=pin)
        elif t == "date":
            cfg[label] = st.column_config.DateColumn(label, format="YYYY-MM-DD", min_value=date(1900, 1, 1),
                                                     max_value=date(2100, 12, 31), help=h)
        elif t == "number":
            cfg[label] = st.column_config.NumberColumn(label, help=h)
        elif t == "last4":
            cfg[label] = st.column_config.TextColumn(label, max_chars=4, help=h or "Last 4 characters only")
        elif t == "longtext":
            cfg[label] = st.column_config.TextColumn(label, width="large", help=h)
        else:
            cfg[label] = st.column_config.TextColumn(label, required=False, help=h, pinned=pin)
    return cfg


def grid_tab(module: dict, store) -> None:
    key = module["key"]
    version = st.session_state.get(f"ver_{key}", 0)
    query = st.text_input("Search", key=f"search_{key}", placeholder="Type to filter rows")
    records = store.list(key, query or None)
    st.caption("Edit any cell, add rows at the bottom (＋), or select rows and press Delete. "
               "Nothing is saved until you press Save changes.")
    counts: dict[int, int] = {}
    for a in store.attachments(key):
        counts[a["record_id"]] = counts.get(a["record_id"], 0) + 1
    frame = grid.to_frame(module, records, extras={
        "Link check": [link_label(r.get("doc_link")) for r in records],
        "Files": [f"📎 {counts[r['id']]}" if counts.get(r["id"]) else "" for r in records]})
    edited = st.data_editor(frame, key=f"grid_{key}_{version}_{query}", num_rows="dynamic", hide_index=True,
                            column_config=grid_config(module), width="stretch")
    changes = grid.diff(module, records, edited.drop(columns=["Link check", "Files"], errors="ignore"))
    adds, ups, dels = len(changes["adds"]), len(changes["updates"]), len(changes["deletes"])
    pending = adds + ups + dels
    for e in changes["errors"]:
        st.error(e)
    if pending:
        st.info(f"Pending: {adds} new, {ups} edited, {dels} to delete.")
    confirmed = True
    if dels:
        confirmed = st.checkbox(f"Confirm permanently deleting {dels} row(s)", key=f"confirm_{key}_{version}")
    can_save = bool(pending) and not changes["errors"] and confirmed
    if st.button("Save changes", type="primary", key=f"save_{key}", disabled=not can_save) and can_save:
        result = grid.apply(store, key, changes)
        st.session_state[f"ver_{key}"] = version + 1
        flash(f"Saved: {result['added']} added, {result['updated']} updated, {result['deleted']} deleted.")
        st.rerun()


def photos_section(module: dict, store, rid: int, title: str) -> None:
    """Upload, view, caption and remove pictures for one record (electrical panel, shutoff valve, serial plate...)."""
    key = module["key"]
    section_label("Photos, scans and documents")
    ver = st.session_state.get(f"phv_{key}_{rid}", 0)
    files = st.file_uploader("Add pictures, scans or PDFs (camera, gallery or files)", type=ACCEPTED_DOCS, accept_multiple_files=True,
                             key=f"up_{key}_{rid}_{ver}", help="Pictures are shrunk and location data is removed. PDFs and scans are kept as they are.")
    caption = st.text_input("Caption for the new pictures", key=f"cap_{key}_{rid}_{ver}",
                            placeholder="e.g. Main panel with door open, breaker 12 = kitchen")
    if files and st.button(f"Save {len(files)} file(s)", type="primary", key=f"phsave_{key}_{rid}"):
        saved, problems = 0, []
        for f in files:
            try:
                data, ext = process_document(f.getvalue())
                store.add_attachment(key, rid, f.name, data, ext, caption)
                saved += 1
            except ValueError as exc:
                problems.append(f"{f.name}: {exc}")
        st.session_state[f"phv_{key}_{rid}"] = ver + 1
        flash(f"Saved {saved} file(s)." + (" Skipped: " + "; ".join(problems) if problems else ""))
        st.rerun()
    for doc in store.attachments(key, rid, kind="pdf"):
        blob = store.attachment_bytes(doc)
        if blob is not None:
            c1, c2 = st.columns([4, 1])
            c1.write(f"📄 {doc['filename']}")
            c2.download_button("Open", blob, file_name=doc["filename"], mime="application/pdf", key=f"pdf_{doc['id']}")
    atts = store.attachments(key, rid, kind="image")
    if not atts:
        st.caption("No pictures yet.")
        return
    cols = st.columns(3)
    for i, att in enumerate(atts):
        data = store.attachment_bytes(att)
        with cols[i % 3]:
            if data is None:
                st.warning(f"{att['filename']}: file missing")
            else:
                st.image(data, caption=att["caption"] or att["filename"], width="stretch")
            with st.expander("Edit"):
                new_cap = st.text_input("Caption", value=att["caption"] or "", key=f"ecap_{att['id']}")
                if new_cap != (att["caption"] or "") and st.button("Save caption", key=f"scap_{att['id']}"):
                    store.set_caption(att["id"], new_cap)
                    st.rerun()
                if data is not None:
                    st.download_button("Download", data, file_name=att["filename"], key=f"dl_{att['id']}")
                if st.button("Delete picture", key=f"delph_{att['id']}"):
                    store.delete_attachment(att["id"])
                    flash("Picture deleted.")
                    st.rerun()


def pdf_import_page(schema, store) -> None:
    page_header("Import from PDF", "Drop in statements, policies, bills and tax forms. I read the text on this computer, "
                "suggest values, and you check and save. Nothing leaves your machine.", "Overview")
    show_flash()
    files = st.file_uploader("PDF files (text-based, not scans)", type=["pdf"], accept_multiple_files=True,
                             key=f"pdfs_{st.session_state.get('pdfv', 0)}")
    if not files:
        st.caption("Works best on insurance declarations, mortgage / loan / bank / credit-card statements, utility "
                   "bills, property tax bills and tax forms. Scanned images have no text to read.")
        return
    options = {m["label"]: m["key"] for m in schema["modules"].values()}
    labels = list(options)
    for f in files:
        data = f.getvalue()
        fid = hashlib.sha1(data).hexdigest()[:12]
        with st.expander(f"📄 {f.name}", expanded=len(files) == 1):
            try:
                text = extract_text(data)
            except ValueError as exc:
                st.warning(f"{f.name}: {exc}")
                continue
            guess, score = detect_form(text)
            default = schema["modules"][guess]["label"] if guess else labels[0]
            pick = st.selectbox("Which form is this?", labels, index=labels.index(default), key=f"pdftype_{fid}",
                                help="Chosen automatically from the words in the PDF. Change it if it is wrong.")
            module = schema["modules"][options[pick]]
            prefill = st.checkbox("Pre-fill the fields with what I can find in the PDF", value=True, key=f"pdfpre_{fid}")
            found = suggest(module, text, f.name) if prefill else {}
            title = found.get(module["title_field"])
            match = next((r for r in store.list(module["key"])
                          if title and str(r.get(module["title_field"]) or "").strip().lower() == title.strip().lower()), None)
            rec = dict(match) if match else {}
            for k, v in found.items():
                if v not in (None, "") and (k != "notes" or not rec.get("notes")):
                    rec[k] = v
            if match:
                st.caption(f"An existing record named “{title}” was found; saving will update it.")

            left, right = st.columns(2)
            with left:
                section_label("The document")
                shown = False
                try:
                    st.pdf(data, height=720)
                    shown = True
                except Exception:
                    st.info("The built-in PDF viewer is not available here. Use Open PDF, or copy from the text box below.")
                st.download_button("Open PDF", data, file_name=f.name, mime="application/pdf", key=f"pdfopen_{fid}")
                st.caption("Select text in the PDF and copy it into the fields on the right. If the PDF will not let you "
                           "select text, copy from this box instead (it is the text I could read):")
                st.text_area("Text read from the PDF", value=text, height=240, key=f"pdftext_{fid}",
                             label_visibility="collapsed")
            with right:
                section_label("Details to save")
                with st.form(f"pdfform_{fid}_{module['key']}"):
                    values = {}
                    for fld in module["fields"]:
                        values[fld["key"]] = render_field(fld, rec.get(fld["key"]) if rec else fld["default"],
                                                          f"pdf_{fid}_{module['key']}_{fld['key']}")
                    attach = st.checkbox("Keep a copy of this PDF with the record", value=True, key=f"pdfkeep_{fid}")
                    go = st.form_submit_button("Save to " + pick, type="primary")
                if go:
                    clean, errors = validate_record(module, values, apply_defaults=not match)
                    if errors:
                        for e in errors:
                            st.error(e)
                    else:
                        rid = store.save(module["key"], clean, match["id"] if match else None)
                        if attach:
                            store.add_attachment(module["key"], rid, f.name, data, "pdf")
                        st.session_state["pdfv"] = st.session_state.get("pdfv", 0) + 1
                        flash(f"Saved “{clean[module['title_field']]}” to {pick}.")
                        st.rerun()


def hsa_page(schema, store) -> None:
    page_header("HSA tracker", "Upload receipts and scans, then keep the register current. Totals update as you fill it in.",
                "Health Savings (HSA / FSA)")
    show_flash()
    mod = schema["modules"]["health_receipts"]
    accounts = [r["name"] for r in store.list("health_accounts") if r.get("name")]

    section_label("Quick upload: one register row per scan")
    c1, c2 = st.columns(2)
    account = c1.selectbox("Account", accounts or ["(add an account first)"], key="hsa_account")
    year = c2.text_input("Tax year", value=str(date.today().year), key="hsa_year")
    ver = st.session_state.get("hsa_ver", 0)
    files = st.file_uploader("Receipts, EOBs, statements: scanned PDFs or pictures", type=ACCEPTED_DOCS,
                             accept_multiple_files=True, key=f"hsa_up_{ver}")
    st.caption("Each file becomes a row in the register with the scan attached. Fill in the date, provider and amount "
               "in the register below.")
    if files and st.button(f"Add {len(files)} file(s) to the register", type="primary", key="hsa_add"):
        saved, problems = 0, []
        for f in files:
            try:
                data, ext = process_document(f.getvalue())
            except ValueError as exc:
                problems.append(f"{f.name}: {exc}")
                continue
            raw = {"description": f"Receipt - {Path(f.name).stem}"[:80], "tax_year": year.strip(),
                   "reimbursed": "Save for later", "status": "Pending",
                   "account": account if accounts else "",
                   "notes": "Added by quick upload. Fill in date, provider and amount."}
            clean, errs = validate_record(mod, raw, apply_defaults=True)
            if errs:
                problems.append(f"{f.name}: " + "; ".join(errs))
                continue
            rid = store.save("health_receipts", clean)
            store.add_attachment("health_receipts", rid, f.name, data, ext)
            saved += 1
        st.session_state["hsa_ver"] = ver + 1
        flash(f"Added {saved} row(s) to the register." + (" Skipped: " + "; ".join(problems) if problems else ""))
        st.rerun()

    receipts = store.list("health_receipts")
    attached = {a["record_id"] for a in store.attachments("health_receipts")}
    years = sorted({str(r.get("tax_year") or "") for r in receipts if r.get("tax_year")}, reverse=True)
    pick = st.selectbox("Show tax year", ["All years"] + years, key="hsa_filter")
    s = hsa_summarize(receipts, attached, None if pick == "All years" else pick)
    section_label("Where things stand")
    m1, m2, m3, m4 = st.columns(4)
    with m1: metric_card("Expenses", f"${s['total']:,.2f}", f"{s['count']} register rows", "🧾", "teal")
    with m2: metric_card("Reimbursed", f"${s['reimbursed']:,.2f}", "paid back from the account", "✅", "teal")
    with m3: metric_card("Not yet reimbursed", f"${s['unreimbursed']:,.2f}", "available to claim", "💰", "gold")
    with m4: metric_card("Needs attention", str(len(set(s["needs_details"]) | set(s["no_receipt"]))),
                         f"{len(s['needs_details'])} missing date/amount, {len(s['no_receipt'])} no receipt", "⚠️", "rose")
    if s["table"]:
        st.dataframe(pd.DataFrame(s["table"]), hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="$%.2f") for c in ("Expenses", "Reimbursed", "Not yet reimbursed")})

    section_label("Register (edit directly)")
    grid_tab(mod, store)

    section_label("Contributions")
    acc = store.list("health_accounts")
    if acc:
        st.dataframe(pd.DataFrame([{"Account": a.get("name"), "Type": a.get("account_type"), "Plan year": a.get("plan_year"),
                                    "Annual limit": a.get("annual_limit"), "Contributed": a.get("contributed"),
                                    "Room left": (a.get("annual_limit") or 0) - (a.get("contributed") or 0) if a.get("annual_limit") else None,
                                    "Use-by": a.get("use_by")} for a in acc]), hide_index=True, width="stretch")
    else:
        st.caption("Add your accounts under HSA, FSA and HRA accounts to see limits and contributions here.")


def search_page(schema, store) -> None:
    page_header("Search", "Finds records (every field) and documents (file name, folder, caption and the text inside PDFs).", "Overview")
    show_flash()
    q = st.text_input("Search", key="search_q", placeholder="e.g. passport, Acme policy, dentist 2025, HO-8841").strip()
    sections = ["Everything"] + [g["name"] for g in schema["groups"]]
    where = st.selectbox("Where", sections, key="search_where")
    if store.attachments():
        store.index_documents()
    if not q:
        st.caption("Type a word or several words; all of them must match. Try a name, a policy or account last 4, a year, a provider.")
        return
    res = search_all(store, schema, q, None if where == "Everything" else where)
    st.caption(f"{len(res['records'])} record(s) · {len(res['files'])} document(s)")

    def open_record(key: str, title: str) -> None:
        st.session_state["nav_choice"] = f"form:{key}"
        st.session_state[f"search_{key}"] = title

    section_label("Records")
    if not res["records"]:
        st.caption("No records match.")
    for r in res["records"]:
        c1, c2 = st.columns([6, 1])
        c1.markdown(f"**{escape(r['title'])}**  \n<span style='color:#6b7280'>{escape(r['group'])} › {escape(r['label'])}"
                    f"{' · ' + escape(r['status']) if r['status'] else ''}</span>"
                    + (f"  \n{escape(r['snippet'])}" if r["snippet"] else ""), unsafe_allow_html=True)
        c2.button("Open", key=f"sr_{r['module']}_{r['id']}", on_click=open_record, args=(r["module"], r["title"]))

    section_label("Documents")
    if not res["files"]:
        st.caption("No documents match.")
    for fl in res["files"]:
        c1, c2 = st.columns([6, 1])
        c1.markdown(f"{'📄' if fl['pdf'] else '🖼️'} **{escape(Path(fl['path']).name)}**  \n"
                    f"<span style='color:#6b7280'>{escape(fl['label'])} › {escape(fl['record_title'])} · {escape(str(Path(fl['path']).parent))}</span>"
                    + (f"  \n{escape(fl['snippet'])}" if fl["snippet"] else ""), unsafe_allow_html=True)
        blob = store.attachment_bytes({"stored": fl["path"]})
        if blob is not None:
            c2.download_button("Open", blob, file_name=Path(fl["path"]).name, key=f"sf_{fl['id']}")


def library_page(schema, store) -> None:
    page_header("Documents library", "Every uploaded document and picture, filed in folders by section, form and year.", "Overview")
    show_flash()
    atts = store.attachments()
    if not atts:
        st.info("Nothing uploaded yet. Open any record, go to the Detail form tab and add files, or use the HSA tracker.")
        return
    q = st.text_input("Search file or folder name", key="lib_q").strip().lower()
    labels = sorted({schema["modules"][a["module"]]["label"] for a in atts if a["module"] in schema["modules"]})
    pick = st.selectbox("Form", ["All forms"] + labels, key="lib_form")
    rows = []
    for a in atts:
        mod = schema["modules"].get(a["module"])
        if not mod or (pick != "All forms" and mod["label"] != pick) or (q and q not in a["stored"].lower() and q not in a["filename"].lower()):
            continue
        rows.append((a, mod))
    st.caption(f"{len(rows)} file(s). Folder: {DOCS_DIR}")
    for a, mod in rows[:200]:
        c1, c2 = st.columns([5, 1])
        c1.write(f"{'📄' if a['stored'].endswith('.pdf') else '🖼️'} {a['stored']}")
        data = store.attachment_bytes(a)
        if data is not None:
            c2.download_button("Open", data, file_name=Path(a["stored"]).name, key=f"lib_{a['id']}")
    if len(rows) > 200:
        st.caption("Showing the first 200; narrow the search to see more.")


def gallery_page(schema, store) -> None:
    page_header("Photo gallery", "Every picture you have saved, across all forms.", "Overview")
    show_flash()
    atts = store.attachments(kind="image")
    if not atts:
        st.info("No pictures yet. Open any record, go to the Detail form tab and add pictures under Photos.")
        return
    labels = sorted({schema["modules"][a["module"]]["label"] for a in atts if a["module"] in schema["modules"]})
    pick = st.selectbox("Show", ["All forms"] + labels)
    n = 0
    cols = st.columns(4)
    for att in atts:
        mod = schema["modules"].get(att["module"])
        if not mod or (pick != "All forms" and mod["label"] != pick):
            continue
        rec = store.get(att["module"], att["record_id"]) or {}
        data = store.attachment_bytes(att)
        if data is None:
            continue
        with cols[n % 4]:
            st.image(data, caption=f"{mod['label']} · {record_title(mod, rec)}" + (f" - {att['caption']}" if att["caption"] else ""),
                     width="stretch")
        n += 1


def module_page(schema, store, module: dict) -> None:
    key = module["key"]
    count = store.count(key)
    page_header(module["label"], f"{count} record(s) in this form", module["group"])
    show_flash()
    tab_list, tab_edit = st.tabs(["Grid (edit inline)", "Detail form"])

    with tab_list:
        grid_tab(module, store)

    with tab_edit:
        records = store.list(key)
        choices = {"➕ New record": None}
        for r in records:
            choices[f"#{r['id']} · {record_title(module, r)}"] = r["id"]
        picked = st.selectbox("Record", list(choices), key=f"pick_{key}")
        rid = choices[picked]
        rec = store.get(key, rid) if rid else {}
        version = st.session_state.get(f"ver_{key}", 0)

        if rid:
            dates = [f"{f['label']}: {rec[f['key']]}" for f in module["renewal_fields"] if rec.get(f["key"])]
            record_card(f"{module['group']} · record #{rid}", record_title(module, rec),
                        " · ".join(([rec["status"]] if rec.get("status") else []) + dates[:2]))

        with st.form(f"form_{key}_{rid or 'new'}_{version}"):
            values = {}
            for f in module["fields"]:
                current = rec.get(f["key"]) if rid else f["default"]
                values[f["key"]] = render_field(f, current, f"{key}_{rid or 'new'}_{f['key']}_{version}")
            submitted = st.form_submit_button("Save record", type="primary")

        if submitted:
            clean, errors = validate_record(module, values)
            if errors:
                for e in errors:
                    st.error(e)
            else:
                new_id = store.save(key, clean, rid)
                st.session_state[f"ver_{key}"] = version + 1
                flash(f"Saved #{new_id} · {clean[module['title_field']]}")
                st.rerun()

        if rid:
            photos_section(module, store, rid, record_title(module, rec))
        else:
            st.caption("To add pictures, save the record first, then pick it from the list above.")

        if rid:
            info = link_info(rec.get("doc_link"), NAS_ROOT, NAS_SHARE_BASE)
            if info["url"]:
                st.link_button("Open document / share link", info["url"])
            elif info["status"] == "missing":
                st.warning("The document link points to a file that was not found on the NAS.")
            with st.expander("Delete this record"):
                sure = st.checkbox("Yes, delete it permanently", key=f"sure_{key}_{rid}")
                if st.button("Delete", key=f"del_{key}_{rid}", disabled=not sure):
                    store.delete(key, rid)
                    st.session_state[f"ver_{key}"] = version + 1
                    flash("Record deleted.")
                    st.rerun()


def export_import(schema, store) -> None:
    page_header("Export & import", "One Excel workbook with a sheet per form, plus a Renewals sheet. "
                "Edit it in Excel and import it back.", "Overview")
    c1, c2 = st.columns(2)
    with c1:
        st.download_button("⬇️ Download all records (.xlsx)", build_workbook(store, schema),
                           file_name=f"home-records-{date.today():%Y-%m-%d}.xlsx", mime=XLSX_MIME, type="primary")
    with c2:
        st.download_button("⬇️ Download blank template (.xlsx)", build_workbook(store, schema, template=True),
                           file_name="home-records-template.xlsx", mime=XLSX_MIME)

    section_label("Import")
    st.caption("Rows with an ID update that record. Rows with a blank ID are matched to an existing record with the same name (only the cells you filled in are changed); anything new is added. Invalid rows are skipped and listed.")
    upload = st.file_uploader("Excel file", type=["xlsx"])
    dry = st.checkbox("Check only (do not save)", value=True)
    by_name = st.checkbox("Match rows without an ID by name (prevents duplicates when you import again)", value=True)
    if upload is not None and st.button("Run import", type="primary"):
        report = import_workbook(store, schema, upload.getvalue(), dry_run=dry, match_by_title=by_name)
        if dry:
            msg = (f"Check only - would add {report['inserted']}, update {report['updated']}, "
                   f"match {report['matched']} existing by name, skip {report['skipped']}.")
        else:
            msg = (f"Added {report['inserted']}, updated {report['updated']}, "
                   f"matched {report['matched']} existing by name, skipped {report['skipped']}.")
        st.success(msg)
        if report["ignored_sheets"]:
            st.info("Ignored sheets: " + ", ".join(report["ignored_sheets"]))
        for line in report["errors"][:100]:
            st.error(line)
        if len(report["errors"]) > 100:
            st.warning(f"... and {len(report['errors']) - 100} more problems")


def accounts_page(schema, store) -> None:
    page_header("Accounts & access", "Who can sign in, and how they prove it is them.", "Setup")
    user_management(st, get_users())


def backup_page(schema, store) -> None:
    page_header("Backup & settings", "Download a copy of everything, and see where your data lives.", "Setup")
    st.download_button("⬇️ Download database backup (.db)", store.backup_bytes(),
                       file_name=f"home_records-{date.today():%Y%m%d}.db", mime="application/octet-stream",
                       type="primary")
    if store.attachments():
        st.download_button("⬇️ Download all pictures and PDFs (.zip)", store.photos_zip(),
                           file_name=f"home-records-photos-{date.today():%Y%m%d}.zip", mime="application/zip")
    st.caption(f"Automatic daily backups (last 14) are kept in {DATA_DIR / 'backups'}. Uploaded documents are filed in "
               f"{DOCS_DIR} as Section / Form / Year / file, and are not part of the database backup.")
    if store.attachments() and st.button("Organize documents into folders",
                                         help="Moves older uploads into the readable folder layout and re-files anything whose record title or year changed."):
        flash(f"Organized {store.refile_all()} file(s).")
        st.rerun()
    section_label("Paths")
    st.write(f"Database: `{store.path}`")
    nas_ok = Path(NAS_ROOT).is_dir()
    st.write(f"NAS root: `{NAS_ROOT}` - {'mounted ✅' if nas_ok else 'not mounted (links are stored but not checked)'}")
    st.write(f"Share link base: `{NAS_SHARE_BASE or '(not set)'}`")
    st.write(f"Schema file: `{SCHEMA_PATH}` - edit it, then restart the container to apply changes.")
    section_label("Forms")
    st.dataframe(pd.DataFrame([{
        "Section": m["group"], "Form": m["label"], "Fields": len(m["fields"]),
        "Reminder fields": ", ".join(f["label"] for f in m["renewal_fields"]),
    } for m in schema["modules"].values()]), hide_index=True, width="stretch")


# --------------------------------------------------------------------------- navigation
def build_nav(schema) -> list[tuple[str, list[tuple[str, str]]]]:
    """[(group name, [(page id, label), ...]), ...] in sidebar order."""
    groups = [("Overview", [("dashboard", "Dashboard"), ("search", "Search"), ("export", "Export & import"), ("pdfimport", "Import from PDF"), ("library", "Documents library"), ("gallery", "Photo gallery")])]
    for g in schema["groups"]:
        items = [(f"form:{m['key']}", m["label"]) for m in g["modules"]]
        if g["name"].startswith("Health Savings"):
            items.insert(0, ("hsa", "HSA tracker"))
        groups.append((g["name"], items))
    groups.append(("Setup", [("accounts", "Accounts & access"), ("backup", "Backup & settings")]))
    return groups


def sidebar_nav(groups) -> str:
    valid = {pid for _, items in groups for pid, _ in items}
    if st.session_state.get("nav_choice") not in valid:
        st.session_state["nav_choice"] = "dashboard"
    choice = st.session_state["nav_choice"]

    def pick_nav(group_name: str) -> None:
        st.session_state["nav_choice"] = st.session_state[f"nav_radio_{group_name}"]

    def go_search() -> None:
        value = (st.session_state.get("gq") or "").strip()
        if value:
            st.session_state["search_q"] = value
            st.session_state["nav_choice"] = "search"
            st.session_state["gq"] = ""

    st.sidebar.text_input("Search", key="gq", placeholder="🔍 Search records and documents", on_change=go_search,
                          label_visibility="collapsed")
    for group_name, items in groups:
        ids = [pid for pid, _ in items]
        labels = dict(items)
        # keep each group's radio in sync with the current page (None when the page is in another group)
        st.session_state[f"nav_radio_{group_name}"] = choice if choice in ids else None
        with st.sidebar.expander(group_name, expanded=choice in ids):
            st.radio(group_name, ids, index=None, key=f"nav_radio_{group_name}", format_func=labels.get,
                     on_change=pick_nav, args=(group_name,), label_visibility="collapsed")
    return choice


# --------------------------------------------------------------------------- main
def main() -> None:
    if not require_login(st, get_users()):
        return
    try:
        schema, store = get_store()
    except Exception as exc:  # bad schema.yaml, unwritable data folder, ...
        st.error(f"Could not start: {exc}")
        st.stop()

    sidebar_brand()
    page = sidebar_nav(build_nav(schema))
    if not auth_disabled():
        st.sidebar.caption(f"Signed in as {current_user(st)}")
        logout_button(st)
    st.sidebar.caption("Your records stay on this machine.")

    if page == "dashboard":
        dashboard(schema, store)
    elif page == "export":
        export_import(schema, store)
    elif page == "hsa":
        hsa_page(schema, store)
    elif page == "pdfimport":
        pdf_import_page(schema, store)
    elif page == "search":
        search_page(schema, store)
    elif page == "library":
        library_page(schema, store)
    elif page == "gallery":
        gallery_page(schema, store)
    elif page == "accounts":
        accounts_page(schema, store)
    elif page == "backup":
        backup_page(schema, store)
    else:
        module_page(schema, store, schema["modules"][page.split(":", 1)[1]])


main()
