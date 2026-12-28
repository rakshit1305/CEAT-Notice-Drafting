"""CEAT Notice Drafting Console — Streamlit.

State discipline, since this is where Streamlit apps usually come apart:
  * every mutable thing lives in one dict, st.session_state.case[<type>]
  * every widget has an explicit, stable key
  * widget values are read back from st.session_state, never assigned into it
    after the widget exists
  * uploads are parsed once and cached by file digest, so a rerun does not
    re-read a 5 MB workbook
  * nothing is drafted until the button is pressed and the checks pass

With DATABASE_URL set, the same session state is backed by Postgres: people
sign in, each matter is loaded into the session on sign-in and written back at
the end of every run, and drafted notices go to a shared register. Without it
nothing below touches a database.
"""
from __future__ import annotations
import copy
import datetime as dt
import hashlib as _hashlib
import hmac
import html as _h
import re as _re

import streamlit as st

from core import admin_page as ADMIN
from core import auth as AUTH
from core import config as CFG
from core import db as DB
from core import detect as DETECT
from core import draft as DRAFT
from core import extract as EXTRACT
from core import models as MODELS
from core import normalise as NORM
from core import instructions as INS
from core import offices as OFF
from core import skill_loader as SK
from core import store as STORE
from core.analyse import analyse
from core.config import MAX_UPLOAD_MB
from core.extract import extract
from core.schema import (CRITICAL, DATE_COLS, LABELS, TABLE_COLS, TYPES, is_filled, label,
                         questions)
from core.uikit import clean_rows, fit
from core.validate import missing_critical, missing_optional, validate
from core.words import fmt_amount, fmt_date, parse_date, to_float

st.set_page_config(page_title="CEAT Notice Drafting Console",
                   page_icon="⚖️", layout="wide",
                   initial_sidebar_state="expanded")

# ---------------------------------------------------------------- style ----
# Light only: white cards on a warm off-white ground, navy for the actions
# that matter, brass for what CEAT's templates fix, green for what was read.
# The notice itself is paper, set apart from the cards by its edge.
CSS = """
<style>
:root{
  --ink:#1B2333; --dim:#4A5468; --faint:#687185;
  --card:#FFFFFF; --card-2:#FAFAF7; --ground:#F4F3EF;
  --edge:#E2E0D8; --edge-2:#CFCDC4;
  --navy:#1F3561; --navy-2:#2B4679; --navy-soft:#E9EEF7; --navy-line:#C9D4E8;
  --brass:#83631A; --brass-mark:#C9A24A; --brass-soft:#F7EFDB; --brass-line:#E6D3A2;
  --crit:#A3242C; --crit-soft:#FCEFEF; --crit-line:#F0CDD0;
  --warn:#875606; --warn-soft:#FDF4E2; --warn-line:#F0D9A8;
  --ok:#1D6A46;   --ok-soft:#E6F2EB;   --ok-line:#C3E0CF;
  --info:#1F3561; --info-soft:#E9EEF7; --info-line:#C9D4E8;
  --paper:#FFFFFF; --paper-ink:#22252B;
  --serif:Georgia,'Iowan Old Style','Palatino Linotype','Times New Roman',serif;
  --sans:system-ui,-apple-system,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif;
}

/* ---- the ground ------------------------------------------------------- */
.stApp{background:var(--ground);}
.stApp, .stApp p, .stApp li, .stApp label{font-family:var(--sans);}
h1,h2,h3,h4{font-family:var(--serif) !important;
  letter-spacing:-.005em; color:var(--ink) !important;}
/* Streamlit draws its icons as ligature text — they must keep their own font */
span[data-testid="stIconMaterial"], .material-symbols-rounded, .material-icons,
span[class*="material-symbols"]{font-family:'Material Symbols Rounded',
  'Material Symbols Outlined','Material Icons' !important;}
.block-container{padding-top:3.4rem; padding-bottom:3rem; max-width:1560px;}
hr{border-color:var(--edge) !important;}
/* Streamlit's own top bar floats over the page — let the ground show through
   it, and keep the hero clear of it. */
header[data-testid="stHeader"]{background:transparent !important;}
div[data-testid="stToolbar"]{right:.6rem;}

/* ---- cards ------------------------------------------------------------ */
/* Containers created with key="glass…" — Streamlit renders that key as an
   st-key-* class, which is the only stable hook it gives for one container.
   The key keeps its old name so saved layouts and tests still find it. */
div[class*="st-key-glass"], div[data-testid="stVerticalBlockBorderWrapper"]{
  background:var(--card);
  border:1px solid var(--edge) !important;
  border-radius:14px !important;
  box-shadow:0 1px 2px rgba(27,35,51,.04), 0 10px 28px -20px rgba(27,35,51,.22);
  padding:14px 16px;
}

/* forms (the sign-in box) are cards too, not Streamlit's darker outline */
[data-testid="stForm"]{
  background:var(--card); border:1px solid var(--edge) !important;
  border-radius:14px !important; padding:16px 18px !important;
  box-shadow:0 1px 2px rgba(27,35,51,.04), 0 10px 28px -20px rgba(27,35,51,.22);
}

/* the ✕ that drops a file sits in a narrow column: no side padding, or the
   glyph is clipped to a ">" */
[class*="st-key-rm_"] button{
  padding:4px 0 !important; width:100%; min-width:30px; justify-content:center;
}
[class*="st-key-rm_"] button p{ overflow:visible; text-overflow:clip; }

/* ---- the output column follows you down the questions ----------------- */
/* the column must stretch to the row's height or sticky has nowhere to travel */
div[data-testid="stColumn"]{align-self:stretch;}
div[data-testid="stColumn"]:last-of-type > div[data-testid="stVerticalBlock"]{
  position:sticky; top:14px;
  max-height:calc(100vh - 46px); overflow-y:auto; overflow-x:hidden;
  padding-right:6px;
}
@media (max-width:1200px){
  div[data-testid="stColumn"]:last-of-type > div[data-testid="stVerticalBlock"]{
    position:static; max-height:none; overflow:visible;
  }
}

/* ---- sidebar ---------------------------------------------------------- */
section[data-testid="stSidebar"]{
  background:var(--card-2) !important;
  border-right:1px solid var(--edge);
}
section[data-testid="stSidebar"] *{color:var(--ink);}
section[data-testid="stSidebar"] .stRadio label{font-size:.86rem;}

/* ---- hero ------------------------------------------------------------- */
.hero{display:flex; align-items:flex-start; justify-content:space-between;
  gap:24px; flex-wrap:wrap; margin-bottom:.3rem;}
.hero h1{font-size:1.86rem; margin:0 0 .25rem;}
.hero .sub{color:var(--dim); font-size:.88rem; max-width:60ch; line-height:1.6;}
.tier{display:inline-block; padding:4px 12px; border-radius:999px; font-size:.7rem;
  font-weight:600; letter-spacing:.06em; text-transform:uppercase; margin-bottom:.5rem;
  border:1px solid var(--edge);}
.tier.ok{background:var(--ok-soft); color:var(--ok); border-color:var(--ok-line);}
.tier.ns{background:var(--warn-soft); color:var(--warn); border-color:var(--warn-line);}

/* ---- readiness meter -------------------------------------------------- */
.meter{min-width:290px; background:var(--card); border:1px solid var(--edge);
  border-radius:14px; padding:14px 16px;
  box-shadow:0 1px 2px rgba(27,35,51,.04);}
.meter .top{display:flex; justify-content:space-between; align-items:baseline;
  font-size:.74rem; color:var(--dim); letter-spacing:.04em; text-transform:uppercase;}
.meter .big{font-family:var(--serif); font-size:1.5rem; color:var(--ink);}
.bar{height:7px; border-radius:99px; background:#ECEBE5;
  overflow:hidden; margin:9px 0 8px;}
.bar > i{display:block; height:100%; border-radius:99px; background:var(--navy);}
.meter .legend{font-size:.74rem; color:var(--faint); line-height:1.6;}

/* ---- question cards --------------------------------------------------- */
.q-ask{font-family:var(--serif); font-size:1.03rem; font-weight:600;
  margin:.1rem 0 .3rem; line-height:1.45; color:var(--ink);}
.q-hint{font-size:.78rem; color:var(--faint); margin-bottom:.5rem; line-height:1.55;}
.dot{display:inline-block; width:7px; height:7px; border-radius:99px; margin-right:7px;
  vertical-align:middle;}
.dot.done{background:var(--ok);}
.dot.part{background:#C98A0B;}
.dot.open{background:#D9D7CF;}
.ev{font-size:.74rem; color:var(--faint); font-family:ui-monospace,'SF Mono',monospace;
  line-height:1.6;}

/* ---- pills ------------------------------------------------------------ */
.pill{display:inline-block; padding:3px 11px; border-radius:999px; font-size:.71rem;
  font-weight:600; margin:0 6px 6px 0; border:1px solid transparent; letter-spacing:.02em;}
.pill.crit{background:var(--crit-soft); color:var(--crit); border-color:var(--crit-line);}
.pill.warn{background:var(--warn-soft); color:var(--warn); border-color:var(--warn-line);}
.pill.ok  {background:var(--ok-soft);   color:var(--ok);   border-color:var(--ok-line);}
.pill.info{background:var(--info-soft); color:var(--info); border-color:var(--info-line);}

/* ---- the notice: paper ------------------------------------------------ */
.sheet{background:var(--paper); color:var(--paper-ink);
  border:1px solid #E4E2DA; border-left:3px solid var(--brass-mark);
  padding:34px 40px; border-radius:6px;
  font-family:var(--serif); font-size:.94rem; line-height:1.74;
  white-space:pre-wrap;
  box-shadow:0 1px 2px rgba(0,0,0,.04), 0 16px 36px -22px rgba(27,35,51,.35);}
.lh{text-align:center;
  padding-bottom:11px; margin-bottom:19px;}
.lh b{font-size:1.24rem; letter-spacing:.02em;}
.blank{background:#FBEFD8; color:#8A5A06; border-bottom:1px solid #C49A3C;
  padding:0 4px; border-radius:3px;
  font-family:ui-monospace,monospace; font-size:.85em;}

/* ---- rule cards ------------------------------------------------------- */
.rule{background:var(--card); border:1px solid var(--edge); border-radius:13px;
  padding:13px 16px 13px 52px; margin-bottom:9px; position:relative;}
.rule b{color:var(--brass); font-family:var(--serif); font-size:.98rem;}
.rule p{margin:.25rem 0 0; font-size:.83rem; color:var(--dim); line-height:1.62;}
.rule .n{position:absolute; left:15px; top:13px; width:25px; height:25px;
  border-radius:8px; display:flex; align-items:center; justify-content:center;
  background:var(--brass-soft); border:1px solid var(--brass-line);
  color:var(--brass); font-weight:700; font-size:.78rem;
  font-family:var(--sans);}

/* ---- history ---------------------------------------------------------- */
.hist{padding:0; margin:0 0 2px;}
.hist .t{font-size:.72rem; color:var(--faint); font-family:ui-monospace,monospace;}
.hist .s{font-size:.85rem; color:var(--ink); line-height:1.5; margin-top:2px;}

/* ---- inputs ----------------------------------------------------------- */
/* Streamlit draws the box on the root element. The field inside stays bare,
   or every input shows a border inside a border. */
[data-testid="stTextInputRootElement"], [data-testid="stTextAreaRootElement"],
[data-testid="stDateInputField"], [data-testid="stNumberInputContainer"],
[data-testid="stSelectbox"] [role="group"], [data-testid="stMultiSelect"] [role="group"],
div[data-baseweb="select"] > div{
  background:#FFFFFF !important; border:1px solid var(--edge) !important;
  border-radius:10px !important; box-shadow:none !important; overflow:hidden;
}
[data-testid="stTextInputRootElement"]:focus-within, [data-testid="stTextAreaRootElement"]:focus-within,
[data-testid="stDateInputField"]:focus-within, [data-testid="stNumberInputContainer"]:focus-within,
[data-testid="stSelectbox"] [role="group"]:focus-within, [data-testid="stMultiSelect"] [role="group"]:focus-within,
div[data-baseweb="select"] > div:focus-within{
  border-color:var(--navy) !important; box-shadow:0 0 0 3px rgba(31,53,97,.12) !important;
}
.stTextInput input, .stTextArea textarea, .stDateInput input, .stNumberInput input{
  background:transparent !important; border:0 !important; box-shadow:none !important;
  color:var(--ink) !important; border-radius:0 !important; outline:none !important;
}
/* the show-password eye and the number steppers sit inside the box */
[data-testid="stTextInputRootElement"] button, [data-testid="stNumberInputContainer"] button{
  background:transparent !important; border:0 !important;
}
/* browser autofill paints the field blue; keep it white like the rest */
input:-webkit-autofill, input:-webkit-autofill:hover, input:-webkit-autofill:focus{
  -webkit-box-shadow:0 0 0 1000px #FFFFFF inset !important;
  -webkit-text-fill-color:var(--ink) !important; caret-color:var(--ink);
}
.stTextArea textarea::placeholder, .stTextInput input::placeholder{
  color:#9AA1AE !important;
}
[data-testid="stFileUploaderDropzone"]{
  background:var(--card-2) !important;
  border:1.5px dashed var(--edge-2) !important;
  border-radius:12px !important; padding:.55rem .8rem !important; min-height:0;
}
[data-testid="stFileUploaderDropzone"]:hover{
  border-color:var(--navy) !important; background:var(--navy-soft) !important;
}
[data-testid="stFileUploaderDropzone"] button{background:#FFFFFF !important; border:1px solid var(--edge) !important;}
/* file names and other inline code: quiet, not Streamlit's green */
.stMarkdown code{color:var(--ink); background:#EFEEE8; border-radius:5px;
  padding:1px 6px; font-size:.82em;}

/* radios rendered as pills */
.stRadio [role="radiogroup"]{gap:7px; flex-wrap:wrap;}
.stRadio [role="radiogroup"] > label{
  background:#FFFFFF; border:1px solid var(--edge);
  border-radius:999px; padding:5px 14px; margin:0;
  transition:border-color .14s, background .14s;
}
.stRadio [role="radiogroup"] > label:hover{border-color:var(--edge-2);}
.stRadio [role="radiogroup"] > label:has(input:checked){
  background:var(--navy-soft); border-color:var(--navy);
}
.stRadio [role="radiogroup"] > label > div:first-child{display:none;}

/* buttons */
.stButton > button{
  background:#FFFFFF; border:1px solid var(--edge);
  color:var(--ink); border-radius:10px; font-weight:500;
  transition:border-color .14s, background .14s, transform .08s;
}
.stButton > button:hover{border-color:var(--navy); color:var(--navy); background:#FFFFFF;}
.stButton > button:active{transform:translateY(1px);}
.stButton > button[kind="primary"]{
  background:var(--navy); color:#FFFFFF !important; border:1px solid var(--navy);
  font-weight:650; box-shadow:0 6px 18px -8px rgba(31,53,97,.55);
}
.stButton > button[kind="primary"] *{color:#FFFFFF !important;}
.stButton > button[kind="primary"]:hover{background:var(--navy-2); border-color:var(--navy-2);}
.stDownloadButton > button{
  background:#FFFFFF; border:1px solid var(--edge);
  color:var(--ink); border-radius:10px;
}
.stDownloadButton > button:hover{border-color:var(--navy); color:var(--navy);}

/* tabs — Streamlit renders each tab as a div[role=tab], not a button */
.stTabs [role="tablist"]{
  gap:0 16px; border-bottom:1px solid var(--edge); flex-wrap:wrap;
}
.stTabs [role="tab"]{
  background:transparent; border:0; border-bottom:2px solid transparent;
  border-radius:0; padding:6px 1px; margin-bottom:-1px;
  color:var(--dim) !important; font-size:.8rem; white-space:nowrap;
  transition:color .14s, border-color .14s;
}
.stTabs [role="tab"]:hover{color:var(--ink) !important;}
.stTabs [role="tab"][aria-selected="true"]{
  background:transparent !important; color:var(--ink) !important;
  border-bottom-color:var(--navy); font-weight:600;
}
.stTabs [role="tab"] p{font-size:.8rem !important; margin:0;}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"]{display:none;}
.stTabs [role="tabpanel"]{padding-top:14px;}

/* expanders, metrics, tables, alerts */
div[data-testid="stExpander"] details{
  background:var(--card); border:1px solid var(--edge) !important; border-radius:13px;
}
div[data-testid="stExpander"] summary{color:var(--ink); font-size:.86rem;}
div[data-testid="stMetricValue"]{font-family:var(--serif);}
div[data-testid="stDataFrame"], div[data-testid="stDataEditor"]{
  border:1px solid var(--edge); border-radius:12px; overflow:hidden;
}
/* Alerts keep Streamlit's own colours: in light mode the tint is the message. */
div[data-testid="stNotification"], .stAlert{border-radius:12px;}
.stCode, pre{border-radius:12px !important;}
::-webkit-scrollbar{width:10px; height:10px;}
::-webkit-scrollbar-thumb{background:rgba(27,35,51,.18); border-radius:99px;}
::-webkit-scrollbar-track{background:transparent;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------- state ----
def default_case(kind: str) -> dict:
    name, desig = SK.signatory_default()
    c: dict = {"notice_date": dt.date.today().isoformat(),
               "mode": "BY SPEED POST",
               "signatory_name": name, "signatory_desig": desig,
               "authority_confirmed": False, "prior": "No"}
    # These are seeded conveniences, not answers. Without this marker they read
    # as "already filled" and the date you actually picked, or the mode you
    # actually chose, could never overwrite them.
    c["_defaults"] = ["notice_date", "mode", "signatory_name", "signatory_desig", "authority_confirmed"]
    if kind == "recovery":
        c["interest"] = "8"
    if kind == "consumer":
        c["reply_date"] = dt.date.today().isoformat()
        c.update(blk_a=True, blk_b=True, blk_c=True)
    return c


def boot():
    ss = st.session_state
    ss.setdefault("kind", "s138")
    ss.setdefault("case", {})                  # kind -> dict of field values
    ss.setdefault("docs", {})                  # kind -> {digest: Doc}
    ss.setdefault("drafted", {})               # kind -> bool
    ss.setdefault("report", {})                # kind -> analysis report
    ss.setdefault("parsed", {})                # digest -> Doc  (parse-once cache)
    ss.setdefault("tver", {})                  # "kind:table" -> int, bumps the editor's key
    ss.setdefault("history", [])               # drafts produced this session
    ss.setdefault("qfilter", "Everything")
    ss.setdefault("editver", {})            # "kind" -> int, resets the edit boxes
    ss.setdefault("officever", 0)           # bumps the office picker's key
    # --- database mode only -------------------------------------------------
    ss.setdefault("matter_id", {})          # kind -> matters.id once it has a row
    ss.setdefault("saved_sig", {})          # kind -> fingerprint of what the row holds
    ss.setdefault("saved_docs", {})         # kind -> digests already in matter_documents
    ss.setdefault("docbytes", {})           # digest -> (bytes, question id), until stored
    ss.setdefault("hist_files", {})         # notices.id -> its stored text and .docx
    ss.setdefault("view", "console")        # console | admin
    ss.setdefault("filled", {})             # kind -> what the last reading filled, and from where
    ss.setdefault("upver", {})              # kind -> int, empties the uploader after a removal
    ss.setdefault("wgen", {})               # kind -> int, a fresh set of question widgets
    for k in TYPES:
        ss.case.setdefault(k, default_case(k))
        ss.docs.setdefault(k, {})
        ss.drafted.setdefault(k, False)


boot()


def _forget_widgets():
    """Drop the answers the question widgets are holding for one notice type.

    A keyed widget keeps its own value and writes it back into the case on the
    next run, so replacing the case underneath it — Clear, Restore — was undone
    a moment later: the cleared answers came straight back, and a restored
    notice took the date and choices of whatever was on screen before. The
    keys cannot be touched in the run that drew the widgets, so whoever
    replaces a case leaves the type in "_reset_widgets" and this runs first
    thing on the next run, before any widget exists.
    """
    kind = st.session_state.pop("_reset_widgets", None)
    if kind:
        for k in [k for k in st.session_state.keys()
                  if isinstance(k, str) and k.startswith(f"w_{kind}_")]:
            del st.session_state[k]
        # Dropping the keys is not enough in a real browser: a text box drawn
        # again under the same key keeps the text it showed and sends it back
        # on the next click. A cleared case took back the old instructions and
        # answers that way, and a tester's new recovery notice carried another
        # dealer's facts. New keys make the browser draw new, empty boxes.
        gen = st.session_state.setdefault("wgen", {})
        gen[kind] = gen.get(kind, 0) + 1


def wkey(kind: str, name: str) -> str:
    """The key of one question widget, renewed each time its case is replaced."""
    g = st.session_state.get("wgen", {}).get(kind, 0)
    return f"w_{kind}_{name}" + (f"_g{g}" if g else "")


_forget_widgets()


def _apply_pending():
    """Changes asked for by something drawn lower down the last run.

    The notice-type radio and the question filter are drawn near the top of
    the page, and a keyed widget keeps its own value: setting `kind` from a
    button further down (History → Restore, the Generic type switch) was
    simply undone by the radio on the next run, which still held the old
    type. Whoever wants the type or the filter changed leaves it here, and it
    is applied before either widget exists.
    """
    ss = st.session_state
    nk = ss.pop("_kind_next", None)
    if nk in TYPES:
        ss.kind = nk
        ss["kgen"] = ss.get("kgen", 0) + 1       # rebuilt from `kind` when it is drawn
    qf = ss.pop("_qfilter_next", None)
    if qf:
        ss["qfilter"] = qf


_apply_pending()


def _gate():
    """Ask for the shared password before anything else renders.

    APP_PASSWORD existed in config.py but nothing ever read it, so setting it
    had no effect and the console — CEAT's dealer names, addresses and
    balances, and the configured API key — was open to anyone with the link.
    Left unset the gate stays open, which is right for local work, so the
    sidebar says plainly that the deployment is unprotected.
    """
    if DB.enabled():
        return _sign_in()
    if not CFG.APP_PASSWORD:
        return
    if st.session_state.get("_authed"):
        return
    st.markdown("### CEAT Legal")
    st.caption("Notice Drafting Console")
    with st.form("gate"):
        pw = st.text_input("Password", type="password")
        if st.form_submit_button("Open the console", type="primary"):
            # compare_digest: equal-length comparison, so a wrong guess takes
            # the same time as a right one and leaks nothing about the value.
            if hmac.compare_digest(pw or "", CFG.APP_PASSWORD):
                st.session_state["_authed"] = True
                st.rerun()
            else:
                st.error("That password is not right.")
    st.stop()


def _client() -> tuple[str, str]:
    """(user agent, ip) of the browser, where Streamlit can tell us."""
    try:
        ua, ip = st.context.headers.get("User-Agent", ""), st.context.ip_address
    except Exception:
        return "", ""
    return (ua if isinstance(ua, str) else ""), (ip if isinstance(ip, str) else "")


def _sign_in():
    """Database mode: the signed-in account, or the sign-in page and a stop.

    The session is looked up on every run rather than trusted from session
    state, so an account an admin deactivates, or a password an admin resets,
    is out on that person's next click.
    """
    ss = st.session_state
    err = DB.init()
    if err:
        st.markdown("### CEAT Legal")
        st.error("**The database cannot be reached, so nobody can be signed in.**\n\n"
                 f"`{err}`\n\nCheck `DATABASE_URL` in `.env` and that the Postgres server "
                 "is running. To run without a database, remove `DATABASE_URL`.", icon="🔌")
        st.stop()
    AUTH.seed_admin()

    user = AUTH.session_user(ss.get("_token"))
    if user and not user["must_change_password"]:
        return user

    _, mid, _ = st.columns([1, 1.15, 1])
    with mid:
        st.markdown("### CEAT Legal")
        st.caption("Notice Drafting Console")
        if user:                                   # signed in on a temporary password
            st.info("You are signed in with a temporary password. Choose your own to "
                    "continue.", icon="🔑")
            with st.form("first_password"):
                a = st.text_input("New password", type="password")
                b = st.text_input("New password again", type="password")
                if st.form_submit_button("Set my password", type="primary"):
                    if a != b:
                        st.error("The two passwords are not the same.")
                    else:
                        try:
                            AUTH.change_password(user["id"], a, keep_token=ss.get("_token"))
                        except AUTH.AuthError as e:
                            st.error(str(e))
                        else:
                            st.rerun()
            st.button("Sign out", on_click=_sign_out, key="signout_first")
        else:
            with st.form("sign_in"):
                email = st.text_input("Email")
                pw = st.text_input("Password", type="password")
                if st.form_submit_button("Sign in", type="primary"):
                    try:
                        who, token = AUTH.login(email, pw, *_client())
                    except AUTH.AuthError as e:
                        st.error(str(e))
                    else:
                        # A different person in the same browser tab must not
                        # inherit the last one's answers through widget state.
                        if ss.get("_loaded_for") not in (None, who["id"]):
                            for k in list(ss.keys()):
                                del ss[k]
                        ss["_token"] = token
                        st.rerun()
            st.caption("Accounts are created by an admin — ask one if you need access.")
    st.stop()


def _sign_out():
    """A button callback: it runs before the page, so wiping the session here
    cannot collide with a widget that has already been drawn."""
    ss = st.session_state
    AUTH.logout(ss.get("_token"))
    for k in list(ss.keys()):
        del ss[k]


def _go(view: str):
    st.session_state.view = view


def _load_matters(user: dict):
    """Once per sign-in: this person's open matters, back into the session."""
    ss = st.session_state
    if ss.get("_loaded_for") == user["id"]:
        return
    had = STORE.open_matters(user["id"])
    for k in TYPES:
        m = had.get(k)
        ss.case[k] = (m["case_json"] if m and m["case_json"] else default_case(k))
        ss.matter_id[k] = m["id"] if m else None
        ss.docs[k] = STORE.load_documents(m["id"]) if m else {}
        ss.saved_docs[k] = set(ss.docs[k])
        ss.saved_sig[k] = ""
        # The check report is not kept, so a drafted matter comes back as
        # "press the button to re-check it" — the same as restoring from History.
        ss.drafted[k] = False
    ss.report, ss.history = {}, []
    # Open on the type last worked on, not on Section 138 every time: the
    # matter touched most recently is the one the person was in.
    last = max((m for k, m in had.items() if k in TYPES and m.get("updated_at")),
               key=lambda m: m["updated_at"], default=None)
    if last:
        ss.kind = last["notice_type"]
        ss["kgen"] = ss.get("kgen", 0) + 1          # the type list is drawn from `kind`
    ss["_loaded_for"] = user["id"]


def _has_content(kind: str, case: dict, docs: dict) -> bool:
    """Whether there is anything here worth a row: an untouched form is not a matter."""
    def held(c):
        return {k: v for k, v in c.items() if k != "_office" and v not in ("", None, [], {})}
    return bool(docs) or held(case) != held(default_case(kind))


def sync_matter(kind: str | None = None):
    """Write the matter and its attachments back if they have changed. Runs at
    the end of every page run, and before anything that needs the row to exist."""
    if not USER:
        return
    ss = st.session_state
    kind = kind or KIND
    case, docs = ss.case[kind], ss.docs[kind]
    mid = ss.matter_id.get(kind)
    if not mid and not _has_content(kind, case, docs):
        return
    status = "drafted" if ss.drafted.get(kind) else "open"
    sig = _hashlib.sha1((DB.jdump(case) + "|" + status).encode()).hexdigest()
    if not mid or sig != ss.saved_sig.get(kind):
        mid = STORE.save_matter(mid, kind, case, status, USER["id"])
        ss.matter_id[kind], ss.saved_sig[kind] = mid, sig
    saved = ss.saved_docs.setdefault(kind, set())
    for dg, d in docs.items():
        if dg not in saved:
            data, qid = ss.docbytes.pop(dg, (None, None))
            STORE.save_document(mid, d, data, qid, USER["id"])
            saved.add(dg)
    for dg in saved - set(docs):
        STORE.delete_document(mid, dg)
    saved &= set(docs)
    DB.set_actor(USER["id"], USER["email"], mid)


def record_notice(kind: str):
    """Put the notice, as it prints now, in the register. Called when a draft
    passes its checks and again when it is downloaded, so what was taken away
    is what is on record; identical text is stored once."""
    if not USER:
        return
    ss = st.session_state
    R = ss.report.get(kind)
    try:
        sync_matter(kind)
        STORE.save_notice(ss.matter_id.get(kind), kind, ss.case[kind],
                          R["rep"] if R else None, USER["id"])
    except Exception as e:
        ss["_db_error"] = f"{type(e).__name__}: {e}"[:300]


def restore_notice(notice_id: int) -> bool:
    """Pick a notice from the register back up as the working matter of its type."""
    ss = st.session_state
    got = STORE.notice_case(notice_id)
    if not got or got[0] not in TYPES:
        return False
    kind, case, mid = got
    # Reopen the matter it came from if it is this person's; someone else's
    # notice becomes a new matter of their own rather than a shared row.
    own = mid if mid and STORE.matter_owner(mid) == USER["id"] else None
    cur = ss.matter_id.get(kind)
    if cur and cur != own:
        STORE.close_matter(cur)                    # parked, not lost
    ss.kind = kind
    ss["_kind_next"] = kind                      # the type radio follows on the next run
    ss.case[kind] = case
    ss.matter_id[kind] = own
    ss.docs[kind] = STORE.load_documents(own)
    ss.saved_docs[kind] = set(ss.docs[kind])
    ss.saved_sig[kind] = ""
    ss.drafted[kind] = False
    ss.report.pop(kind, None)
    ss.filled.pop(kind, None)
    ss.upver[kind] = ss.upver.get(kind, 0) + 1
    ss["_reset_widgets"] = kind
    return True


def account_box(view: str):
    """Who is signed in, and the way out. Drawn in the sidebar of both views."""
    st.caption(f"Signed in as **{USER['email']}**"
               + ("  ·  admin" if USER["role"] == "admin" else ""))
    if USER["role"] == "admin":
        if view == "admin":
            st.button("← Back to the console", on_click=_go, args=("console",),
                      key="nav_console", **fit("button"))
        else:
            st.button("Manage users", on_click=_go, args=("admin",),
                      key="nav_admin", **fit("button"))
    with st.expander("Change my password"):
        with st.form("my_password", clear_on_submit=True):
            cur = st.text_input("Current password", type="password")
            a = st.text_input("New password", type="password")
            b = st.text_input("New password again", type="password")
            if st.form_submit_button("Change it", **fit("form_submit_button")):
                if a != b:
                    st.error("The two new passwords are not the same.")
                else:
                    try:
                        AUTH.change_password(USER["id"], a, current=cur,
                                             keep_token=st.session_state.get("_token"))
                    except AUTH.AuthError as e:
                        st.error(str(e))
                    else:
                        st.success("Password changed. Other devices have been signed out.")
    st.button("Sign out", on_click=_sign_out, key="signout", **fit("button"))


USER = _gate()                    # the signed-in account in database mode, else None
if USER:
    _load_matters(USER)
    DB.set_actor(USER["id"], USER["email"],
                 st.session_state.matter_id.get(st.session_state.kind))
    if st.session_state.view == "admin" and USER["role"] == "admin":
        with st.sidebar:
            st.markdown("### CEAT Legal")
            st.caption("Notice Drafting Console")
            account_box("admin")
        ADMIN.render(USER)
        st.stop()

KIND = st.session_state.kind
CASE = st.session_state.case[KIND]
DOCS = st.session_state.docs[KIND]
QS = questions(KIND)


def touch():
    """Any edit invalidates the draft — it must be re-checked before it reappears."""
    st.session_state.drafted[KIND] = False


def _key(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()[:16]


def party_of(kind: str, case: dict) -> str:
    v = case.get("client_name") if kind == "consumer" else case.get("noticee_name")
    return str(v or "unnamed party")


def push_history(kind: str, case: dict, rep) -> None:
    if USER:                                       # the register is the history
        record_notice(kind)
        return
    h = st.session_state.history
    snap = copy.deepcopy(case)
    if h and h[0]["kind"] == kind and h[0]["case"] == snap:
        return                                     # same draft, re-checked
    h.insert(0, dict(
        when=dt.datetime.now(),
        kind=kind,
        party=party_of(kind, case),
        subject=DRAFT.build(kind, case)[0],
        case=snap,
        flags=len(rep.flags),
        open_items=list(rep.open_items),
    ))
    del h[20:]


# ------------------------------------------------------------ readiness ----
def readiness():
    """Recomputed rather than cached: the meter must reflect the current edit,
    not the state the script started this run with."""
    crit_keys = set(CRITICAL.get(KIND, []))
    rows = []
    for q in QS:
        # A question that does not apply (the earlier notice's details, when
        # none has gone) is neither shown nor counted as open.
        if not q.applies(CASE):
            continue
        keys = [k for k in q.fills if not k.startswith("_")]
        filled = [k for k in keys if is_filled(CASE, k)]
        state = "done" if keys and len(filled) == len(keys) else ("part" if filled else "open")
        rows.append(dict(q=q, keys=keys, filled=filled,
                         crit=bool(crit_keys & set(keys)), state=state))
    answered = sum(1 for r in rows if r["state"] == "done")
    return rows, answered, int(round(100 * answered / max(len(rows), 1)))


def _row(q) -> dict:
    """One question as readiness() would list it, for a question that has
    only just come to apply in this run."""
    keys = [k for k in q.fills if not k.startswith("_")]
    filled = [k for k in keys if is_filled(CASE, k)]
    return dict(q=q, keys=keys, filled=filled, crit=bool(set(CRITICAL.get(KIND, [])) & set(keys)),
                state="done" if keys and len(filled) == len(keys) else ("part" if filled else "open"))


ROWS, ANSWERED, PCT = readiness()


# -------------------------------------------------------------- sidebar ----
with st.sidebar:
    st.markdown("### CEAT Legal")
    st.caption("Notice Drafting Console")

    approved = [k for k, v in TYPES.items() if v["tier"] == "approved"]
    nonstd = [k for k, v in TYPES.items() if v["tier"] == "ns"]
    # The free-form tier was left out of this list, so the Generic type — fully
    # built, with its own schema, validation and reference file — could not be
    # selected at all. Anything not in the two named tiers now lands here
    # rather than disappearing.
    free = [k for k, v in TYPES.items() if v["tier"] not in ("approved", "ns")]
    order = approved + nonstd + free
    _dot = {"approved": "🟢 ", "ns": "🟡 "}
    choice = st.radio("Notice type", order, index=order.index(KIND) if KIND in order else 0,
                      format_func=lambda k: _dot.get(TYPES[k]["tier"], "⚪ ") + TYPES[k]["name"],
                      # A new key whenever code changes the type: the browser keeps a
                      # redrawn radio's old choice and sends it back on the next
                      # click, which put a restored case straight back on the
                      # previous type.
                      key=f"kind_radio_{st.session_state.get('kgen', 0)}",
                      label_visibility="collapsed")
    if choice != KIND:
        st.session_state.kind = choice
        st.rerun()
    st.caption("🟢 approved — CEAT samples  ·  🟡 non-standard — no sample yet  ·  "
               "⚪ free-form — full legal review")
    if USER:
        st.divider()
        account_box("console")
    elif not CFG.APP_PASSWORD:
        st.warning("**Open to anyone with the link.** Set `APP_PASSWORD` in the app's "
                   "settings to require a password — this console holds dealer names, "
                   "addresses and balances, and spends the configured API key.", icon="🔓")

    # ---------------------------------------------------------- offices ----
    st.divider()
    st.markdown("**Issuing office**")
    _store = OFF.load()
    _ids = [o["id"] for o in _store["offices"]]
    _by_id = {o["id"]: o for o in _store["offices"]}
    _cur = CASE.get("_office")
    if not isinstance(_cur, str) or _cur not in _by_id:
        _cur = _store["default_id"] if _store["default_id"] in _by_id else _ids[0]

    _pick = st.selectbox(
        "Letterhead and registered office", _ids, index=_ids.index(_cur),
        format_func=lambda i: _by_id[i]["label"]
        + ("  ·  default" if i == _store["default_id"] else ""),
        key=f"office_pick_{KIND}_{st.session_state.officever}",
        label_visibility="collapsed",
        help="The address this notice is issued from. It sets the letterhead and the "
             "“Registered Office at …” wording in the body.")
    if _pick != CASE.get("_office"):
        CASE["_office"] = _pick
        touch()

    _sel = _by_id[_pick]
    st.caption(_sel["name"] + " · " + " ".join(_sel["address"].split())[:72]
               + ("…" if len(_sel["address"]) > 72 else ""))

    with st.expander("Add or edit an office"):
        _opts = ["+ New office"] + _ids
        _edit_id = st.selectbox("Which one", _opts, index=0, key=f"office_edit_pick_{st.session_state.officever}",
                                format_func=lambda i: i if i == "+ New office"
                                else _by_id[i]["label"])
        _new = _edit_id == "+ New office"
        _rec = {} if _new else _by_id[_edit_id]
        # The form's keys carry the selected id, so switching the dropdown
        # rebuilds the boxes instead of leaving another office's text in them.
        _fk = "new" if _new else _edit_id

        with st.form(f"office_form_{_fk}", clear_on_submit=_new):
            f_label = st.text_input("Name this office", _rec.get("label", ""),
                                    placeholder="Branch Office — Nagpur")
            f_name = st.text_input("Entity name on the letterhead",
                                   _rec.get("name", "") or _sel["name"],
                                   placeholder="CEAT Limited")
            f_addr = st.text_area("Address — one line per line of the letterhead",
                                  _rec.get("address", ""), height=96,
                                  placeholder="2nd Floor, Shriram Tower,\n"
                                              "Sitabuldi, Nagpur – 440012, India")
            f_meta = st.text_input("Line under the address — telephone, CIN, website",
                                   _rec.get("meta", ""),
                                   placeholder="Tel: …   |   CIN: …   |   www.ceat.com")
            f_reg = st.text_input(
                "“Registered Office at …” wording (optional)", _rec.get("reg_office", ""),
                help="Used mid-sentence in the body. Left blank, it is built from the "
                     "address above. Set it where the notice must name the registered "
                     "office even though the letterhead shows a branch.")
            f_def = st.checkbox("Make this the default for new matters",
                                value=(not _new and _edit_id == _store["default_id"]))

            # Stacked, not side by side: the sidebar is too narrow for two
            # buttons and the second one gets clipped to a sliver.
            saved = st.form_submit_button("Save office", **fit("form_submit_button"),
                                          type="primary")
            deleted = st.form_submit_button("Delete this office", **fit("form_submit_button"),
                                            disabled=_new or len(_ids) <= 1)

        if saved:
            if not (f_name.strip() or f_addr.strip()):
                st.warning("An office needs at least a name or an address.")
            else:
                rec = dict(id="" if _new else _edit_id, label=f_label, name=f_name,
                           address=f_addr, meta=f_meta, reg_office=f_reg)
                if not _new:
                    rec["_was"] = _edit_id
                _after = OFF.upsert(rec, make_default=f_def)
                if _new:
                    # You added it because you want to use it — so select it for
                    # the matter in hand rather than making them pick it again.
                    _added = [o for o in _after["offices"] if o["id"] not in _by_id]
                    if _added:
                        CASE["_office"] = _added[0]["id"]
                        st.session_state.officever += 1
                        touch()
                if OFF.LAST_SAVE_ERROR and USER:
                    st.warning("Not saved — the office list could not be written to the "
                               f"database ({OFF.LAST_SAVE_ERROR}).")
                elif OFF.LAST_SAVE_ERROR:
                    st.warning("Saved for this session only — the office list could not be "
                               f"written to disk ({OFF.LAST_SAVE_ERROR}). Set `OFFICES_JSON` "
                               "to a writable path to keep it across restarts.")
                st.rerun()

        if deleted and not _new:
            OFF.remove(_edit_id)
            if CASE.get("_office") == _edit_id:
                CASE.pop("_office", None)
            st.session_state.officever += 1
            st.rerun()

        st.caption("Offices are shared across every notice type and saved on the server. "
                   "The one picked above is what this notice carries.")

    st.divider()
    S = MODELS.status()
    if not S["key"]:
        st.warning("No model configured — deterministic reading only", icon="⚠️")
        st.caption(f"`LLM_PROVIDER` is {S['provider']}. Set "
                   + ", ".join(f"`{m}`" for m in S["missing"])
                   + " in `.env` (beside `app.py`) to have documents reasoned over, "
                     "including cheque photos and scans.")
    elif not S["reachable"]:
        st.error(f"{S['provider']} key set, but the model list could not be fetched", icon="🔌")
        st.caption(f"`{S['error'] or 'no detail'}` — falling back to the configured IDs. "
                   "Analysis will still try; documents are read deterministically either way.")
        st.caption(f"Running: `{S.get('versions', '')}`")
    else:
        st.success(f"{S['provider']} connected", icon="✅")
        _what = "deployment" if S["azure"] else "model"
        st.caption(f"text {_what} · `{S['text']}`  \nvision {_what} · `{S['vision']}` · "
                   f"up to {S['images']} images")
        if "fell back" in S["text_why"] or "fell back" in S["vision_why"]:
            st.caption("⚠️ A model named in `.env` is not available on this account; "
                       "the best available one is being used instead.")
    if st.button("Re-check models", **fit("button"), key="recheck"):
        MODELS.available(force=True)
        st.rerun()

    st.divider()
    if st.button("Clear this case", **fit("button"), key="clear"):
        if USER:
            STORE.close_matter(st.session_state.matter_id.get(KIND))
            st.session_state.matter_id[KIND] = None
            st.session_state.saved_docs[KIND] = set()
            st.session_state.saved_sig[KIND] = ""
        st.session_state.case[KIND] = default_case(KIND)
        st.session_state.docs[KIND] = {}
        st.session_state.drafted[KIND] = False
        st.session_state.report.pop(KIND, None)
        st.session_state.filled.pop(KIND, None)
        # The uploader still holds the files it was given, and would hand them
        # straight back on the next run; a new key gives an empty one.
        st.session_state.upver[KIND] = st.session_state.upver.get(KIND, 0) + 1
        st.session_state["_reset_widgets"] = KIND
        st.rerun()
    if USER:
        st.caption("This matter is saved as you work and is here when you sign in again. "
                   "Clearing closes it and starts a new one — notices already drafted stay "
                   "in History.")
    else:
        st.caption("Case details stay in this session only. Clear it when the matter is done — "
                   "notices carry personal data.")


# ------------------------------------------------------------- widgets ----
# How stored values are shown. The case holds whatever the reader or the model
# produced — a date may be ISO, DD.MM.YYYY or a phrase like "on receipt of this
# notice"; a yes/no may be a Python bool or the word. Nothing below may assume
# the tidy form: a stray phrase in a date field used to take the whole page down.
_ISO = _re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_KEYS = {"confirm_by", "discount_by", "cnd_first_noticed"}
_AMOUNT_KEYS = {"amount", "dues", "principal", "tax", "part_paid", "deposit_held", "discount_amt"}
_MONEY = _re.compile(r"^\s*(?:INR|Rs\.?|₹)?\s*[\d,]+(?:\.\d+)?\s*(?:/-)?\s*$", _re.I)
_YES = {"true", "yes", "y", "1", "confirmed", "authorised", "authorized"}


def _as_date(v) -> dt.date | None:
    """A stored value as a date, or None when it is not one. Never raises."""
    try:
        return parse_date(v)
    except Exception:
        return None


def _truthy(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v or "").strip().lower() in _YES


def _dmy(text: str) -> str:
    """Every ISO date inside a piece of text, as DD.MM.YYYY."""
    return _ISO.sub(lambda m: f"{m[3]}.{m[2]}.{m[1]}", str(text))


def _is_date_key(k: str) -> bool:
    return k.endswith("_date") or k in _DATE_KEYS


def _show(k: str, v) -> str:
    """One field's value as a person should read it: Yes/No rather than
    True/False, dates as DD.MM.YYYY, amounts as INR in Indian grouping."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, list):
        return f"{len(v)} row{'' if len(v) == 1 else 's'}"
    if isinstance(v, dict):
        return "; ".join(f"{a}: {_show(a, b)}" for a, b in v.items())
    s = str(v).strip()
    if s.lower() in ("true", "false"):
        return "Yes" if s.lower() == "true" else "No"
    if _is_date_key(k):
        d = _as_date(s)
        if d:
            return d.strftime("%d.%m.%Y")
    if k in _AMOUNT_KEYS and _MONEY.match(s) and to_float(s) is not None:
        return "INR " + fmt_amount(s)
    return _dmy(s)


def _table_preview(v) -> str:
    """A table field in one line: its first column, row by row."""
    if not isinstance(v, list):
        return _show("", v)
    heads = []
    for r in v[:4]:
        if isinstance(r, dict):
            first = next((str(x).strip() for x in r.values() if str(x or "").strip()), "")
            heads.append(_dmy(first))
    more = f" and {len(v) - 4} more" if len(v) > 4 else ""
    return f"{_show('', v)}" + (f" ({', '.join(h for h in heads if h)}{more})" if heads else "")


def _short(s: str, n: int = 90) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _visible_in(box: str, k: str, v) -> bool:
    """Whether the value is already readable in what was typed in the box."""
    flat = " ".join(str(box or "").lower().split())
    if not flat:
        return False
    if isinstance(v, (bool, list, dict)):
        return False
    s = " ".join(str(v).lower().split())
    forms = {s, fmt_date(v).lower() if _as_date(v) else "",
             fmt_amount(v) if k in _AMOUNT_KEYS and _MONEY.match(str(v)) else ""}
    return any(f and f in flat for f in forms)


def _soft(k: str) -> bool:
    """A seeded default (today's date, the house-style signatory) — not an answer."""
    return k in (CASE.get("_defaults") or [])


def _unsoft(k: str):
    if _soft(k):
        CASE["_defaults"] = [x for x in CASE.get("_defaults", []) if x != k]


# ------------------------------------------------------------ documents ----
_UPLOAD_TYPES = list(getattr(EXTRACT, "UPLOAD_EXT", None)
                     or ["csv", "xlsx", "xls", "xlsm", "pdf", "docx", "txt",
                         "jpg", "jpeg", "png", "webp"])


def _read_file(name: str, data: bytes) -> list:
    """The file, plus anything that travelled inside it (an Outlook message's
    attachments), each as a Doc. Parsed once per file and cached."""
    k = _key(data)
    got = st.session_state.parsed.get(k)
    if got is None:
        many = getattr(EXTRACT, "extract_many", None)
        got = many(name, data) if many else [extract(name, data)]
        st.session_state.parsed[k] = got
    return got if isinstance(got, list) else [got]


def take_uploads(files):
    for f in files or []:
        if f.size > MAX_UPLOAD_MB * 1024 * 1024:
            st.error(f"{f.name} is over {MAX_UPLOAD_MB} MB.")
            continue
        data = f.getvalue()
        docs = _read_file(f.name, data)
        inner = {_key(b): b for _, b in (getattr(docs[0], "attachments", None) or []) if b}
        for doc in docs:
            if doc.digest in DOCS:
                continue
            DOCS[doc.digest] = doc
            if USER:                               # the file itself, until it is stored
                st.session_state.docbytes[doc.digest] = (
                    data if doc is docs[0] else inner.get(doc.digest), None)
            touch()


def _drop_doc(dg: str):
    DOCS.pop(dg, None)
    st.session_state.upver[KIND] = st.session_state.upver.get(KIND, 0) + 1
    touch()


def documents_box():
    """One place, at the top, for everything the notice relies on."""
    ss = st.session_state
    with st.container(border=True, key=f"glass_docs_{KIND}"):
        st.markdown('<div class="q-ask">Documents</div>', unsafe_allow_html=True)
        need = DETECT.USUAL_DOCS.get(KIND) or []
        if need:
            st.markdown('<div class="q-hint">Usually needed for this notice: '
                        + _h.escape(" · ".join(need)) + '.</div>', unsafe_allow_html=True)
        up = st.file_uploader(
            "Attach the documents", type=_UPLOAD_TYPES, accept_multiple_files=True,
            key=f"up_{KIND}_all_{ss.upver.get(KIND, 0)}", label_visibility="collapsed",
            help="Excel · CSV · PDF · Word · Outlook mail · JPG · PNG. Attach everything at once — "
                 "they are read together, not one at a time.")
        take_uploads(up)

        for dg, d in list(DOCS.items()):
            c1, c2 = st.columns([9, 1], vertical_alignment="center")
            icon = {"tables": "📊", "text": "📄", "image": "🖼️", "error": "⚠️"}.get(d.kind, "📄")
            c1.markdown(f"{icon} `{d.name}`" + (f" — {d.note}" if d.note else ""))
            c2.button("✕", key=f"rm_{KIND}_{dg}", on_click=_drop_doc, args=(dg,),
                      help=f"Remove {d.name}")
        if DOCS:
            st.caption("Every file listed is carried into the annexure list.")

        read = st.button("Read the documents and fill in the questions",
                         key=f"prefill_{KIND}", disabled=not DOCS, **fit("button"))
        st.caption("Fills only the questions you have not answered — nothing you typed is "
                   "replaced — then shows you just what is still open. Nothing is drafted yet."
                   if DOCS else "Attach the documents first; the questions below are filled "
                                "from them.")

        F = ss.filled.get(KIND)
        if F:
            fresh = ss.get("_fresh_fill") == KIND
            n = len(F["applied"])
            head = (f"Filled from the documents — {n} field{'' if n == 1 else 's'}" if n
                    else "Read the documents — nothing new to fill in")
            with st.expander(head, expanded=fresh):
                for k in F["applied"]:
                    src = _dmy(F["evidence"].get(k) or "from the attachments")
                    st.markdown(f"**{_h.escape(label(k))}** "
                                f"<span class='ev'>← {_h.escape(_short(src, 120))}</span>",
                                unsafe_allow_html=True)
                for note in F.get("notes") or []:
                    st.caption(_dmy(note))
    return read


# ------------------------------------------------------- the questions ----
DESIGS = list(dict.fromkeys(x for x in (SK.signatory_default()[1], "Sr. Manager – Legal",
                                         "Authorised Signatory") if x))
OTHER = "Other…"


def ask_signatory(wk: str):
    """Name, designation as a pick-list, and authority as a real yes/no."""
    name_was = str(CASE.get("signatory_name") or "")
    name = st.text_input("Name", value=name_was, key=f"{wk}_name",
                         placeholder="e.g. Meena Marar")
    if name != name_was:
        CASE["signatory_name"] = name
        _unsoft("signatory_name")
        touch()

    cur = str(CASE.get("signatory_desig") or "")
    opts = DESIGS + [OTHER]
    idx = opts.index(cur) if cur in DESIGS else (len(opts) - 1 if cur else None)
    pick = st.radio("Designation", opts, index=idx, key=f"{wk}_desig", horizontal=True)
    if pick == OTHER:
        new = st.text_input("Designation", value="" if cur in DESIGS else cur,
                            key=f"{wk}_desig_other", label_visibility="collapsed",
                            placeholder="Type the designation, e.g. Head – Legal")
    else:
        new = pick or ""
    if pick is not None and new != cur:
        CASE["signatory_desig"] = new
        _unsoft("signatory_desig")
        touch()

    v = CASE.get("authority_confirmed")
    if v is not None and not isinstance(v, bool):
        CASE["authority_confirmed"] = _truthy(v)       # "Yes", "true" → a real yes/no
    ok = _truthy(v)
    # the name as it will print: "Sameer Khan", not "Sameer Khan, Senior Manager –
    # Legal. Authority confirmed. is currently authorised…"
    shown = DRAFT.sig_name({**CASE, "signatory_name": name}) or name.strip()
    got = st.checkbox(f"Yes — {shown or 'the signatory'} is currently authorised to sign "
                      "this type of notice", value=ok, key=f"{wk}_auth")
    if got != ok:
        CASE["authority_confirmed"] = got
        _unsoft("authority_confirmed")       # ticked or unticked by hand: an answer now
        touch()


def ask(row):
    q, state = row["q"], row["state"]
    st.markdown(f'<div class="q-ask"><span class="dot {state}"></span>{_h.escape(q.ask)}</div>',
                unsafe_allow_html=True)
    if q.hint:
        st.markdown(f'<div class="q-hint">{_h.escape(q.hint)}</div>', unsafe_allow_html=True)

    wk = wkey(KIND, q.id)
    f0 = q.fills[0]

    if q.id == "sig" and set(q.fills) >= {"signatory_name", "signatory_desig",
                                           "authority_confirmed"}:
        ask_signatory(wk)

    elif q.kind in ("choice", "chips"):
        vals = [o[0] for o in q.options]
        cur = CASE.get(f0)
        cur_s = None if cur in (None, "") else str(cur)
        idx = vals.index(cur_s) if cur_s in vals else None
        # Analysis may have supplied this after the widget first rendered empty.
        # Seeding the key *before* the widget is built is the one safe moment.
        if cur_s in vals and st.session_state.get(wk) is None:
            st.session_state[wk] = cur_s
            idx = None
        picked = st.radio("Answer", vals, index=idx, key=wk, horizontal=True,
                          format_func=lambda v: next((o[1] for o in q.options if o[0] == v), v),
                          label_visibility="collapsed")
        # An unselected radio reports None. Writing that back would erase a value
        # analysis had just supplied, and silently un-draft the notice.
        if picked is not None and picked != cur_s:
            CASE[f0] = picked
            _unsoft(f0)                   # a choice made is an answer, not a default
            touch()

    elif q.kind == "period":
        # A deadline is a number and a unit, so that is all this takes: typed
        # text here once printed "within Within 15 days of receipt of the
        # notice from the date of receipt of this notice".
        cur = CASE.get(f0)
        canon = NORM.period(cur) if cur not in (None, "") else None
        m = _re.match(r"^(\d+) \([^)]*\) (.+)$", canon or "")
        n0 = int(m.group(1)) if m else None
        u0 = (m.group(2) if m else "days").rstrip("s") + "s"
        units = list(NORM.PERIOD_UNITS)
        c1, c2 = st.columns([1, 2])
        n = c1.number_input("Number", min_value=1, max_value=365, step=1, value=n0,
                            key=f"{wk}_n", label_visibility="collapsed", placeholder="e.g. 15")
        u = c2.radio("Unit", units, index=units.index(u0) if u0 in units else 0, key=f"{wk}_u",
                     horizontal=True, label_visibility="collapsed")
        if cur not in (None, "") and not canon:
            st.markdown(f"<div class='ev'>Read as “{_h.escape(_short(str(cur)))}” — that is not a "
                        "number and a unit, so it will not be used. Enter the period.</div>",
                        unsafe_allow_html=True)
        new = NORM.period(f"{int(n)} {u}") if n else None
        if new and new != cur:
            CASE[f0] = new
            _unsoft(f0)
            touch()

    elif q.kind == "date":
        cur = CASE.get(f0)
        d = _as_date(cur)
        got = st.date_input("Date", value=d, key=wk, format="DD.MM.YYYY",
                            label_visibility="collapsed")
        if cur not in (None, "") and d is None:
            # Text where a date belongs — the reader copied "on receipt of this
            # notice" into the effective date. It is kept, and shown, but the
            # widget stays empty until a date is picked.
            st.markdown(f"<div class='ev'>Read from the documents: “{_h.escape(_short(cur))}” — "
                        f"pick a date or leave blank</div>", unsafe_allow_html=True)
        # Compared as dates, not strings: a stored 11.12.2026 is the same day
        # as the widget's 2026-12-11, and rewriting it would un-draft the notice.
        if isinstance(got, dt.date) and got != d:
            CASE[f0] = got.isoformat()
            _unsoft(f0)
            touch()

    elif q.kind == "table":
        import pandas as pd
        cols = TABLE_COLS[q.table]
        names = [c[0] for c in cols]
        held = clean_rows(CASE.get(q.table) if isinstance(CASE.get(q.table), list) else [], names)
        for r in held:                             # one date format on screen
            for c in names:
                if c in DATE_COLS or c == "due":
                    r[c] = _dmy(r[c])
        held = [r for r in held if any(str(x).strip() for x in r.values())]
        df = pd.DataFrame(held or [{c: "" for c in names}]).reindex(columns=names, fill_value="")
        # When analysis replaces the rows, the editor must be rebuilt rather than
        # replay its old edits onto different data.
        wk = f"{wk}_v{st.session_state.tver.get(f'{KIND}:{q.table}', 0)}"
        edited = st.data_editor(df, key=wk, num_rows="dynamic",
                                **fit("data_editor"), hide_index=True,
                                column_config={c[0]: st.column_config.TextColumn(c[1])
                                               for c in cols})
        new = [{c: ("" if r.get(c) is None else str(r.get(c))) for c in names}
               for r in edited.fillna("").to_dict("records")]
        new = [r for r in new if any(v.strip() for v in r.values())]
        # Only a real edit is written back: the rows as shown are tidied for
        # reading, and writing that tidying back would un-draft the notice.
        if new != held:
            CASE[q.table] = new
            touch()

    elif q.kind == "text":
        cur = CASE.get(f0)
        shown = "" if cur is None else (cur if isinstance(cur, str) else _show(f0, cur))
        got = st.text_input("Answer", value=shown, key=wk, placeholder=q.ph,
                            label_visibility="collapsed")
        if got != shown:
            CASE[f0] = got
            touch()

    else:
        raw_key = f"_raw_{q.id}"
        single = len(q.fills) == 1 and f0 not in TABLE_COLS
        shown = str(CASE.get(raw_key) or "")
        # A one-answer box shows the answer itself, wherever it came from, so a
        # value read from a document is in the box rather than echoed under it.
        if single and not shown.strip() and is_filled(CASE, f0):
            v = CASE[f0]
            shown = v if isinstance(v, str) else _show(f0, v)
        got = st.text_area("Answer", value=shown, key=wk, height=q.rows * 34,
                           placeholder=q.ph, label_visibility="collapsed")
        if got != shown:
            CASE[raw_key] = got
            # A single-fill box writes straight through — unless the field is a
            # table, in which case the text is only raw material for analysis.
            if single:
                CASE[f0] = got
            touch()

        if not single:
            # Answers this question holds that the box does not show — said
            # once, plainly. Seeded defaults (today's date, the house-style
            # signatory) are not news and are left out.
            read_keys = set(CASE.get("_from_docs") or [])
            bits: dict[bool, list[str]] = {True: [], False: []}
            for k in row["keys"]:
                if not is_filled(CASE, k) or _soft(k):
                    continue
                v = CASE[k]
                if _visible_in(got, k, v):
                    continue
                s = _table_preview(v) if isinstance(v, list) else _show(k, v)
                bits[k in read_keys].append(f"{label(k)}: {_short(s, 80)}")
            for from_docs, head in ((True, "Read from the documents"), (False, "Already filled in")):
                if bits[from_docs]:
                    st.markdown(f"<div class='ev'>{head}: "
                                f"{_h.escape(' · '.join(bits[from_docs]))}</div>",
                                unsafe_allow_html=True)


def narrative_box():
    """Optional: what the documents do not show. Read with them, by either button."""
    with st.container(border=True, key=f"glass_story_{KIND}"):
        st.markdown('<div class="q-ask">Instructions or facts the documents don\'t show '
                    '<span style="font-weight:400;color:var(--faint);font-size:.85rem">'
                    '— optional</span></div>', unsafe_allow_html=True)
        st.markdown('<div class="q-hint">Anything the console should know that is not in the '
                    'attachments — background, what to demand, how to treat a point. It is read '
                    'together with the documents, and the questions above are filled from it.'
                    '</div>', unsafe_allow_html=True)
        was = str(CASE.get("_narrative") or "")
        story = st.text_area("Instructions", value=was, key=wkey(KIND, "narrative"), height=120,
                             label_visibility="collapsed",
                             placeholder="e.g. The dealer has asked for 30 days to pay. Demand only "
                                         "the balance after the INR 50,000 received on "
                                         "25.06.2026, and do not mention the earlier notice.")
        if story != was:
            CASE["_narrative"] = story
            touch()


# ------------------------------------------------------------ reading ----
def read_into_case(kind: str) -> dict:
    """Read everything attached and typed for `kind`, and put what was found
    into the questions still open.

    Shared by both buttons. Never overwrites an answer the person gave; only a
    seeded default (today's date, the house-style signatory) may be replaced.
    """
    ss = st.session_state
    case, docs = ss.case[kind], ss.docs[kind]
    found = analyse(kind, case, list(docs.values()))
    applied, evidence = [], {}
    if docs and "_clauses" not in (found.values or {}):
        # Papers are attached and none has numbered clauses: the agreement
        # was taken off or replaced, so its clauses go too. With no papers at
        # all (a matter restored without them) the last reading stands.
        case.pop("_clauses", None)
    for k, v in (found.values or {}).items():
        if k == "_clauses":
            # The attached agreement's numbered clauses: read from the papers
            # each time, never typed, so always the latest reading.
            case["_clauses"] = v
            continue
        if k == "_completed":
            # Facts in the papers that an earlier reading left out: added to an
            # answer the papers supplied, once, and never over a typed one.
            for f_, got_ in v.items():
                now_ = str(case.get(f_) or "").strip()
                if now_ and now_ == got_["before"]:
                    case[f_] = got_["text"]
                    applied.append(f_)
                    evidence[f_] = found.evidence.get(f_, "")
                if not now_ or now_ in (got_["before"], got_["text"].strip()):
                    case["_completed"] = sorted(set(case.get("_completed") or []) | set(got_["done"]))
            continue
        if k not in LABELS and k not in TABLE_COLS:
            continue
        soft = k in (case.get("_defaults") or [])
        # A value that only came from a document gives way to what the person
        # has since typed into the question box themselves.
        typed_now = any(t in str(found.evidence.get(k) or "") for t in ("what you typed",))
        from_doc = k in (case.get("_from_docs") or [])
        if is_filled(case, k) and not soft and not (from_doc and typed_now):
            continue                          # never overwrite the user
        if v in (None, "", [], {}):
            continue
        if from_doc and typed_now:
            case["_from_docs"] = [x for x in case.get("_from_docs", []) if x != k]
        if k == "authority_confirmed":
            v = _truthy(v)
        case[k] = v
        if soft:
            case["_defaults"] = [x for x in case.get("_defaults", []) if x != k]
        applied.append(k)
        evidence[k] = found.evidence.get(k, "")
        if k in TABLE_COLS:
            tk = f"{kind}:{k}"
            ss.tver[tk] = ss.tver.get(tk, 0) + 1
    if applied:
        # Remembered with the matter, so the questions can say which answers
        # the documents supplied — and not claim it for what was only typed.
        typed = ("what you typed", "the account you gave")
        docs_gave = {k for k in applied if not any(t in str(evidence.get(k) or "") for t in typed)}
        case["_from_docs"] = sorted(set(case.get("_from_docs") or []) | docs_gave)
        # The notes box is drawn below this point, so a note typed just before
        # the button was pressed is taken now, before the widgets are rebuilt.
        nk = wkey(kind, "notes")
        if isinstance(ss.get(nk), str):
            case["_notes"] = ss[nk]
    ss.filled[kind] = dict(applied=applied, evidence=evidence, notes=list(found.notes or []),
                           used_model=found.used_model)
    if applied:
        # Every question widget still holds what it showed before the reading;
        # left alone, it would write that straight back over what was just
        # found. They are rebuilt from the case on the next run.
        ss["_reset_widgets"] = kind
    return ss.filled[kind]


# ------------------------------------------------------ type detection ----
_CARRY = ["noticee_type", "noticee_name", "noticee_address", "firm_name", "directors",
          "attn_name", "attn_desig", "email", "dealer_code", "jurisdiction",
          "prior", "prior_date", "prior_ref", "current_instrument", "mode",
          "signatory_name", "signatory_desig", "authority_confirmed", "notice_date",
          "extra_notes", "_raw_addr", "_raw_prior", "_raw_prior_det", "_raw_extra"]


def _generic_text(case: dict, docs: dict) -> list[str]:
    out = [str(case.get(k) or "") for k in ("gen_title", "gen_subject", "gen_facts",
                                            "gen_demand", "gen_consequences", "_narrative")]
    out += [str(v or "") for k, v in case.items() if str(k).startswith("_raw_")]
    for d in docs.values():
        out.append(str(getattr(d, "name", "") or ""))
        out.append(str(getattr(d, "text", "") or "")[:20000])
    return out


def _switch_kind(src: str, dst: str):
    """A button callback: carry the common details from `src` to `dst` and go
    there. Runs before the page, so the type radio can still be moved."""
    ss = st.session_state
    a, b = ss.case[src], ss.case[dst]
    a_soft, b_soft = set(a.get("_defaults") or []), set(b.get("_defaults") or [])
    wanted = {k for q in questions(dst) for k in q.fills} | {f"_raw_{q.id}" for q in questions(dst)}
    for k in _CARRY:
        v = a.get(k)
        if k == "authority_confirmed":
            # False is the unanswered (seeded) state, not an answer to keep; a
            # yes is always someone's answer.
            if k in wanted and _truthy(v):
                b[k] = True
                b_soft.discard(k)
            continue
        if k not in wanted or k in a_soft or v in (None, "", [], {}):
            continue
        if is_filled(b, k) and k not in b_soft:
            continue                                # never overwrite what is there
        b[k] = copy.deepcopy(v)
        b_soft.discard(k)
        if k in (a.get("_from_docs") or []):
            b["_from_docs"] = sorted(set(b.get("_from_docs") or []) | {k})
    b["_defaults"] = [x for x in (b.get("_defaults") or []) if x in b_soft]
    if a.get("_office") and not b.get("_office"):
        b["_office"] = a["_office"]
    # What was typed as the facts of a generic notice is the matter in the
    # person's own words: it goes in as instructions, and the target type's
    # questions are filled from it when the documents are read.
    told = "\n\n".join(str(a.get(k) or "").strip() for k in
                       ("_narrative", "gen_facts", "gen_demand", "gen_consequences")
                       if str(a.get(k) or "").strip())
    if told and not str(b.get("_narrative") or "").strip():
        b["_narrative"] = told
    for dg, d in ss.docs[src].items():
        if dg not in ss.docs[dst]:
            ss.docs[dst][dg] = d
            if DB.enabled() and getattr(d, "b64", ""):
                import base64
                ss.docbytes.setdefault(dg, (base64.b64decode(d.b64), None))
    ss.drafted[dst] = False
    ss.report.pop(dst, None)
    ss.kind = dst
    ss["kgen"] = ss.get("kgen", 0) + 1
    ss["_reset_widgets"] = dst
    ss["_switched_from"] = src


def _dismiss_suggestion(kind: str):
    st.session_state.case["generic"]["_detect_dismissed"] = kind


def detection_banner(slot):
    """On the Generic type: say so when the matter plainly is another type."""
    if KIND != "generic":
        return
    sug = DETECT.suggest_type(_generic_text(CASE, DOCS))
    if not sug or sug.kind not in TYPES or CASE.get("_detect_dismissed") == sug.kind:
        return
    name = TYPES[sug.kind]["name"]
    with slot.container(border=True, key="glass_detect"):
        st.markdown(f"<div class='q-ask'>This reads like a {_h.escape(name)}</div>"
                    f"<div class='q-hint'>It mentions “{_h.escape(sug.why)}”. That type has "
                    "CEAT's own structure and checks; a generic draft only lays out what you "
                    "type. Switching carries the noticee, address, signatory, dates, your facts "
                    "and the attachments across.</div>", unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        c1.button(f"Switch to {name}", key=f"switch_{sug.kind}", type="primary",
                  on_click=_switch_kind, args=("generic", sug.kind), **fit("button"))
        c2.button("Keep it as a generic draft", key=f"keep_generic_{sug.kind}",
                  on_click=_dismiss_suggestion, args=(sug.kind,), **fit("button"))


def sheet_html(text: str, case: dict | None = None) -> str:
    # The preview must show the head the document will actually carry, so it
    # reads the case's chosen office rather than the house-style constant.
    lh = DRAFT.head_for(case if isinstance(case, dict) else {})
    body = (text.split(lh["meta"], 1)[-1]).strip()
    shown = _re.sub(r"\[●([^\]]*)\]", r"<span class='blank'>[●\1]</span>", _h.escape(body))
    return (f"<div class='sheet'><div class='lh'><b>{lh['name']}</b><br>"
            f"<span style='font-size:.8rem'>{lh['address'].replace(chr(10), '<br>')}</span><br>"
            f"<span style='font-size:.72rem;font-family:ui-monospace,monospace'>{lh['meta']}</span>"
            f"</div>{shown}</div>")


# ---------------------------------------------------------------- hero ----
# Filled in after the question column has run, so the meter shows the edit the
# user just made rather than the state this run started with.
HERO = st.empty()


def paint_hero(rows, answered, pct, crit_open):
    tier = TYPES[KIND]["tier"]
    ref = SK.notice_ref(KIND)
    legend = (f"{len(crit_open)} still needed before it can be drafted"
              if crit_open else "nothing essential outstanding")
    HERO.markdown(
        f"""<div class="hero">
          <div>
            <span class="tier {'ok' if tier == 'approved' else 'ns'}">
              {'Approved — CEAT sample wording' if tier == 'approved'
                 else 'Non-standard — no CEAT sample'}
            </span>
            <h1>{_h.escape(TYPES[KIND]['name'])}</h1>
            <div class="sub">{_h.escape(ref.when_to_use or TYPES[KIND]['blurb'])}</div>
          </div>
          <div class="meter">
            <div class="top"><span>Readiness</span><span class="big">{pct}%</span></div>
            <div class="bar"><i style="width:{pct}%"></i></div>
            <div class="legend">{answered} of {len(rows)} questions answered ·
              {len(DOCS)} document{'' if len(DOCS) == 1 else 's'} attached{
                ' · instructions given' if str(CASE.get('_narrative') or '').strip() else ''}<br>
              {_h.escape(legend)}</div>
          </div>
        </div>""",
        unsafe_allow_html=True)


paint_hero(ROWS, ANSWERED, PCT, missing_critical(KIND, CASE))
st.write("")

left, right = st.columns([1.04, 1], gap="large")

# ----------------------------------------------------------- the questions --
with left:
    # Filled in once the questions have run, so it reads what was just typed.
    DETECT_SLOT = st.container()
    prefill = documents_box()

    st.write("")
    f1, f2 = st.columns([2.1, 1])
    with f1:
        st.radio("Show", ["Everything", "Not yet answered", "Essential only"],
                 key="qfilter", horizontal=True, label_visibility="collapsed")
    with f2:
        st.markdown(f"<div class='ev' style='text-align:right;padding-top:8px'>"
                    f"{ANSWERED} done · {len(ROWS) - ANSWERED} open</div>",
                    unsafe_allow_html=True)

    mode = st.session_state.qfilter
    # Every question, in order; whether it applies is decided as it is reached,
    # so picking "Yes" above brings the follow-up question up in the same run.
    by_id = {r["q"].id: r for r in ROWS}

    def _wanted(r):
        return (mode == "Everything" or (mode == "Not yet answered" and r["state"] != "done")
                or (mode == "Essential only" and r["crit"]))

    n_shown = 0
    for q in QS:
        if not q.applies(CASE):
            continue
        r = by_id.get(q.id) or _row(q)
        if not _wanted(r):
            continue
        n_shown += 1
        with st.container(border=True, key=f"glass_q_{KIND}_{q.id}"):
            ask(r)

    if not n_shown:
        st.success("Nothing left under this filter." if mode != "Everything"
                   else "No questions for this type.", icon="✅")

    narrative_box()

    st.caption("Nothing here is compulsory. Answer what you know, attach what you have — "
               "anything still open is either asked for below or left as [● …] in the notice.")

    st.write("")
    go = st.button("Analyse everything and draft the notice"
                   if not st.session_state.drafted[KIND] else "Re-check and update the notice",
                   type="primary", **fit("button"), key=f"go_{KIND}")
    st.caption("Nothing is drafted until this is pressed. The console reads your answers and "
               "every attachment together, checks the matter, and drafts only if the notice "
               "can properly be made out.")

    detection_banner(DETECT_SLOT)

st.session_state.pop("_fresh_fill", None)
if st.session_state.pop("_switched_from", None):
    st.toast(f"Switched to {TYPES[KIND]['name']} — the details and attachments came across. "
             "Read the documents to fill in the rest.")

# The questions have now run and may have changed the case, so the meter and the
# "still needed" list are recomputed before anything else reads them.
ROWS, ANSWERED, PCT = readiness()
CRIT_OPEN = missing_critical(KIND, CASE)
paint_hero(ROWS, ANSWERED, PCT, CRIT_OPEN)

# ------------------------------------------------------------ the action ---
if prefill:
    with st.spinner("Reading the documents…"):
        sync_matter()         # so the model calls below are recorded against this matter
        if read_into_case(KIND)["applied"]:
            touch()
    # Show only what is still open: the point of reading first is to be asked
    # for nothing the documents already answered.
    st.session_state["_qfilter_next"] = "Not yet answered"
    st.session_state["_fresh_fill"] = KIND
    st.rerun()

if go:
    with st.spinner("Reading the documents and checking the matter…"):
        sync_matter()         # so the model calls below are recorded against this matter
        found = read_into_case(KIND)
        _before = {k: CASE.get(k) for k in NORM.PERIOD_FIELDS}
        rep = validate(KIND, CASE, list(DOCS.values()))
        if any(CASE.get(k) != v for k, v in _before.items()):
            # a period given in the instructions was applied: show it in its question
            st.session_state["_reset_widgets"] = KIND
        st.session_state.report[KIND] = dict(found, rep=rep)
        st.session_state.drafted[KIND] = rep.ok
        if rep.ok:
            push_history(KIND, CASE, rep)
    st.rerun()

# ------------------------------------------------------------- the output --
with right:
    R = st.session_state.report.get(KIND)
    drafted = st.session_state.drafted[KIND]
    rep = R["rep"] if R else None
    n_flag = len(rep.flags) if rep else 0
    n_pass = sum(1 for c in rep.checks if c.state == "pass") if rep else 0
    n_tot = sum(1 for c in rep.checks if c.state != "na") if rep else 0

    n_hist = STORE.count_notices() if USER else len(st.session_state.history)
    # Taking a notice away puts that exact version in the register.
    rec = dict(on_click=record_notice, args=(KIND,)) if USER else {}
    tabs = st.tabs(["Draft",
                    f"Review notes{f' ({n_flag})' if n_flag else ''}",
                    f"Checklist{f' ({n_pass}/{n_tot})' if rep else ''}",
                    "All fields",
                    f"History{f' ({n_hist})' if n_hist else ''}",
                    "Rules"])

    def show_cleared(rep_):
        """Checks the person overrode stay in view, with the words that cleared
        them: one typed under the check can be changed or emptied here, and
        the check comes back on the next re-check."""
        done_ = list(getattr(rep_, "cleared", None) or [])
        if not done_:
            return
        ovr_ = CASE.setdefault("_overrides", {})
        with st.expander(f"Checks you overrode ({len(done_)})", expanded=False):
            st.caption("Each of these would have stopped the draft. Empty the box (or take the "
                       "sentence out of the instructions) and re-check to restore it.")
            for b_, why_ in done_:
                st.markdown(f"<span class='pill warn'>overridden</span> {_h.escape(_dmy(b_))}",
                            unsafe_allow_html=True)
                k_ = INS.bkey(b_)
                if k_ in ovr_:
                    was_ = str(ovr_.get(k_) or "")
                    got_ = st.text_input("Your instruction on this check", value=was_,
                                         key=f"ovrc_{KIND}_{k_}", label_visibility="collapsed")
                    if got_ != was_:
                        ovr_[k_] = got_
                        touch()
                else:
                    st.caption(f"Cleared by your instruction: “{why_[:200]}”")

    # ---- 1. draft ---------------------------------------------------------
    with tabs[0]:
        # What was read from the documents is shown once, on the left, where
        # the questions are; it is not repeated here.
        if not drafted:
            if R is None:
                st.info("**No notice drafted yet.** Answer what you can on the left and attach any "
                        "supporting documents, then press the button. The console reads everything "
                        "together, checks it, and drafts only once it has what this notice must "
                        "assert.", icon="📄")
            elif not rep.blockers:
                st.info("**The case has changed since it was last checked.** Press the button "
                        "again and the notice will be re-checked and redrafted.", icon="🔄")
            else:
                st.error("**Not drafted — the matter did not check out when it was last "
                         "checked.** Nothing has been assumed in place of what is missing.",
                         icon="🚫")
                # Missing essentials are listed live just below. The copy kept
                # from the last check would go on showing a gap already filled.
                gaps = tuple(f"{label(k)} — " for k in CRITICAL.get(KIND, []))
                ovr = CASE.setdefault("_overrides", {})
                for b in rep.blockers:
                    if not b.startswith(gaps):
                        st.markdown(f"<span class='pill crit'>blocked</span> {_h.escape(_dmy(b))}",
                                    unsafe_allow_html=True)
                        # The person has the last word: an instruction typed here
                        # clears this check on the next re-check, and the check
                        # stays on the draft as a review note naming it.
                        k_ = INS.bkey(b)
                        was_ = str(ovr.get(k_) or "")
                        got_ = st.text_input("Your instruction on this check", value=was_,
                                             key=f"ovr_{KIND}_{k_}", label_visibility="collapsed",
                                             placeholder="To go ahead anyway, say so and why — e.g. "
                                                         "“Proceed: the agreement allows this”")
                        if got_ != was_:
                            ovr[k_] = got_
                            touch()
            if rep is not None:
                show_cleared(rep)
            # Live: recomputed from the answers on every run, not from the last check.
            if CRIT_OPEN:
                st.markdown("Still needed for this notice type: "
                            + " ".join(f"<span class='pill warn'>{_h.escape(m)}</span>"
                                       for m in CRIT_OPEN), unsafe_allow_html=True)
            elif R is not None and rep.blockers:
                # said only when a missing answer was all that held it
                st.caption("Everything essential is now answered — press the button to re-check."
                           if all("the notice cannot state this without it" in b for b in rep.blockers) else
                           "Deal with each point marked “blocked” above, then press the button to re-check.")
            if R is not None and rep.blockers:
                opt = missing_optional(KIND, CASE)
                if opt:
                    st.caption("Separately, these are open and would show as [● …] in the draft — "
                               "they do not block it: " + "; ".join(opt) + ".")
        else:
            specimen = st.toggle("Fill-in specimen", key=f"spec_{KIND}",
                                 help="Marks the file as a specimen not ready to issue.")
            fname = DRAFT.filename(KIND, CASE, specimen)

            # ---- in-page editing ------------------------------------------
            # Edits are kept per notice kind, keyed by block position, and laid
            # over a freshly built draft. Change a field later and everything
            # you have not personally rewritten regenerates around your edits.
            ekey = f"_edits_{KIND}"
            CASE.setdefault(ekey, {})
            edits = CASE[ekey]

            editing = st.toggle("Edit the notice here", key=f"edt_{KIND}",
                                help="Rewrite any paragraph on the page. "
                                     "The .docx keeps its letterhead and numbering.")

            show_cleared(rep)
            if rep.open_items:
                st.warning("Open and shown as [● …] in the notice, nothing assumed: "
                           + "; ".join(rep.open_items), icon="⚪")
            if getattr(rep, "left_out", None):
                st.info("Not given, so the notice leaves these out, or uses the template's "
                        "default where it has one (the review notes say which): "
                        + "; ".join(rep.left_out), icon="➖")

            if editing:
                pieces = DRAFT.editable(KIND, CASE)
                st.caption("Each box below is one part of the notice. Leave a box alone and it "
                           "keeps regenerating from your answers; change it and your wording is "
                           "kept. Figures in tables are not editable here — change the fields, "
                           "so the arithmetic is re-checked.")
                # A nonce in every key. "Discard" bumps it, which gives each box
                # a key Streamlit has never seen and so rebuilds it from the
                # generated wording. Deleting the old keys instead raises —
                # session state cannot be written for a widget already drawn
                # this run, which is what crashed the discard button.
                ver = st.session_state.editver.get(KIND, 0)
                for p in pieces:
                    pid, gen = p["id"], str(p["text"])
                    edited = pid in edits
                    cur = edits.get(pid, gen)
                    # An untouched box is keyed by the wording it is showing, so
                    # when an answer changes upstream the box follows. An edited
                    # one keeps a stable key, so typing is never thrown away.
                    stamp = "" if edited else "_" + _hashlib.md5(gen.encode()).hexdigest()[:8]
                    lbl = p["label"] + (f" — {p['note']}" if p["note"] else "")
                    new = st.text_area(lbl, value=cur, key=f"ed_{KIND}_{ver}_{pid}{stamp}",
                                       height=max(68, min(300, 30 + 24 * (len(cur) // 95))))
                    if new.strip() != gen.strip():
                        edits[pid] = new
                    else:
                        edits.pop(pid, None)

                if edits:
                    st.info(f"{len(edits)} part(s) edited by you. These were not re-checked — "
                            "the blockers and review notes were run against the generated "
                            "wording. Read your changes before issuing.", icon="✏️")
                    if st.button("Discard my edits and regenerate",
                                 key=f"rst_{KIND}_{ver}", **fit("button")):
                        CASE[ekey] = {}
                        st.session_state.editver[KIND] = ver + 1
                        st.rerun()

            text = DRAFT.to_text(KIND, CASE, edits)
            if not editing:
                st.markdown(sheet_html(text, CASE), unsafe_allow_html=True)
                if edits:
                    st.caption(f"Showing your edited version — {len(edits)} part(s) changed.")
            st.caption(f"Save as  `{fname}`")

            # A notice with gaps must not leave here looking finished. The
            # blanks were being detected and then ignored: both buttons were
            # unconditional, so a cheque row reading "| — | — |" downloaded as
            # a ready-to-issue .docx. It can still be taken as a specimen,
            # which is marked on every page as not for issue.
            gaps = list(getattr(rep, "blanks", []) or [])
            if gaps:
                st.warning(
                    f"**{len(gaps)} detail(s) are still blank in this notice** — "
                    + "; ".join(gaps[:6]) + ("…" if len(gaps) > 6 else "")
                    + ".\n\nFill them and draft again for a clean copy. Until then it can only "
                      "be downloaded as a specimen, marked *not for issue*.", icon="✏️")
                st.download_button(
                    "Download Fill-in specimen (.docx)",
                    DRAFT.to_docx(KIND, CASE, edits, specimen=True),
                    fname.replace(".docx", "_SPECIMEN.docx"),
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document",
                    **fit("download_button"), key=f"dlspec_{KIND}", **rec)
            else:
                c1, c2 = st.columns(2)
                c1.download_button("Download .docx", DRAFT.to_docx(KIND, CASE, edits), fname,
                                   "application/vnd.openxmlformats-officedocument."
                                   "wordprocessingml.document",
                                   **fit("download_button"), key=f"dl_{KIND}", **rec)
                c2.download_button("Download .txt", text, fname.replace(".docx", ".txt"),
                                   "text/plain", **fit("download_button"), key=f"dlt_{KIND}",
                                   **rec)
            with st.expander("Plain text — copy it straight out"):
                st.code(text, language=None)

    # ---- 2. review notes --------------------------------------------------
    with tabs[1]:
        if not rep:
            st.caption("Nothing checked yet. Press the button on the left.")
        else:
            st.caption("Chat notes — these never go inside the document.")
            for sev, t in rep.flags:
                cls = {"crit": "crit", "warn": "warn"}.get(sev, "info")
                tag = {"crit": "action", "warn": "verify"}.get(sev, "note")
                st.markdown(f"<span class='pill {cls}'>{tag}</span> {_h.escape(t)}",
                            unsafe_allow_html=True)
            if rep.annexures:
                st.markdown("**Annexures to attach before sending**")
                for a in rep.annexures:
                    st.markdown(f"- {a}")
            st.info(SK.review_banner(), icon="⚖️")

        st.divider()
        nk = wkey(KIND, "notes")
        note = st.text_area("Your own notes on this matter", value=CASE.get("_notes", "") or "",
                            key=nk, height=120,
                            placeholder="Anything you want to remember about this matter. "
                                        + ("Kept with the matter" if USER else "Kept in this session")
                                        + ", never written into the notice.")
        if note != (CASE.get("_notes") or ""):
            CASE["_notes"] = note

    # ---- 3. checklist -----------------------------------------------------
    with tabs[2]:
        if not rep:
            st.caption("Nothing checked yet.")
        else:
            for c in rep.checks:
                mark = {"pass": "✓", "fail": "✗"}.get(c.state, "—")
                cls = {"pass": "ok", "fail": "crit"}.get(c.state, "info")
                st.markdown(f"<span class='pill {cls}'>{mark}</span> {_h.escape(c.text)}",
                            unsafe_allow_html=True)
            st.caption("Wording comes from CEAT's approved templates. Verify provisions against "
                       "India Code or India Kanoon — this app does not fetch live statutes.")

            if rep.skill_checklist:
                st.divider()
                st.markdown("**Mandatory validation checklist (verbatim from the skill)**")
                st.caption("Unlike the checks above, this list is read live from the reference "
                           "file — it always matches SKILL.md, with no code change needed.")
                for item in rep.skill_checklist:
                    st.markdown(f"- {_h.escape(item)}", unsafe_allow_html=True)

    # ---- 4. everything held -----------------------------------------------
    with tabs[3]:
        st.caption("Every field this notice can carry, and what the console holds right now. "
                   "Nothing here is inferred — a blank is a blank.")
        crit_keys = set(CRITICAL.get(KIND, []))
        seen, lines = set(), []
        for r in ROWS:
            for k in r["keys"]:
                if k in seen:
                    continue
                seen.add(k)
                # Yes/No, DD.MM.YYYY and INR — never a raw True/False or ISO date.
                shown_v = _show(k, CASE.get(k)) if is_filled(CASE, k) else ""
                lines.append((k, shown_v, k in crit_keys))
        done = [x for x in lines if x[1]]
        open_ = [x for x in lines if not x[1]]
        st.markdown(f"**Held — {len(done)}**")
        for k, v, c in done:
            st.markdown(f"<span class='pill ok'>✓</span> **{label(k)}** — "
                        f"{_h.escape(v[:110])}", unsafe_allow_html=True)
        st.markdown(f"**Open — {len(open_)}**")
        for k, v, c in open_:
            st.markdown(f"<span class='pill {'warn' if c else 'info'}'>"
                        f"{'needed' if c else 'optional'}</span> {label(k)}",
                        unsafe_allow_html=True)

    # ---- 5. history -------------------------------------------------------
    with tabs[4]:
        if USER:
            NOTICES = STORE.list_notices(30)
            if not NOTICES:
                st.caption("Every notice drafted is kept here, for everyone who signs in — "
                           "restore one to pick it back up, or take the stored file.")
            elif n_hist > len(NOTICES):
                st.caption(f"The latest {len(NOTICES)} of {n_hist}.")
            for e in NOTICES:
                nid = e["id"]
                with st.container(border=True, key=f"glass_h_{nid}"):
                    tname = TYPES.get(e["notice_type"], {}).get("name", e["notice_type"])
                    st.markdown(
                        f"<div class='hist'><div class='t'>{e['saved_at'].astimezone():%d.%m.%Y  %H:%M}"
                        f"  ·  {_h.escape(tname)}  ·  {_h.escape(e['party'] or 'unnamed party')}</div>"
                        f"<div class='s'>{_h.escape((e['subject'] or '')[:150])}</div></div>",
                        unsafe_allow_html=True)
                    meta = ["ready to issue" if e["status"] == "ready"
                            else f"specimen — {e['blanks']} left as [● …]"]
                    if e["review_notes"]:
                        meta.append(f"{e['review_notes']} review note(s)")
                    if e["version"] > 1:
                        meta.append(f"version {e['version']}")
                    meta.append(f"by {e['saved_by_email'] or 'a removed account'}")
                    st.markdown(f"<div class='ev'>{_h.escape(' · '.join(meta))}</div>",
                                unsafe_allow_html=True)
                    c1, c2 = st.columns(2)
                    if c1.button("Restore this case", key=f"rest_{nid}", **fit("button")):
                        if restore_notice(nid):
                            st.toast("Restored — press the button to re-check it.")
                        st.rerun()
                    got = st.session_state.hist_files.get(nid)
                    if got is None:
                        # Fetched on request: thirty .docx files on every keystroke
                        # is a megabyte-scale query nobody asked for.
                        if c2.button("Get the stored files", key=f"hget_{nid}",
                                     **fit("button")):
                            st.session_state.hist_files[nid] = STORE.notice_files(nid) or {}
                            st.rerun()
                    elif got:
                        if got.get("docx"):
                            c2.download_button(
                                "Download .docx", got["docx"], got["file_name"],
                                "application/vnd.openxmlformats-officedocument."
                                "wordprocessingml.document",
                                key=f"hdx_{nid}", **fit("download_button"))
                        c2.download_button("Download .txt", got["text"],
                                           got["file_name"].replace(".docx", ".txt"),
                                           "text/plain", key=f"hdl_{nid}",
                                           **fit("download_button"))
        H = [] if USER else st.session_state.history
        if not H and not USER:
            st.caption("Every notice drafted in this session is kept here — restore one to pick "
                       "it back up, or take the text without leaving the page.")
        for i, e in enumerate(H):
            with st.container(border=True, key=f"glass_h_{i}"):
                st.markdown(
                    f"<div class='hist'><div class='t'>{e['when']:%d.%m.%Y  %H:%M}  ·  "
                    f"{_h.escape(TYPES[e['kind']]['name'])}  ·  {_h.escape(e['party'])}</div>"
                    f"<div class='s'>{_h.escape(e['subject'][:150])}</div></div>",
                    unsafe_allow_html=True)
                meta = []
                if e["flags"]:
                    meta.append(f"{e['flags']} review note(s)")
                if e["open_items"]:
                    meta.append(f"{len(e['open_items'])} left as [● …]")
                if meta:
                    st.markdown(f"<div class='ev'>{' · '.join(meta)}</div>", unsafe_allow_html=True)
                c1, c2 = st.columns(2)
                if c1.button("Restore this case", key=f"rest_{i}", **fit("button")):
                    st.session_state.kind = e["kind"]
                    st.session_state["_kind_next"] = e["kind"]   # the type radio follows
                    st.session_state.case[e["kind"]] = copy.deepcopy(e["case"])
                    st.session_state.drafted[e["kind"]] = False
                    st.session_state.report.pop(e["kind"], None)
                    st.session_state.filled.pop(e["kind"], None)
                    st.session_state["_reset_widgets"] = e["kind"]
                    st.toast("Restored — press the button to re-check it.")
                    st.rerun()
                c2.download_button("Download .txt",
                                   DRAFT.to_text(e["kind"], e["case"]),
                                   DRAFT.filename(e["kind"], e["case"]).replace(".docx", ".txt"),
                                   "text/plain", key=f"hdl_{i}", **fit("download_button"))
        if H and st.button("Clear history", key="clr_hist"):
            st.session_state.history = []
            st.rerun()

    # ---- 6. the rules -----------------------------------------------------
    with tabs[5]:
        st.caption("Read live out of `skill/SKILL.md`. Edit the skill and this list changes — "
                   "the rules are the backend, not a copy of it.")
        for r in SK.golden_rules():
            st.markdown(
                f"<div class='rule'><div class='n'>{r.n}</div>"
                f"<b>{_h.escape(r.title)}</b><p>{_h.escape(r.body)}</p></div>",
                unsafe_allow_html=True)
        st.info(SK.review_banner(), icon="⚖️")

# ------------------------------------------------------------- write back --
# Last thing on the page: whatever this run changed goes to the database. A run
# cut short by st.rerun() skips this, and the run it starts picks it up.
if USER:
    try:
        sync_matter()
    except Exception as _e:
        st.session_state["_db_error"] = f"{type(_e).__name__}: {_e}"[:300]
    _err = st.session_state.pop("_db_error", None)
    if _err:
        st.error("**Your last change could not be saved to the database.** It is still on "
                 f"this page; it will be tried again on your next edit.\n\n`{_err}`", icon="💾")
