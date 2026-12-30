"""Smoke tests for the console itself (app.py), through Streamlit's AppTest.

Run from the repo root:  PYTHONPATH=.:core python -m pytest -q core/test_app.py

The page runs open (no database, no password) and without a model, so nothing
here needs a key or a network. Documents are put straight into the session:
AppTest cannot drive a file uploader.
"""
import copy
import json
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest                                                    # noqa: E402
from streamlit.testing.v1 import AppTest                         # noqa: E402

from core import analyse as A                                    # noqa: E402
from core import auth as AUTH                                    # noqa: E402
from core import config as CFG                                   # noqa: E402
from core import db as DB                                        # noqa: E402
from core import fixtures as F                                   # noqa: E402
from core import models as MODELS                                # noqa: E402
from core import store as STORE                                  # noqa: E402
from core.detect import USUAL_DOCS, suggest_type                 # noqa: E402
from core.extract import extract                                 # noqa: E402
from core.schema import TYPES                                    # noqa: E402

APP = str(ROOT / "app.py")
ISO = re.compile(r"\b20\d\d-\d\d-\d\d\b")


def _no_model():
    return dict(provider="none", key=False, missing=["LLM_API_KEY"], azure=False,
                reachable=False, text="", text_why="", vision="", vision_why="", weak=False,
                images=0, error="", versions="")


@pytest.fixture(autouse=True)
def open_console(monkeypatch):
    """No database, no password, no model — whatever the machine's .env says."""
    logging.disable(logging.WARNING)              # empty-label chatter from Streamlit
    monkeypatch.setattr(DB, "DATABASE_URL", "")
    monkeypatch.setattr(CFG, "APP_PASSWORD", "")
    monkeypatch.setattr(MODELS, "status", _no_model)
    monkeypatch.setattr(A, "llm_ready", lambda: False)
    yield
    logging.disable(logging.NOTSET)


def start(kind: str = "s138") -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60).run()
    if kind != "s138":
        kr(at).set_value(kind).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def load(at: AppTest, kind: str, case: dict) -> AppTest:
    """Put a whole case in place, as Restore does, and redraw."""
    c = copy.deepcopy(case)
    c["_defaults"] = []
    at.session_state["case"][kind] = c
    at.session_state["_reset_widgets"] = kind
    return at.run()


def attach(at: AppTest, kind: str, name: str, text: str) -> AppTest:
    d = extract(name, text.encode())
    at.session_state["docs"][kind][d.digest] = d
    return at.run()


def button(at: AppTest, key: str):
    return next(b for b in at.button if b.key == key)


def page_text(at: AppTest) -> str:
    return "\n".join(m.value for m in at.markdown)


def errors(at: AppTest) -> list:
    return [str(e.value) for e in at.exception]


# ------------------------------------------------------------------ pages ---
@pytest.mark.parametrize("kind", list(TYPES))
def test_every_notice_type_renders(kind):
    at = start(kind)
    assert at.session_state["kind"] == kind
    assert not errors(at)
    # the documents section is at the top, with what this type usually needs
    assert "Usually needed for this notice" in page_text(at)
    assert any(b.key == f"prefill_{kind}" for b in at.button)


def test_usual_documents_listed_for_every_type():
    assert set(USUAL_DOCS) == set(TYPES)
    assert all(USUAL_DOCS[k] for k in TYPES)


# ------------------------------------------------------------------ dates ---
def test_text_in_a_date_field_does_not_crash():
    """The hosted app died with ValueError when the model wrote a phrase here."""
    at = start("termination")
    at.session_state["case"]["termination"]["effective_date"] = "on receipt of this notice"
    at.run()
    assert not errors(at)
    eff = next(d for d in at.date_input if d.key == "w_termination_eff")
    assert eff.value is None
    assert "on receipt of this notice" in page_text(at)
    assert "pick a date or leave blank" in page_text(at)
    # the text is kept, not thrown away
    assert at.session_state["case"]["termination"]["effective_date"] == "on receipt of this notice"


def kr(at):
    """The notice type list. Its key changes whenever code changes the type."""
    return next(r for r in at.radio if str(r.key or "").startswith("kind_radio"))


def wk(at: AppTest, kind: str, name: str) -> str:
    """A question widget's key as the app builds it — renewed each time the
    case is replaced, so the browser cannot hand back the old box's text."""
    g = at.session_state["wgen"].get(kind, 0)
    return f"w_{kind}_{name}" + (f"_g{g}" if g else "")


def test_a_dmy_date_is_shown_and_not_rewritten():
    at = start("termination")
    at.session_state["case"]["termination"]["effective_date"] = "11.12.2026"
    at.session_state["_reset_widgets"] = "termination"
    at.run()
    eff = next(d for d in at.date_input if d.key == wk(at, "termination", "eff"))
    assert str(eff.value) == "2026-12-11"
    assert at.session_state["case"]["termination"]["effective_date"] == "11.12.2026"


def test_no_iso_dates_or_booleans_on_screen():
    at = load(start(), "s138", F.S138_FIXED)
    shown = page_text(at)
    assert not ISO.search(shown), ISO.findall(shown)
    assert "True" not in shown and "False" not in shown


# -------------------------------------------------------------- signatory ---
def test_authority_is_a_yes_no_control():
    at = start()
    box = next(c for c in at.checkbox if c.key == "w_s138_sig_auth")
    assert box.value is False
    assert "Signing authority confirmed** — No" in page_text(at)
    box.check().run()
    assert at.session_state["case"]["s138"]["authority_confirmed"] is True
    assert "Signing authority confirmed** — Yes" in page_text(at)
    assert "True" not in page_text(at)


def test_designation_is_a_pick_list():
    at = start()
    desig = at.radio(key="w_s138_sig_desig")
    assert "Other…" in desig.options
    desig.set_value("Authorised Signatory").run()
    case = at.session_state["case"]["s138"]
    assert case["signatory_desig"] == "Authorised Signatory"
    assert "signatory_desig" not in case["_defaults"]


# ------------------------------------------------------------- no echoes ---
def test_answers_are_not_echoed_under_their_widgets():
    at = load(start(), "s138", F.S138_FIXED)
    assert "held ·" not in page_text(at)


# ---------------------------------------------------------------- drafting --
def test_a_drafted_notice_stays_drafted_on_the_next_run():
    at = load(start(), "s138", F.S138_FIXED)
    button(at, "go_s138").click().run()
    assert not errors(at)
    assert at.session_state["drafted"]["s138"] is True
    at.run()
    assert at.session_state["drafted"]["s138"] is True     # nothing rewrote the case


def test_still_needed_is_live():
    at = start("termination")
    button(at, "go_termination").click().run()
    assert at.session_state["drafted"]["termination"] is False
    assert "Agreement title" in page_text(at)
    at.session_state["case"]["termination"]["agreement_name"] = "Dealership Agreement"
    at.run()
    chips = [m.value for m in at.markdown if m.value.startswith("Still needed")]
    assert chips and "Agreement title" not in chips[0]


# --------------------------------------------------------------- reading ---
AGREEMENT = ("DEALERSHIP AGREEMENT dated 04.03.2025 between CEAT Limited and M/s Shree Balaji "
             "Tyres. Clause 12.1: the Company may terminate this Agreement.")


def test_read_button_fills_open_questions_and_does_not_draft():
    at = attach(start("termination"), "termination", "agreement.txt", AGREEMENT)
    button(at, "prefill_termination").click().run()
    assert not errors(at)
    case = at.session_state["case"]["termination"]
    assert case.get("clause_no") == "12.1"
    assert at.session_state["qfilter"] == "Not yet answered"
    assert "termination" not in at.session_state["report"]       # not validated
    assert at.session_state["drafted"]["termination"] is False
    assert any(e.label.startswith("Filled from the documents") for e in at.expander)
    # and it is still there on the next run — the widgets did not write over it
    at.run()
    assert at.session_state["case"]["termination"].get("clause_no") == "12.1"


def test_read_button_never_overwrites_what_was_typed():
    at = start("termination")
    at.session_state["case"]["termination"]["clause_no"] = "9.9"
    at = attach(at, "termination", "agreement.txt", AGREEMENT)
    button(at, "prefill_termination").click().run()
    assert at.session_state["case"]["termination"]["clause_no"] == "9.9"


def test_read_button_needs_a_document():
    at = start("termination")
    assert button(at, "prefill_termination").disabled


def test_instructions_box_is_at_the_bottom_and_writes_the_narrative():
    at = start()
    keys = [t.key for t in at.text_area]
    assert keys.index("w_s138_narrative") > keys.index("w_s138_extra")
    at.text_area(key="w_s138_narrative").input("Demand only the balance.").run()
    assert at.session_state["case"]["s138"]["_narrative"] == "Demand only the balance."


# ------------------------------------------------------- type detection ----
def test_detector_suggests_termination():
    s = suggest_type("The Company hereby terminates the Dealership Agreement dated 04.03.2025 "
                     "with effect from 01.01.2027 for your breach of Clause 7.2.")
    assert s and s.kind == "termination"


@pytest.mark.parametrize("text,kind", [
    ("Cheque no. 004512 dated 12.06.2026 was returned unpaid — Funds Insufficient.", "s138"),
    ("You are in breach of Clause 7.2. We call upon you to cure the breach within 15 days, "
     "failing which the Company shall terminate the Agreement.", "breach"),
    ("Cease and desist from using the CEAT trade mark on your signage.", "cnd"),
    ("Invoking force majeure under Clause 14 following the floods.", "fm"),
    ("Revision of prices with effect from 01.01.2027.", "price"),
    ("The Company has decided on non-renewal of the Agreement expiring on 03.03.2027.", "renewal"),
    ("Draft a reply to the legal notice sent on behalf of his client over a warranty claim.",
     "consumer"),
])
def test_detector_recognises_each_type(text, kind):
    s = suggest_type(text)
    assert s and s.kind == kind


@pytest.mark.parametrize("text", ["", "Notice of set-off of INR 4,20,000 against your dues.",
                                  "Please confirm the meeting on Monday."])
def test_detector_stays_quiet_when_unclear(text):
    assert suggest_type(text) is None


def test_generic_banner_switches_and_carries_the_matter():
    at = start("generic")
    g = at.session_state["case"]["generic"]
    g.update(noticee_name="M/s Shree Balaji Tyres", noticee_address="Shop 4, Station Road, Nashik",
             notice_date="2026-12-20", authority_confirmed=True,
             gen_facts="The Company hereby terminates the Dealership Agreement dated 04.03.2025.")
    g["_defaults"] = [x for x in g["_defaults"] if x != "notice_date"]
    at.session_state["_reset_widgets"] = "generic"     # as Restore does
    at = attach(at, "generic", "audit.txt", "Audit report: serial numbers buffed.")
    button(at, "switch_termination").click().run()
    assert not errors(at)
    assert at.session_state["kind"] == "termination"
    assert kr(at).value == "termination"
    t = at.session_state["case"]["termination"]
    assert t["noticee_name"] == "M/s Shree Balaji Tyres"
    assert t["noticee_address"] == "Shop 4, Station Road, Nashik"
    assert t["notice_date"] == "2026-12-20"
    assert t["authority_confirmed"] is True
    assert "hereby terminates" in t["_narrative"]
    assert [d.name for d in at.session_state["docs"]["termination"].values()] == ["audit.txt"]


def test_generic_banner_can_be_dismissed():
    at = start("generic")
    at.session_state["case"]["generic"]["gen_facts"] = "Notice of termination of the agreement."
    at.session_state["_reset_widgets"] = "generic"
    at.run()
    assert any(b.key == "switch_termination" for b in at.button)
    button(at, "keep_generic_termination").click().run()
    assert at.session_state["kind"] == "generic"
    assert not any(b.key == "switch_termination" for b in at.button)


# ---------------------------------------------------------------- history --
def test_restoring_from_history_moves_to_that_type():
    at = load(start(), "s138", F.S138_FIXED)
    button(at, "go_s138").click().run()
    kr(at).set_value("recovery").run()
    button(at, "rest_0").click().run()
    assert not errors(at)
    assert at.session_state["kind"] == "s138"
    assert kr(at).value == "s138"


# --------------------------------------------------------- save and resume --
class _FakeStore:
    """Just enough of core.store for one person to leave and come back."""

    def __init__(self):
        self.matters: dict[int, dict] = {}
        self.clock = 0

    def open_matters(self, user_id):
        out = {}
        for mid, m in sorted(self.matters.items()):
            if m["by"] == user_id and m["status"] != "closed":
                out[m["kind"]] = dict(id=mid, notice_type=m["kind"], updated_at=m["at"],
                                      case_json=json.loads(m["json"]), status=m["status"])
        return out

    def save_matter(self, matter_id, kind, case, status, user_id):
        mid = matter_id or len(self.matters) + 1
        self.clock += 1
        self.matters[mid] = dict(kind=kind, json=DB.jdump(case), status=status, by=user_id,
                                 at=self.clock)
        return mid


def test_clearing_draws_new_boxes_so_old_text_cannot_come_back():
    # Hosted: after "Clear this case" the browser still showed the old
    # instructions and answers, and the next click put them back into the
    # empty case — a tester's recovery notice took another dealer's facts and
    # signatory that way. The cleared case must get boxes under new keys.
    at = start("recovery")
    old_instr, old_addr = wk(at, "recovery", "narrative"), wk(at, "recovery", "addr")
    at.text_area(key=old_instr).input("Signatory: Ramesh Iyer, General Manager – Legal").run()
    at.text_area(key=old_addr).input("M/s Highway Auto Spares, Chandigarh").run()
    assert at.session_state["case"]["recovery"]["_narrative"]
    at.button(key="clear").click().run()
    assert not errors(at)
    new_instr = wk(at, "recovery", "narrative")
    assert new_instr != old_instr
    keys = {t.key for t in at.text_area}
    assert old_instr not in keys and old_addr not in keys
    assert at.text_area(key=new_instr).value == ""
    assert not at.session_state["case"]["recovery"].get("_narrative")
    # the other types keep their boxes
    assert wk(at, "termination", "narrative") == "w_termination_narrative"


def test_a_matter_in_progress_comes_back_after_signing_in_again(monkeypatch):
    fake = _FakeStore()
    user = dict(id=7, email="a@ceat.test", role="user", must_change_password=False)
    monkeypatch.setattr(DB, "DATABASE_URL", "postgresql://fake/ceat_notices")
    monkeypatch.setattr(DB, "init", lambda: "")
    monkeypatch.setattr(DB, "set_actor", lambda *a, **k: None)
    monkeypatch.setattr(AUTH, "seed_admin", lambda: False)
    monkeypatch.setattr(AUTH, "session_user", lambda token: user if token else None)
    for name in ("open_matters", "save_matter"):
        monkeypatch.setattr(STORE, name, getattr(fake, name))
    monkeypatch.setattr(STORE, "load_documents", lambda mid: {})
    monkeypatch.setattr(STORE, "save_document", lambda *a, **k: None)
    monkeypatch.setattr(STORE, "delete_document", lambda *a, **k: None)
    monkeypatch.setattr(STORE, "count_notices", lambda: 0)
    monkeypatch.setattr(STORE, "list_notices", lambda n=30: [])

    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["_token"] = "t"
    at.run()
    kr(at).set_value("termination").run()
    at.radio(key="w_termination_ground").set_value("Breach").run()
    at.text_area(key="w_termination_extra").input("Dealer asked for time.").run()
    assert not errors(at)

    # a new browser session for the same person opens where they left off —
    # not on Section 138, which is first in the list
    back = AppTest.from_file(APP, default_timeout=60)
    back.session_state["_token"] = "t"
    back.run()
    assert back.session_state["kind"] == "termination"
    assert kr(back).value == "termination"
    case = back.session_state["case"]["termination"]
    assert case["ground"] == "Breach"
    assert case["extra_notes"] == "Dealer asked for time."
    assert back.radio(key="w_termination_ground").value == "Breach"
    assert back.text_area(key="w_termination_extra").value == "Dealer asked for time."


# ------------------------------------------------------------ pick lists ---
def test_earlier_notice_is_a_pick_list_and_its_details_follow_yes():
    at = start("recovery")
    assert at.radio(key="w_recovery_prior").value == "No"
    assert not any(t.key == "w_recovery_prior_det" for t in at.text_area)
    at.radio(key="w_recovery_prior").set_value("Yes").run()
    # the details box comes up in the same run, not one interaction later
    assert any(t.key == "w_recovery_prior_det" for t in at.text_area)
    assert at.session_state["case"]["recovery"]["prior"] == "Yes"
    assert not errors(at)


def test_termination_on_receipt_is_a_pick_list_and_hides_the_effective_date():
    at = start("termination")
    assert any(d.key == "w_termination_eff" for d in at.date_input)
    at.radio(key="w_termination_receipt").set_value("Yes").run()
    assert at.session_state["case"]["termination"]["effect_on_receipt"] == "Yes"
    assert not any(d.key == "w_termination_eff" for d in at.date_input)
    assert not errors(at)


def test_force_majeure_direction_is_a_pick_list():
    at = start("fm")
    assert at.radio(key="w_fm_dir").options == ["CEAT is invoking it",
                                                "The other side invoked it — CEAT is replying"]
    at.radio(key="w_fm_dir").set_value("Responding").run()
    assert at.session_state["case"]["fm"]["direction"] == "Responding"
    assert not errors(at)


# ------------------------------------------------- the container-width keyword
def _fake(**defaults):
    """A stand-in Streamlit whose `button` takes just these keywords."""
    import inspect
    def button(*a, **k):
        pass
    button.__signature__ = inspect.Signature(
        [inspect.Parameter(k, inspect.Parameter.KEYWORD_ONLY, default=v) for k, v in defaults.items()])
    return type("M", (), {"button": staticmethod(button)})


@pytest.mark.parametrize("params,want", [
    (dict(use_container_width=None, width="content"), dict(width="stretch")),     # both: the one that is staying
    (dict(use_container_width=None, width=None), dict(use_container_width=True)),  # 1.48 table editor: pixels only
    (dict(use_container_width=False), dict(use_container_width=True)),             # before 1.48
    (dict(width="content"), dict(width="stretch")),                                # the old one removed
    (dict(), dict()),
])
def test_fit_takes_the_keyword_this_streamlit_keeps(params, want):
    from core.uikit import fit
    assert fit("button", _fake(**params)) == want


def test_no_screen_passes_the_removed_width_keyword_itself():
    src = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    assert "use_container_width" not in src


def test_a_missed_fact_is_added_to_a_docs_answer_once_and_never_to_a_typed_one(monkeypatch):
    """Round six: an earlier reading left a surveyor's finding out. Reading the
    papers again adds it where the person can see it; taken out, it stays out."""
    import json
    from core import compose as C, fixtures_round6 as R6
    said = "No fire detection or suppression system was installed at the godown."
    monkeypatch.setattr(A, "llm_ready", lambda: True)
    monkeypatch.setattr(A, "_analyse", lambda *a: A.Found(used_model=True))
    monkeypatch.setattr(C, "_default_chat", lambda m: json.dumps({"facts": {"1": said}}))
    before = R6.breach["breach_facts"]

    def run(**kw):
        at = load(start("breach"), "breach", dict(R6.breach, **kw))
        at = attach(at, "breach", "survey.txt", said)
        button(at, "go_breach").click().run()
        assert not errors(at)
        return at

    at = run()
    case = at.session_state["case"]["breach"]
    assert case["breach_facts"].startswith(before[:60]) and case["breach_facts"].endswith(said)
    assert at.session_state["drafted"]["breach"] is True
    case["breach_facts"] = before                       # the person takes it out again
    at.session_state["_reset_widgets"] = "breach"
    at.run()
    button(at, "go_breach").click().run()
    assert at.session_state["case"]["breach"]["breach_facts"] == before
    typed = run(_from_docs=[])
    assert typed.session_state["case"]["breach"]["breach_facts"] == before


def test_a_held_notice_does_not_say_everything_is_answered():
    from core import fixtures_round6 as R6
    at = load(start(), "s138", R6.s138)
    button(at, "go_s138").click().run()
    assert not errors(at)
    shown = page_text(at) + " ".join(c.value for c in at.caption)
    assert "Memo received on" in shown and "Everything essential is now answered" not in shown
    assert "Deal with each point marked" in shown


def test_the_schedule_number_is_read_from_the_paper_and_a_typed_one_is_kept():
    """Round seven: MCW/DS/2026/12 dropped out of the notice (29.12.2026)."""
    from core import fixtures_round7 as R7
    paper = "DELIVERY SCHEDULE\nSchedule No.: MCW/DS/2026/12\nDate: 16.11.2026\n"

    def run(typed):
        at = load(start("fm"), "fm", dict(R7.fm, fm_schedule=typed))
        at = attach(at, "fm", "schedule.txt", paper)
        button(at, "go_fm").click().run()
        assert not errors(at) and at.session_state["drafted"]["fm"] is True
        return at

    at = run("")
    assert at.text_input(key=wk(at, "fm", "fm_sched")).value == "MCW/DS/2026/12"      # and shown in its box
    case = at.session_state["case"]["fm"]
    assert case["fm_schedule"] == "MCW/DS/2026/12"
    from core import draft as D
    t = D.to_text("fm", dict(case))
    assert "Schedule No. MCW/DS/2026/12 shown as claimed below" in t and "movement passes" not in t
    assert run("MCW/DS/2026/12-A").session_state["case"]["fm"]["fm_schedule"] == "MCW/DS/2026/12-A"
