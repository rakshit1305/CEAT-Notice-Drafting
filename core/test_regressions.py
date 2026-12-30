"""One test per defect found when the agent's four notices were reviewed.

Run:  python -m pytest -q tests/
No API key is needed — the model is simulated where the AI path is tested.
"""
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import pytest                                                    # noqa: E402

from core import analyse as A                                    # noqa: E402
from core import compose as C                                    # noqa: E402
from core import draft as D                                      # noqa: E402
from core import template as T                                   # noqa: E402
from core.validate import validate                               # noqa: E402
from fixtures import (BREACH, BREACH_FIXED, CONSUMER, CONSUMER_FIXED, RECOVERY,  # noqa: E402
                      RECOVERY_FIXED, S138, S138_FIXED)


def text(kind, case):
    # the notice prints curly apostrophes; the assertions are typed straight
    return D.to_text(kind, copy.deepcopy(case)).replace("\u2019", "'")


def blockers(kind, case):
    return " | ".join(validate(kind, copy.deepcopy(case)).blockers)


def flags(kind, case):
    return " | ".join(f for _, f in validate(kind, copy.deepcopy(case)).flags)


# ============================================================ Section 138 ===
def test_s138_invoice_total_demand_is_blocked():
    b = blockers("s138", S138)
    assert "4,48,000" in b and "cheque" in b.lower()


def test_s138_no_part_payment_text_is_not_an_explanation():
    """'No further part-payment…' used to downgrade the mismatch to a warning."""
    assert not validate("s138", copy.deepcopy(S138)).ok


def test_s138_analysis_keeps_cheque_amount(monkeypatch):
    """The analysis step overwrote a correct ₹2,00,000 with the ₹4,48,000
    invoice total (_prefer_filtered_rows). Simulate the model and check."""
    case = {k: v for k, v in S138.items() if k not in ("amount", "part_payment")}
    model = A.Found(used_model=True, values={
        "amount": "200000",
        "part_payment": "No further part-payment has been made. Amount demanded is limited to INR 2,00,000/-.",
        "invoices": S138["invoices"], "cheques": S138["cheques"]})
    monkeypatch.setattr(A, "llm_ready", lambda: True)
    monkeypatch.setattr(A, "_call_text", lambda *a, **k: model)
    case["_raw_amt"] = "no part-payment; INR 2,00,000 demanded"
    from core.extract import Doc
    # the trigger: an attached invoice sheet whose total is not the cheque amount
    sheet = Doc(name="invoices.xlsx", kind="tables", digest="t1", tables=[{"sheet": "Sheet1", "rows": [
        ["Invoice No", "Invoice Date", "Customer", "Amount"],
        ["CEAT/CH/2026/0298", "28.05.2026", "Highway Auto Spares Private Limited", "448000"]]}])
    found = A.analyse("s138", case, [sheet])
    assert float(found.values["amount"]) == 200000
    assert "part_payment" not in found.values or not A._NO_PART.search(found.values["part_payment"])


def test_s138_no_drafting_note_paragraph():
    t = text("s138", S138_FIXED)
    assert "No further part-payment" not in t and "limited to" not in t


def test_s138_no_balance_when_nothing_paid():
    t = text("s138", S138_FIXED)
    assert "balance amount" not in t and "payment of the amount against the dishonoured cheque" in t


def test_s138_part_payment_is_stated_as_fact_with_balance():
    c = dict(S138_FIXED, part_paid="50000", part_paid_date="2026-06-25", amount="150000")
    t = text("s138", c)
    assert "paid a sum of INR 50,000/-" in t and "balance of INR 1,50,000/-" in t
    assert validate("s138", c).ok


def test_s138_raw_background_not_pasted():
    t = text("s138", S138)
    assert "3. Invoice No." not in t and "engaged in Dealer" not in t


def test_s138_director_address_not_doubled():
    t = text("s138", S138_FIXED)
    assert "Director, M/s Highway Auto Spares Private Limited, 14," not in t


def test_s138_corrected_passes_with_no_blanks():
    r = validate("s138", copy.deepcopy(S138_FIXED))
    assert r.ok and not r.blanks


# ============================================================== Recovery ===
def test_recovery_not_yet_due_invoices_blocked():
    b = blockers("recovery", RECOVERY)
    assert "not yet due" in b and "3,79,500" in b


def test_recovery_prior_question_not_assumed_no():
    assert "prior notices" in flags("recovery", RECOVERY)


def test_recovery_prior_notice_paragraph_and_overlap_flag():
    t = text("recovery", RECOVERY_FIXED)
    assert "separate notice dated 20.06.2026" in t
    assert "CEAT/CH/2026/0298 are in this statement of account" in flags("recovery", RECOVERY_FIXED)


def test_recovery_interest_start_and_jurisdiction():
    t = text("recovery", RECOVERY_FIXED)
    assert "8% p.a. from the due date of each invoice until realisation." in t
    assert "jurisdiction of the courts at Mumbai" in t
    assert "without a start date" in flags("recovery", RECOVERY)


def test_recovery_corrected_passes():
    r = validate("recovery", copy.deepcopy(RECOVERY_FIXED))
    assert r.ok and not r.blanks


# ============================================================== Consumer ===
def test_consumer_ceat_as_client_blocked():
    assert "CEAT's own" in blockers("consumer", CONSUMER)


def test_consumer_ceat_rejected_from_model_output():
    assert not A._plausible("client_name", "CEAT Limited")
    assert not A._plausible("client_address", "RPG House, 463 Dr. Annie Besant Road")


def test_consumer_subject_and_salutation_at_top():
    t = text("consumer", CONSUMER_FIXED)
    assert t.index("Sub: Reply to your Said Notice.") < t.index("We, CEAT Limited")
    assert t.index("Dear Sir/Madam,") < t.index("We, CEAT Limited")


def test_consumer_no_placeholder_for_missing_inspection():
    t = text("consumer", CONSUMER)
    assert "[● inspection finding]" not in t and "not eligible" not in t


def test_consumer_deny_then_admit_becomes_limited_admission():
    t = text("consumer", CONSUMER_FIXED)
    # para-wise replies are numbered now, as in the approved reply ("2. With reference to para 2 …")
    p2 = [l for l in t.split("\n") if re.sub(r"^\s*\d+\.\s*", "", l).startswith("With reference to para 2 ")][0]
    assert "admit only to the limited extent" in p2 and "deny the contents thereof" not in p2


def test_consumer_no_privity_block_not_used_when_dealer_authorised():
    t = text("consumer", CONSUMER)      # para 2 answer calls the dealer "authorised"
    assert "not purchased tyres from us or our authorized dealer" not in t


def test_consumer_contradiction_blocked_if_forced():
    c = dict(CONSUMER_FIXED, dealer_authorised="No")
    assert "Contradiction" in blockers("consumer", c)


def test_consumer_demands_not_denied_twice():
    t = text("consumer", CONSUMER_FIXED)
    assert "The demands raised in the Said Notice" not in t


def test_consumer_same_date_flagged_and_not_seeded():
    assert "same date" in flags("consumer", CONSUMER)


def test_consumer_uses_skill_wording_verbatim():
    t = text("consumer", CONSUMER_FIXED)
    assert "It also appears that your client has not properly apprised you of the facts." in t
    assert "on receipt we issue a claim receipt" in t
    assert "kindly note that we shall have no alternative" in t


def test_consumer_corrected_passes():
    r = validate("consumer", copy.deepcopy(CONSUMER_FIXED))
    assert r.ok and not r.blanks


# ================================================================ Breach ===
def test_breach_sentences_fitted_not_pasted():
    t = text("breach", BREACH)
    for bad in ("obliged to Timely", "in that Under", "constrained to If", "losses., at", ".."):
        assert bad not in t, bad
    assert "Clauses 9.1, 9.2 and 18.1" in t


def test_breach_amounts_indian_format():
    t = text("breach", BREACH)
    # the invoice lines are now a table; amounts are grouped and never raw
    assert "2,84,000" in t and "284000.00" not in t
    assert "INR 7,90,500/-" in t


def test_breach_proprietor_must_be_named():
    assert "proprietor" in blockers("breach", BREACH).lower()


def test_breach_unexplained_clause_flagged():
    assert "18.1" in flags("breach", BREACH)


def test_breach_corrected_passes():
    r = validate("breach", copy.deepcopy(BREACH_FIXED))
    assert r.ok and not r.blanks


# ======================================================= template source ===
def test_wording_comes_from_skill_file(monkeypatch):
    """Editing the skill must change the notice (the README promised this; the
    old code ignored the template text entirely)."""
    orig = T.paragraphs("s138")
    edited = tuple(p.replace("to our shock", "to our surprise") for p in orig)
    monkeypatch.setattr(T, "paragraphs", lambda kind: edited if kind == "s138" else orig)
    assert "to our surprise" in text("s138", S138_FIXED)


def test_missing_template_paragraph_reported_as_drift(monkeypatch):
    orig = T.paragraphs("s138")
    trimmed = tuple(p for p in orig if not p.startswith("That in the course of business"))
    monkeypatch.setattr(T, "paragraphs", lambda kind: trimmed if kind == "s138" else orig)
    assert "Template drift" in flags("s138", S138_FIXED)


# ============================================================ blanks gate ===
def test_blanks_reported():
    c = dict(S138_FIXED)
    c.pop("memo_date")
    c["cheques"] = [dict(S138_FIXED["cheques"][0], bank="")]
    r = validate("s138", c)
    assert any("drawn-on bank" in b for b in r.blanks)


def test_specimen_docx_is_marked():
    import io
    import docx
    raw = D.to_docx("s138", copy.deepcopy(S138_FIXED), specimen=True)
    first = docx.Document(io.BytesIO(raw)).paragraphs[0].text
    assert first.startswith("FILL-IN SPECIMEN")


# ======================================================== the AI paths ===
def test_ai_fit_accepted_when_faithful():
    case = copy.deepcopy(BREACH_FIXED)
    reply = json.dumps({"mode": "inline", "text": "make payment for all Products within 30 (thirty) days "
                                                  "of each invoice and pay interest at 8% per annum on "
                                                  "overdue amounts"})
    C.llm_fit_case("breach", case, chat=lambda m: reply)
    t = text("breach", case)
    assert "you were obliged to make payment for all Products within 30 (thirty) days" in t


def test_ai_fit_rejected_when_it_adds_a_fact():
    case = copy.deepcopy(BREACH_FIXED)
    reply = json.dumps({"mode": "inline", "text": "pay INR 9,99,999/- by 01.01.2027"})
    notes = C.llm_fit_case("breach", case, chat=lambda m: reply)
    assert any("rejected" in n for n in notes)
    assert "9,99,999" not in text("breach", case)


def test_ai_fit_goes_stale_when_answer_changes():
    case = copy.deepcopy(BREACH_FIXED)
    C.llm_fit_case("breach", case, chat=lambda m: json.dumps(
        {"mode": "inline", "text": "make payment within 30 (thirty) days"}))
    case["obligation"] = "maintain minimum stock of 400 tyres"
    assert "maintain minimum stock of 400 tyres" in text("breach", case)


def test_ai_review_flags_are_collected():
    reply = json.dumps({"issues": [{"severity": "high", "where": "para 10",
                                    "problem": "Demand differs from cheque amount"}]})
    out = C.ai_review("s138", "notice text", {"amount": "1"}, chat=lambda m: reply)
    assert out == [("crit", "AI read-through (para 10): Demand differs from cheque amount")]


def test_chat_retries_without_temperature(monkeypatch):
    """gpt-5.x rejects temperature=0; that used to kill every model call."""
    calls = []

    class Completions:
        def create(self, **kw):
            calls.append(kw)
            if "temperature" in kw:
                raise Exception("Unsupported value: 'temperature' does not support 0 with this model.")
            return "ok"

    class Client:
        chat = type("X", (), {"completions": Completions()})()

    monkeypatch.setattr("core.models.pick", lambda role: ("gpt-5.1", ""))
    assert A._chat(Client(), "text", temperature=0, messages=[]) == "ok"
    assert "temperature" not in calls[-1]


def test_openai_never_falls_back_to_arbitrary_model(monkeypatch):
    from core import models as M
    monkeypatch.setattr(M, "llm_settings", lambda: dict(key="k", base="", text="gpt-5.1", vision="gpt-5.1",
                                                        name="OpenAI-compatible"))
    monkeypatch.setattr(M, "available", lambda force=False: {"babbage-002", "gpt-4o"})
    assert M.pick("text")[0] == "gpt-4o"
    monkeypatch.setattr(M, "available", lambda force=False: {"babbage-002", "davinci-002"})
    assert M.pick("text")[0] == "gpt-5.1"


# ======================================================== freetext parse ===
@pytest.mark.parametrize("answer,paid,amount", [
    ("No further part-payment has been made. Amount demanded is limited to INR 2,00,000/-.", "0", "200000"),
    ("INR 50,000 received on 25.06.2026; balance INR 1,50,000 demanded.", "50000", "150000"),
])
def test_part_payment_answer_parsed(answer, paid, amount):
    from core.freetext import _parse
    v = _parse("s138", "amt", answer, {})
    assert v["part_paid"] == paid and float(v["amount"]) == float(amount)


def test_default_chat_path_through_fake_client(monkeypatch):
    """The real wiring: compose -> analyse._client/_chat -> client.chat.completions."""
    class Msg:
        content = json.dumps({"mode": "inline", "text": "terminate the Agreement for cause under Clause 19.1"})

    class Rsp:
        choices = [type("Ch", (), {"message": Msg()})()]

    class Completions:
        def create(self, **kw):
            assert kw["response_format"] == {"type": "json_object"}
            return Rsp()

    class Client:
        chat = type("X", (), {"completions": Completions()})()

    monkeypatch.setattr(A, "_client", lambda: (Client(), {}))
    monkeypatch.setattr("core.models.pick", lambda role: ("gpt-5.1", ""))
    case = copy.deepcopy(BREACH_FIXED)
    case["consequences"] = "terminate the Dealership Agreement for cause under Clause 19.1"
    C.llm_fit_case("breach", case)
    assert case["_fit"]["consequences"]["text"].startswith("terminate the Agreement")
    assert "constrained to terminate the Agreement for cause under Clause 19.1" in text("breach", case)


# ================================ unseen cases, typed as a user would ===
def _typed(kind, case):
    """The app's own path with no model key: analyse, apply, validate."""
    from core.schema import LABELS, TABLE_COLS, is_filled
    case = copy.deepcopy(case)
    found = A.analyse(kind, case, [])
    for k, v in (found.values or {}).items():
        if (k in LABELS or k in TABLE_COLS) and not is_filled(case, k) and v not in (None, "", [], {}):
            case[k] = v
    return case, validate(kind, case)


NEW_S138 = {
    "noticee_type": "Partnership + partners", "_defaults": [],
    "_raw_addr": "M/s Sai Krishna Tyre Traders, a partnership firm, partners Mr. Venkat Rao and Mrs. Lakshmi "
                 "Rao, 5-2-110 Ranigunj, Secunderabad – 500003",
    "background": "They have been a CEAT dealer in Secunderabad since 2019, buying on 45-day credit.",
    "cheques": [{"no": "118822", "date": "2026-07-10", "amt": "150000", "bank": "State Bank of India, Ranigunj",
                 "memo_recd": "29.07.2026"},
                {"no": "118823", "date": "2026-07-20", "amt": "125000", "bank": "State Bank of India, Ranigunj",
                 "memo_recd": "29.07.2026"}],
    "_raw_bounce": "Both cheques were presented on 25.07.2026 and returned on 28.07.2026 with bank memo of the "
                   "same date, reason 'Payment stopped by drawer'.",
    "_raw_inv": "INV/HYD/2026/771 dated 02.06.2026 for Rs. 3,10,000",
    "_raw_amt": "They paid Rs. 25,000 on 05.08.2026 after the cheques bounced. Balance Rs. 2,50,000 is demanded.",
    "jurisdiction": "Hyderabad", "_raw_prior": "No earlier notice.",
    "_raw_sig": "Meena Marar, General Manager – Legal, authorised to sign", "notice_date": "2026-08-12",
}

NEW_BREACH = {
    "noticee_type": "Individual / sole proprietor", "_defaults": [],
    "_raw_addr": "Shree Balaji Tyres, owned by Mr. Ramesh Patil, Shop 4, Station Road, Nashik – 422001",
    "_raw_agr": "Distributorship Agreement dated 15.01.2025, clause 7.3",
    "obligation": "lift a minimum of 500 tyres every quarter",
    "breach_facts": "you lifted only 180 tyres in the quarter ended 30.06.2026 against the minimum of 500",
    "cure_period": "30 (THIRTY) days",
    "consequences": "termination of the Distributorship Agreement under Clause 14.2",
    "_raw_prior": "no", "_raw_sig": "Meena Marar, General Manager – Legal, authorised", "notice_date": "2026-09-22",
}


def test_unseen_cheque_case_read_without_a_key(monkeypatch):
    monkeypatch.setattr(A, "llm_ready", lambda: False)
    case, r = _typed("s138", NEW_S138)
    assert case["noticee_name"] == "M/s Sai Krishna Tyre Traders"
    assert [d["name"] for d in case["directors"]] == ["Mr. Venkat Rao", "Mrs. Lakshmi Rao"]
    assert case["invoices"][0] == {"no": "INV/HYD/2026/771", "date": "2026-06-02", "amt": "310000"}
    assert case["memo_date"] == "2026-07-28" and case["dishonour_reason"] == "Payment stopped by drawer"
    assert float(case["amount"]) == 250000 and float(case["part_paid"]) == 25000
    assert r.ok and not r.blanks
    t = D.to_text("s138", case)
    assert "That Noticee No. 1 has been a CEAT dealer" in t
    assert "balance of INR 2,50,000/-" in t


def test_unseen_breach_case_read_without_a_key(monkeypatch):
    monkeypatch.setattr(A, "llm_ready", lambda: False)
    case, r = _typed("breach", NEW_BREACH)
    assert case["noticee_name"] == "Mr. Ramesh Patil" and case["firm_name"] == "Shree Balaji Tyres"
    assert case["agreement_name"] == "Distributorship Agreement" and case["clause_no"] == "7.3"
    assert r.ok and not r.blanks
    t = D.to_text("breach", case)
    assert "you were obliged to lift a minimum of 500 tyres every quarter." in t
    assert "in that you lifted only 180 tyres" in t
    assert "constrained to proceed with termination of the Distributorship Agreement" in t


@pytest.mark.parametrize("answer", [
    "INV/HYD/2026/771 dated 02.06.2026 for Rs. 3,10,000",
    "INV/HYD/2026/771 | 02.06.2026 | 3,10,000",
    "INV/HYD/2026/771  02.06.2026  310000",
    "Invoice No. INV/HYD/2026/771 dated 02.06.2026 for INR 3,10,000/-",
])
def test_invoice_formats_never_split_indian_amounts(answer):
    from core.freetext import _parse
    assert _parse("s138", "inv", answer, {})["invoices"][0]["amt"] == "310000"


@pytest.mark.parametrize("answer,name,firm", [
    ("Shree Balaji Tyres owned by Mr. Ramesh Patil, Shop 4, Nashik", "Mr. Ramesh Patil", "Shree Balaji Tyres"),
    ("Sharma Tyres (Prop. Mr. Rakesh Sharma), Shop 14, MG Road, Jaipur", "Mr. Rakesh Sharma", "Sharma Tyres"),
    ("M/s Deccan Auto Tyres, Prop. Mr. Sanjay Kulkarni, Plot 12, Pune", "Mr. Sanjay Kulkarni", "M/s Deccan Auto Tyres"),
])
def test_proprietor_phrasings(answer, name, firm):
    from core.freetext import _parse
    v = _parse("breach", "addr", answer, {"noticee_type": "Individual / sole proprietor"})
    assert v["noticee_name"] == name and v["firm_name"] == firm


# ================== the contract notices (termination / renewal / fm / price) ===
from contract_fixtures import FM, PRICE, REN, TERM                      # noqa: E402


def test_price_table_typed_by_hand_is_read():
    """The price notice could not be drafted at all: the row reader only filled a
    column called "amt", so a price table (sku|old|nw|pct) lost every figure."""
    from core.freetext import _parse
    typed = ("SKU | Tyre size | Existing price (INR) | Revised price (INR) | Change\n"
             "TBR-2958 | 295/80 R22.5 | 24,500 | 26,020 | +6.2%\n"
             "LCV-0750 | 7.50-16 | 6,450 | 6,850 | +6.2%")
    rows_ = _parse("price", "prices", typed, {})["prices"]
    assert len(rows_) == 2
    assert rows_[0] == {"sku": "TBR-2958 295/80 R22.5", "old": "24500", "nw": "26020", "pct": "+6.2%"}


def test_typed_answers_reach_the_model_prompt():
    """A table typed into a box was never sent to the model — so the model
    reported, correctly, that no price table had been supplied."""
    prompt = A._prompt("price", {"_raw_prices": "TBR-2958 | 24,500 | 26,020 | +6.2%"}, [])
    assert "TBR-2958 | 24,500 | 26,020" in prompt


def test_price_notice_drafts_and_states_percentages():
    r = validate("price", copy.deepcopy(PRICE))
    assert r.ok and not r.blanks
    t = text("price", PRICE)
    assert "26,020" in t and "+6.2%" in t and "The revised prices are as follows:" in t


def test_price_notice_accepts_an_overall_percentage_only():
    c = dict(PRICE, prices=[], price_change_pct="6.2")
    r = validate("price", c)
    assert r.ok
    assert "by 6.2%," in text("price", c)


def test_price_notice_without_either_is_blocked():
    c = dict(PRICE, prices=[], price_change_pct="")
    assert "Revised prices" in blockers("price", c)


def test_termination_separates_obligation_and_termination_clauses():
    t = text("termination", TERM)
    assert "In terms of Clause 7.2, you were required to register" in t
    assert "termination of the Agreement under Clause 12.1(a)" in t
    assert "required to to" not in t


def test_termination_warns_when_one_clause_does_both():
    c = dict(TERM, obligation_clause="12.1(a)")
    assert "both cited to Clause 12.1(a)" in flags("termination", c)


def test_termination_wind_down_is_a_lettered_list_without_duplicate_dues():
    t = text("termination", TERM)
    assert "(a) pay the balance" in t and "(e) retain every tyre" in t
    assert t.count("Upon termination, you are called upon") == 1
    assert "clear all outstanding dues of INR 1,24,400/- and to:" not in t


def test_termination_blocks_retrospective_effect():
    assert "retrospectively" in blockers("termination", dict(TERM, effective_date="2026-09-01"))


def test_fm_sentences_are_fitted_not_pasted():
    t = text("fm", FM)
    for bad in ("impact/duration is due to", "and to suspension of", "performing CEAT"):
        assert bad not in t, bad
    assert "The expected impact and duration is that production" in t
    assert "(a) 120 units" in t and "(e) the Company will send" in t


def test_fm_notice_speaks_of_itself_as_the_company():
    t = text("fm", FM)
    body = t[t.index("Sir/Madam"):]
    assert "CEAT will" not in body and "CEAT's" not in body


def test_fm_flags_the_notice_deadline():
    f = flags("fm", FM)
    assert "8 day(s) later" in f and "notice deadline" in f


def test_renewal_keeps_the_firm_as_noticee_one():
    t = text("renewal", REN)
    assert "Noticee No. 1\nM/s Om Sai Tyres & Services" in t
    assert "Partner, M/s Om Sai Tyres & Services" in t


def test_renewal_terms_are_itemised_with_rupee_amounts():
    t = text("renewal", REN)
    assert "(c) Security deposit" in t
    assert "INR 2,00,000/- (Rupees Two Lakh Only)" in t
    assert "INR 1,80,00,000/- (Rupees One Crore Eighty Lakh Only)" in t
    assert "200000" not in t and "18000000" not in t


def test_renewal_states_what_happens_if_not_accepted():
    t = text("renewal", REN)
    assert "if your written acceptance is not received" in t and "expire on 31.12.2026" in t


def test_renewal_confirm_by_must_precede_expiry():
    assert "Bring the confirm-by date forward" in blockers("renewal", dict(REN, confirm_by="2027-01-15"))


def test_non_renewal_time_bar_is_blocked():
    # 100 days remain to expiry, so a 120-day notice requirement cannot be met
    c = dict(REN, intent="Do not renew", notice_period="120 days", revised_terms="", confirm_by="")
    assert "notice of non-renewal" in blockers("renewal", c)


def test_contact_person_is_not_made_a_noticee():
    c = dict(FM, noticee_type="Company + directors",
             directors=[{"name": "Mr. Rahul Sawant", "capacity": "Director – Operations", "address": ""}])
    t = text("fm", c)
    assert "Noticee No. 2" not in t
    assert "Kind Attn.: Mr. Rahul Sawant, Director – Operations" in t


def test_firm_put_back_as_noticee_when_model_returns_people():
    f = A.Found(values={"noticee_type": "Partnership + partners",
                        "noticee_name": "Harish Patel and Nilesh Patel",
                        "firm_name": "M/s Om Sai Tyres & Services"})
    A._firm_first({}, f)
    assert f.values["noticee_name"] == "M/s Om Sai Tyres & Services"


def test_bare_amounts_get_house_formatting_but_quantities_do_not():
    m = C.money_full
    assert m("deposit of 200000") == "deposit of INR 2,00,000/- (Rupees Two Lakh Only)"
    assert m("deliver 400 tyres per month") == "deliver 400 tyres per month"
    assert m("1800 tyres lifted") == "1800 tyres lifted"
    assert m("interest at 12% per annum") == "interest at 12% per annum"


def test_excel_formulas_without_saved_values_are_reported():
    import io as _io
    from openpyxl import Workbook
    from core.extract import extract
    wb = Workbook()
    wb.active.append(["SKU", "Old", "Revised"])
    wb.active.append(["TBR-2958", 24500, "=B2*1.062"])
    buf = _io.BytesIO()
    wb.save(buf)
    note = extract("Price Working.xlsx", buf.getvalue()).note
    assert "no saved result" in note and "read as EMPTY" in note


def test_all_four_contract_notices_draft_clean():
    for kind, case in (("termination", TERM), ("fm", FM), ("renewal", REN), ("price", PRICE)):
        r = validate(kind, copy.deepcopy(case))
        assert r.ok and not r.blanks, (kind, r.blockers, r.blanks)
        assert not [f for _, f in r.flags if f.startswith("Read-through")], kind


def test_fm_quantities_table_is_read_and_totalled():
    from core.freetext import _parse
    rows_ = _parse("fm", "qty", "September 2026 | 400 | 160 | 240 | 25.09.2026\n"
                                "October 2026 | 400 | 0 | 400 | 25.10.2026", {})["quantities"]
    assert rows_[0] == {"period": "September 2026", "sched": "400", "done": "160", "pend": "240",
                        "due": "2026-09-25"}
    t = text("fm", FM)
    assert "Month / period | Scheduled | Delivered | Pending | Due date" in t
    assert "Total | 800 | 160 | 640" in t


def test_fm_without_a_quantities_table_is_prompted_for_one():
    assert "No quantities table" in flags("fm", dict(FM, quantities=[]))


def test_termination_prompts_for_a_schedule_of_particulars():
    assert "schedule of particulars" in flags("termination", TERM)
    assert "schedule of particulars" not in flags(
        "termination", dict(TERM, extra_notes="Schedule of the 19 claims is annexed."))


def test_pending_is_worked_out_when_not_given():
    from core.freetext import _parse
    r = _parse("fm", "qty", "September 2026 | 400 | 160 | | 25.09.2026", {})["quantities"][0]
    assert r["pend"] == "240"



# ======================= points and tables instead of prose ===============
def test_listed_invoices_become_a_table_with_a_total():
    t = text("breach", BREACH)
    assert "Invoice / reference | Date | Amount (INR)" in t
    assert "CEAT/PN/2026/0451 | 18.05.2026 | 2,84,000" in t
    assert "Total |  | 7,90,500" in t


def test_a_total_line_is_not_swallowed_into_the_table():
    t = text("breach", BREACH)
    assert "The total outstanding on your account is INR 7,90,500/-" in t


def test_plain_multi_item_answers_become_lettered_points():
    lay = C.layout("Upon termination you must:\n- remove all signage within 7 days\n"
                   "- return the dealership certificate\n- cease use of the trademarks")
    assert lay["table"] is None and len(lay["items"]) == 3
    t = text("termination", TERM)
    assert "(a) pay the balance" in t and "(c) cease all use" in t


def test_consumer_demands_are_listed_not_run_together():
    c = dict(CONSUMER_FIXED)
    c["paras"] = [dict(p, text=p["text"].replace("The demands for", "The claims for"))
                  for p in c["paras"]]
    t = text("consumer", c)
    # Each demand answered on its own lettered line with its reason, as the
    # approved consumer-reply sample does — not one run-on sentence.
    assert "As to the demands raised in the Said Notice, we say as follows:" in t
    assert "(a) The demand that we replace four tyres free of cost or refund INR 32,000/- is denied" in t
    assert "(d) The demand that we pay INR 20,000/- towards cost of legal notice is denied" in t


def test_amounts_in_reply_paragraphs_are_formatted():
    t = text("consumer", CONSUMER_FIXED)
    assert "for INR 30,000/-" in t and "for 30000" not in t


def test_years_quantities_and_distances_are_not_turned_into_money():
    m = C.money_full
    assert m("valid for 2026 and 2027", words=False) == "valid for 2026 and 2027"
    assert m("tread life of 40000 km", words=False) == "tread life of 40000 km"
    assert m("for 400 units", words=False) == "for 400 units"


# --------------------------------------------------------------------------
# Found on the hosted run of 15 Dec 2026 (termination, testers' three files)
# --------------------------------------------------------------------------
from core.words import to_float                                  # noqa: E402
from core import normalise as NZ                                 # noqa: E402

_HOSTED_WD = (
    "Upon termination, the Dealer shall pay to the Company all amounts due, including refunds under "
    "Clause 7.4, within 15 days of termination (Clause 13.1(a))\n"
    "The Company may appropriate the security deposit under Clause 6.2 (Clause 13.1(b))\n"
    "The Dealer shall remove all signage, fascia and display material bearing the Company’s "
    "trademarks within 7 days (Clause 13.1(c))\n"
    "and the Dealer’s access to the Warranty Claim Portal shall stand revoked (Clause 13.1(f))\n"
    "The Dealer shall not hold himself out as an authorised dealer of the Company after "
    "termination (Clause 8.1)")


def _hosted_termination(**kw):
    case = dict(
        noticee_type="Individual / sole proprietor", noticee_name="Mr. Venkata Rajesh Reddy",
        firm_name="M/s SAI BALAJI TYRES", address="Plot No. 14, Balanagar, Hyderabad – 500037",
        dealer_code="CEAT/S/HYD/0342", agreement_name="Dealership Agreement",
        agreement_date="2023-03-15", clause_no="12.1(a)", ground="Breach", obligation_clause="7.2",
        obligation="register warranty claims only for genuine complaints",
        facts="The audit found 19 of 46 claims false.", effect_on_receipt="Yes",
        deposit_held="100000", dues="224400", wind_down=_HOSTED_WD,
        schedule=[dict(ref=f"WC/{i}", date="2026-01-12", amt="11800", finding="Duplicate claim")
                  for i in range(18)] + [dict(ref="WC/18", date="2026-01-12", amt="12000",
                                              finding="Duplicate claim")],
        mode="BY REGISTERED POST A.D. AND EMAIL", notice_date="2026-09-22",
        signatory_name="Ramesh Iyer", signatory_desig="General Manager – Legal",
        authority_confirmed=True)
    case.update(kw)
    return case


def test_amount_in_a_sentence_is_not_its_digits_run_together():
    # "124400 with 12% interest … Clause 7.4" printed as INR 12,44,00,127.40
    assert to_float("124400 with 12% interest from the credit dates under Clause 7.4") == 124400
    assert to_float("INR 2,24,400/- (Rupees Two Lakh Twenty Four Thousand Four Hundred Only)") == 224400
    assert to_float("dues as on 31.03.2026: 1,24,400") == 124400
    assert to_float("2.24 lakh") == 224000
    assert to_float("12.01.2026") is None
    assert to_float("2,24,400") == 224400 and to_float("-500") == -500


def test_money_field_keeps_the_figure_and_says_what_it_dropped():
    vals, notes = NZ.normalise("termination", {"dues": "124400 with 12% interest under Clause 7.4"}, {})
    assert vals["dues"] == "124400"
    assert any("only the figure 124400 was kept" in n for n in notes)


def test_rpad_is_registered_post():
    assert NZ.mode("RPAD and email") == "BY REGISTERED POST A.D. AND EMAIL"


def test_termination_wind_down_reads_as_the_dealers_obligations():
    t = text("termination", _hosted_termination())
    # the balance is demanded once — the list already says "pay … all amounts due"
    assert "called upon to pay the balance" not in t
    assert "Upon termination, you are called upon to:" in t
    # the Company's own right is not something the dealer is called upon to do
    assert "may appropriate the security deposit" not in t
    assert "not hold yourself out as an authorised dealer" in t
    assert "himself" not in t and "shall not hold" not in t
    assert "upon termination, you shall pay" not in t.lower()
    # what simply happens on termination is its own sentence
    assert ("Further, upon termination, your access to the Warranty Claim Portal shall stand "
            "revoked") in t
    assert "(f) and" not in t and "dealer’s access" not in t.lower()


def test_two_duties_on_one_wind_down_line_become_two_items():
    # Hosted, read by ceat-tier1: item (a) was "pay … all amounts due … (Clause
    # 13.1(a)); refund to the Company the entire credit … (Clause 7.4);".
    wd = ("Pay to the Company all amounts due, including refunds under Clause 7.4, within 15 "
          "(fifteen) days of termination (Clause 13.1(a)); refund to the Company the entire credit "
          "passed against false, inflated or fraudulent warranty claims, together with interest at "
          "12% (twelve per cent) per annum from the date of such credit (Clause 7.4).\n"
          "Remove all signage, fascia and display material bearing the Company's trademarks within "
          "7 (seven) days (Clause 13.1(b)).\n"
          "Forthwith cease all use of the Company's trademarks and trade name (Clause 13.1(d)).\n"
          "Not hold yourself out as an authorised dealer of the Company (Clause 13.1(e)).")
    t = text("termination", _hosted_termination(wind_down=wd))
    assert "(a) pay to the Company all amounts due" in t
    assert "(b) refund to the Company the entire credit" in t
    assert "13.1(a)); refund" not in t
    assert "(e) not hold yourself out" in t
    # a semicolon that does not open a new duty stays inside its item
    lead, items = C.fit_called_upon("pay the balance within 15 days; failing which interest "
                                    "shall run at 12% per annum\nreturn the dealer board",
                                    {}, "wind_down", "Upon termination, you are called upon to")
    assert len(items) == 2 and "; failing which interest" in items[0]


def test_dues_already_net_of_the_deposit_are_flagged():
    r = validate("termination", _hosted_termination(dues="124400"))
    assert any(sev == "crit" and "deducted twice" in msg for sev, msg in r.flags)
    clean = validate("termination", _hosted_termination())
    assert not any("deducted twice" in msg for _, msg in clean.flags)
    # the Schedule is annexed, so no "no schedule of particulars" warning
    assert not any("no schedule of particulars" in msg for _, msg in clean.flags)


def test_instructions_on_mode_and_signatory_beat_the_model(monkeypatch):
    # the model put "By Speed Post" over "Mode: By Registered Post A.D. and email"
    monkeypatch.setattr(A, "llm_ready", lambda: True)
    monkeypatch.setattr(A, "_call_text", lambda kind, case, docs: A.Found(
        values={"mode": "BY SPEED POST", "signatory_name": "Someone Else"},
        evidence={"mode": "What the user has already told us"}, used_model=True))
    story = ("Draft a termination notice.\nMode: By Registered Post A.D. and email\n"
             "Signatory: Ramesh Iyer, General Manager – Legal (authorised to sign)")
    got = A.analyse("termination", {"_narrative": story}, [])
    assert got.values["mode"] == "BY REGISTERED POST A.D. AND EMAIL"
    assert got.values["signatory_name"] == "Ramesh Iyer"


def test_one_line_instructions_give_date_mode_and_signatory():
    from core.freetext import narrative
    vals, _, _ = narrative("price", (
        "Draft a price adjustment notice. Date of notice: 22.09.2026. Mode: By Speed Post and email. "
        "Signatory: Rohit Malhotra, General Manager – Legal (authorised to sign). Prior notices: None "
        "sent to this customer on price revision."))
    assert vals["notice_date"] == "22.09.2026"
    assert vals["mode"] == "BY SPEED POST AND EMAIL"
    assert vals["signatory_name"] == "Rohit Malhotra"
    assert vals["signatory_desig"] == "General Manager – Legal"       # not "… Prior notices: None"
    assert vals["authority_confirmed"] is True
    v2, _, _ = narrative("termination", "Signed by Mr. A. K. Verma, Sr. Manager – Legal. Mode: speed post")
    assert v2["signatory_name"] == "Mr. A. K. Verma"


def test_seeded_defaults_are_not_sent_as_what_the_user_said():
    # today's date and "BY SPEED POST" went to the model as authoritative and won
    case = {"mode": "BY SPEED POST", "notice_date": "2026-12-15", "noticee_name": "Mr. X",
            "_defaults": ["mode", "notice_date"]}
    p = A._prompt("price", case, [])
    told = p.split("WHAT THE USER HAS ALREADY TOLD US")[1].split("WHAT THE USER TYPED")[0]
    assert "Mr. X" in told
    assert "BY SPEED POST" not in told and "2026-12-15" not in told


def _hosted_price(**kw):
    case = dict(
        noticee_type="Company + directors", noticee_name="MARUDHAR TRANSPORT CO. PVT. LTD.",
        noticee_address="E-112, Road No. 9, Vishwakarma Industrial Area, Jaipur – 302013",
        agreement_name="Rate Contract for Supply of Tyres", agreement_date="2026-04-01", clause_no="4",
        reason="the rise in natural rubber prices", effective_date="2026-11-01",
        prices=[dict(sku="TBR-2958", old="24500", nw="26020", pct="6.2")],
        price_working="Variation vs Base Price: 17.84% / 0.178378378378378\n"
                      "Threshold under Clause 4.1: 10% / 0.1; threshold crossed: YES",
        pre_orders="Purchase orders accepted by CEAT before 01.11.2026 shall be supplied at the prices "
                   "prevailing on the date of acceptance. All purchase orders accepted on or after "
                   "01.11.2026 shall be supplied at the revised prices.",
        mode="BY SPEED POST AND EMAIL", notice_date="2026-09-22", signatory_name="Rohit Malhotra",
        signatory_desig="General Manager – Legal", authority_confirmed=True)
    case.update(kw)
    return case


def test_price_working_prints_each_percentage_once():
    t = text("price", _hosted_price())
    assert "Variation against Base Price: 17.84%." in t and "0.1783" not in t
    # round four: "threshold crossed: YES" is a form field, said as a letter says it
    assert "Threshold under Clause 4.1: 10%, which has been crossed." in t and "/ 0.1" not in t


def test_existing_orders_answer_given_as_a_sentence_is_not_slotted_into_one():
    t = text("price", _hosted_price())
    assert "shall be purchase orders" not in t
    assert t.count("on or after 01.11.2026") == 1
    short = text("price", _hosted_price(pre_orders="supplied at the prices prevailing on acceptance"))
    assert ("Orders placed and accepted before 01.11.2026 shall be supplied at the prices prevailing "
            "on acceptance. All orders accepted on or after 01.11.2026 shall be at the revised prices.") \
        in short


# Hosted run, termination: the per-category lines of the facts ran together, the
# paragraph was cut in two in the middle of them, and the Schedule summary then
# listed the same categories a second time.
_AUDIT_FACTS = (
    "Technical Services — Warranty Claims Audit Report No. TS/WCA/SZ/2026/019 dated 12.09.2026 "
    "covered warranty claims registered during 01.01.2026 to 30.06.2026. All 46 claims registered "
    "by you in the audit period were examined, and 19 claims were found false or fraudulent, "
    "involving total credit of INR 2,24,400 passed to your account.\n"
    "Serial no. tampered — DOT/serial buffed and re-embossed: 4 claims, INR 44,100\n"
    "Duplicate claim — same serial already claimed: 4 claims, INR 73,100\n"
    "Customer denies purchase and claim (verified by call): 4 claims, INR 20,000\n"
    "Customer mobile number invalid / not in service: 4 claims, INR 60,000\n"
    "Wear/damage photos not of the claimed tyre: 3 claims, INR 27,200\n"
    "All 19 claims were submitted through your own Portal login user ID SBT0342, and the credit "
    "notes were accepted in your account without objection.")
_AUDIT_CATS = [("Serial no. tampered — DOT/serial buffed and re-embossed", 4),
               ("Duplicate claim — same serial already claimed", 4),
               ("Customer denies purchase and claim (verified by call)", 4),
               ("Customer mobile number invalid / not in service", 4),
               ("Wear/damage photos not of the claimed tyre", 3)]
_AUDIT_SCHEDULE = [dict(ref=f"WC/SZ/26/{i:03d}", date="2026-02-10", amt="11800", finding=f)
                   for i, f in enumerate((f for f, n in _AUDIT_CATS for _ in range(n)), 1)]


def _paras(t):
    return [p for p in t.split("\n\n") if p.strip()]


@pytest.mark.parametrize("facts", [
    _AUDIT_FACTS,
    # the same facts with each line made a sentence
    " ".join(l if l.endswith(".") else l + "." for l in _AUDIT_FACTS.split("\n")),
    # and with the category lines run together on one line, no full stops
    _AUDIT_FACTS.split("\n")[0] + " " + " ".join(_AUDIT_FACTS.split("\n")[1:6]) + " "
    + _AUDIT_FACTS.split("\n")[6],
])
def test_termination_category_breakdown_is_one_list_said_once(facts):
    t = text("termination", _hosted_termination(facts=facts, schedule=_AUDIT_SCHEDULE))
    paras = _paras(t)
    lead = [p for p in paras if "In summary:" in p]
    assert len(lead) == 1, "the breakdown is given once"
    p = lead[0]
    # the facts, then where the particulars are, then one point per category
    assert p.index("19 claims were found false") < p.index(
        "The particulars of each of the 19 claims are set out in the Schedule annexed") \
        < p.index("In summary:")
    assert "(a) in four claims (INR 44,100/-), serial no. tampered" in p
    assert "(b) in four claims (INR 73,100/-), duplicate claim" in p
    assert "and\n" in p and "(e) in three claims (INR 27,200/-), wear/damage photos not of the claimed " \
                            "tyre." in p
    # no category is repeated anywhere else in the body, and none is cut off
    body = t.split("Yours faithfully")[0]
    assert body.count("customer mobile number invalid") + body.count(
        "Customer mobile number invalid") == 1
    assert "in 4 cases" not in body and "in four cases" not in body and "INR 44,100/- (Rupees" not in body
    # what the facts say after the breakdown is a paragraph of its own
    after = paras[paras.index(p) + 1]
    assert after.split(". ", 1)[1].startswith("All 19 claims were submitted through your own Portal")
    assert "Encl.: Schedule (particulars of the 19 claims referred to above)" in t


def test_annexed_schedule_summary_is_a_list_not_a_run_on_sentence():
    # plain facts: the Schedule's own findings are summarised, as a list
    sched = [dict(ref=f"WC/{i}", date="2026-01-12", amt="11800",
                  finding=["Serial buffed", "Duplicate serial", "Customer denies purchase"][i % 3])
             for i in range(19)]
    t = text("termination", _hosted_termination(schedule=sched))
    assert ("The particulars of each of the 19 claims are set out in the Schedule annexed to this "
            "notice, which forms part of it. In summary:") in t
    assert "(a) in seven claims, serial buffed;" in t and "(c) in six claims, customer denies purchase." in t
    assert "In summary, in" not in t


def test_category_amount_written_without_inr_is_still_money():
    # hosted run 3: "4 claims, credit passed 44100" printed the figure as it came
    facts = ("The audit found 19 of 46 claims false.\n"
             "Serial no. tampered — DOT/serial buffed and re-embossed: 4 claims, credit passed 44100\n"
             "Duplicate claim — same serial already claimed: 4 claims, credit passed 73,100\n"
             "Wear/damage photos not of the claimed tyre: 3 claims, credit passed 27200")
    items = C.fit_failed_as_parts(facts, {})["items"]
    assert items[0] == "in 4 claims (INR 44,100/-), serial no. tampered — DOT/serial buffed and re-embossed"
    assert items[1].startswith("in 4 claims (INR 73,100/-), duplicate claim")
    assert not any("credit passed" in i for i in items)
    # a year or a clause number beside the count is not an amount
    other = C.fit_failed_as_parts("Audit.\nLate filing: 2 claims, under Clause 7.4 from 2026\n"
                                  "Wrong tyre: 3 claims", {})
    assert other["items"][0] == "in 2 claims, late filing, under Clause 7.4 from 2026"


def test_obligation_copied_from_the_clause_says_what_you_were_required_to_do():
    # every hosted run: "your obligations were as follows: The Dealer shall register …"
    t = text("termination", _hosted_termination(obligation=(
        "The Dealer shall register a warranty claim on the Company’s Warranty Claim Portal only in "
        "respect of a genuine complaint by the end customer. The Dealer shall retain every claimed "
        "tyre for inspection until it is collected or scrapped as directed by the Company.")))
    assert "The Dealer shall" not in t
    assert "In terms of Clause 7.2, you were required to:" in t
    assert "(a) register a warranty claim on the Company's Warranty Claim Portal" in t
    assert "(b) retain every claimed tyre for inspection" in t


# --------------------------------------------------------- remaining items ---
def test_open_items_are_only_the_blanks_the_notice_shows():
    # Hosted recovery: "Open and shown as [● …], nothing assumed: Place of
    # jurisdiction" — while the notice said "the courts at Mumbai".
    case = copy.deepcopy(RECOVERY_FIXED)
    case["jurisdiction"] = ""
    r = validate("recovery", case)
    assert "jurisdiction of the courts at Mumbai" in text("recovery", case)
    assert "Place of jurisdiction" not in r.open_items
    assert "Place of jurisdiction" in r.left_out
    # a field that does print as a blank is still called one
    case["signatory_name"] = ""
    r = validate("recovery", case)
    assert "Signatory" in r.open_items and "[● signatory]" in text("recovery", case)


@pytest.mark.parametrize("kind", ["recovery"])
def test_jurisdiction_hint_says_what_a_blank_does(kind):
    # Hosted recovery: the hint said a blank leaves the paragraph out, while
    # the notice named the courts at Mumbai.
    from core.schema import questions
    hint = next(q.hint for q in questions(kind) if q.id == "jur")
    case = copy.deepcopy({"recovery": RECOVERY_FIXED, "s138": S138_FIXED}[kind])
    case["jurisdiction"] = ""
    if "jurisdiction of the courts at" in text(kind, case):
        assert "left out" not in hint and "courts at Mumbai" in hint
    else:
        assert "left out entirely" in hint


@pytest.mark.parametrize("kind", ["recovery", "consumer", "breach", "termination", "fm",
                                  "renewal", "price", "s138"])
def test_each_open_item_is_a_blank_and_each_left_out_one_is_not(kind):
    from contract_fixtures import FM, PRICE, REN, TERM
    from fixtures import S138_FIXED
    from core.schema import label
    from core.validate import missing_optional_keys
    base = {"recovery": RECOVERY_FIXED, "consumer": CONSUMER_FIXED, "breach": BREACH_FIXED,
            "termination": TERM, "fm": FM, "renewal": REN, "price": PRICE, "s138": S138_FIXED}[kind]
    before = text(kind, base).count("[●")
    for k in missing_optional_keys(kind, {}):    # every optional field this type asks for
        case = copy.deepcopy(base)
        case[k] = [] if isinstance(case.get(k), list) else ""
        after = text(kind, case).count("[●")
        r = validate(kind, case)
        lab = label(k)
        if lab in r.open_items:
            assert after > before, f"{kind}.{k} is called a blank, but the notice shows none"
        elif lab in r.left_out:
            assert after == before, f"{kind}.{k} is called left out, but the notice shows a blank"


def test_force_majeure_reply_is_stopped_not_drafted_as_an_invocation():
    from contract_fixtures import FM
    r = validate("fm", dict(FM, direction="Responding"))
    assert any("reply to the other side's force majeure notice" in b for b in r.blockers)
    r = validate("fm", dict(FM, direction="Invoking"))
    assert not any("reply to the other side" in b for b in r.blockers)


def test_earlier_notice_details_are_read_from_their_own_box():
    from core import freetext as FT
    v = FT._parse("recovery", "prior_det",
                  "notice dated 02.05.2026 covering invoice 4401 — this one covers only invoice 4512", {})
    assert v["prior"] == "Yes" and v["prior_date"] == "2026-05-02"
    assert FT._parse("recovery", "prior", "no", {})["prior"] == "No"


def test_ledger_of_every_dealer_is_cut_to_the_one_the_other_papers_name():
    # The noticee is named only in the inputs note; the ledger lists every
    # dealer. Before anything is typed, the model used to get the first rows.
    from core.extract import extract
    hdr = "Cust. Code,Customer Name,City/State,Invoice No.,Invoice Date,Balance O/s\n"
    rows = "".join(f"CUST-{i:03d},M/s Dealer Number{i} Tyres,Pune MH,INV/{i},01.05.2026,{1000 + i}\n"
                   for i in range(700))
    mine = "CUST-999,M/s Highway Auto Spares Pvt Ltd,Chandigarh CH,INV/9001,02.05.2026,448000\n"
    sheet = extract("ageing.csv", (hdr + rows + mine).encode())
    note = extract("inputs.txt", "Noticee No. 1: M/s Highway Auto Spares Private Limited, "
                                 "14, Industrial Area Phase II, Chandigarh – 160002.".encode())
    assert sheet.parties_named_in(note.text) == ["M/s Highway Auto Spares Pvt Ltd"]
    p = A._prompt("recovery", {}, [sheet, note])
    sent = p.split("===== DOCUMENT: ageing.csv =====")[1].split("===== DOCUMENT:")[0]
    assert "INV/9001" in sent and "Dealer Number5 " not in sent
    assert sheet.focused == (1, 702)          # header + 700 + theirs
    # a text naming half the ledger names nobody
    many = " ".join(f"Dealer Number{i} Tyres" for i in range(10))
    assert sheet.parties_named_in(many) == []


def test_no_key_reader_takes_the_other_party_from_the_agreement():
    from core.extract import extract
    agr = ("DEALERSHIP AGREEMENT\nThis DEALERSHIP AGREEMENT is executed at Hyderabad on this 15th day of "
           "March, 2023.\nBY AND BETWEEN\nCEAT LIMITED, a company incorporated under the Companies Act, "
           "1956, having its registered office at RPG House, Worli, Mumbai – 400030 (hereinafter the "
           "“Company”) of the ONE PART;\nAND\nMR. VENKATA RAJESH REDDY, aged about 44 years, carrying on "
           "business as the sole proprietor of M/s SAI BALAJI TYRES (GSTIN 36AFQPR4412K1Z3) at Plot No. "
           "14, Balanagar Main Road, Hyderabad – 500037, Telangana (hereinafter the “Dealer”) of the "
           "OTHER PART.\n1.1 The Company appoints the Dealer under Dealer Code CEAT/S/HYD/0342.\n"
           "6.1 The Dealer has paid an interest-free security deposit of INR 1,00,000 to the Company.\n")
    f = A.deterministic("termination", {}, [extract("Dealership Agreement.txt", agr.encode())])
    assert f.values["noticee_name"] == "Mr. Venkata Rajesh Reddy"
    assert f.values["firm_name"] == "M/s SAI BALAJI TYRES"
    assert f.values["noticee_address"] == "Plot No. 14, Balanagar Main Road, Hyderabad – 500037, Telangana"
    assert f.values["dealer_code"] == "CEAT/S/HYD/0342"
    assert f.values["deposit_held"] == "100000"
    assert f.values["agreement_name"] == "Dealership Agreement"
    # a company opposite CEAT: its registered office, without "represented by"
    co = agr.replace("MR. VENKATA RAJESH REDDY, aged about 44 years, carrying on business as the sole "
                     "proprietor of M/s SAI BALAJI TYRES (GSTIN 36AFQPR4412K1Z3) at Plot No. 14, Balanagar "
                     "Main Road, Hyderabad – 500037, Telangana",
                     "MARUDHAR TRANSPORT CO. PVT. LTD., a company having its registered office at E-112, "
                     "Road No. 9, Jaipur – 302013, Rajasthan, represented by its Director")
    f = A.deterministic("price", {}, [extract("Rate Contract.txt", co.encode())])
    assert f.values["noticee_name"] == "MARUDHAR TRANSPORT CO. PVT. LTD."
    assert f.values["noticee_address"] == "E-112, Road No. 9, Jaipur – 302013, Rajasthan"
    f = A.deterministic("price", {}, [extract("Rate Contract.txt", co.replace(
        "represented by its Director", "represented herein by its partners Mr. A and Mr. B").encode())])
    assert f.values["noticee_address"] == "E-112, Road No. 9, Jaipur – 302013, Rajasthan"


# Gaps the testers listed on 16.12.2026, fixed across every type.
def test_last_pass_puts_right_the_small_slips():
    assert C.slips("invoice dated 2026-11-21 for m/s Highway Tyres") == \
        "invoice dated 21.11.2026 for M/s Highway Tyres"
    assert C.slips("2026-11-21", table=True) == "21.11.2026"
    assert C.slips("ran INR 42,000/- to INR 55,000/- kilometres") == "ran 42,000 to 55,000 kilometres"
    assert C.slips("a declared value of 4120000 was lost") == "a declared value of INR 41,20,000/- was lost"
    assert C.slips("A. K. Pathak, Advocate, Advocate") == "A. K. Pathak, Advocate"
    # a city named twice in an address is not a slip
    assert C.slips("Pune, Pune District") == "Pune, Pune District"
    assert C.money_full("tyres ran from 42,000 to 55,000 kilometres") == \
        "tyres ran from 42,000 to 55,000 kilometres"


def test_dealer_as_a_modifier_is_not_turned_into_you():
    assert C.house_you("to hand over the dealer board and signage")[0] == \
        "to hand over the dealer board and signage"
    assert C.house_you("as per the Dealer Agreement the Dealer has")[0] == \
        "as per the Dealer Agreement you have"


def test_prior_notice_answer_given_as_a_sentence_reads_as_one():
    from core import fixtures as F
    t = D.to_text("recovery", dict(F.RECOVERY_FIXED))
    assert "pertains solely to this notice" not in t
    assert ("This notice pertains solely to the outstanding invoices set out in the statement of account "
            "and the amount/relief claimed herein does not include the dishonoured cheque no. 004512 "
            "issued against invoice CEAT/CH/2026/0298, which is the subject of our separate notice "
            "dated 20.06.2026.") in t


def test_a_percentage_line_keeps_its_percent_sign():
    t = text("price", _hosted_price(price_working="Percentage applied for this notice: 8"))
    assert "(a) Percentage applied for this notice: 8%." in t
    t = text("price", _hosted_price(prices=[], price_change_pct="8%"))
    assert "8%%" not in t and "by 8%," in t


def test_signature_drops_internal_remarks():
    t = text("price", _hosted_price(
        signatory_name="Sameer Khan, Senior Manager – Legal. Authority confirmed.",
        signatory_desig="Senior Manager – Legal"))
    assert "Authority confirmed" not in t
    assert t.count("Senior Manager – Legal") == 1


# ---------------------------------------------------------------------------
# Tester cases of 16.12.2026 (Brahmaputra, Konark, Shivneri, Sahyadri, Sandhu,
# Vindhya, Tapti, Malabar), cut down to the point each one tested.
def _chq(no, amt, memo, pres=""):
    return dict(no=no, date=memo, amt=amt, bank="Axis Bank, Guwahati", pres=pres, dis=memo,
                reason="Funds Insufficient", memo=memo, memo_recd=memo)


def _s138(**kw):
    from core import fixtures as F
    c = dict(F.S138_FIXED)
    c.update(kw)
    return c


def test_a_time_barred_cheque_is_left_out_not_the_whole_notice():
    from core import validate as V
    c = _s138(notice_date="2026-12-16", amount="985000",
              cheques=[_chq("772110", "300000", "2026-08-25"), _chq("772131", "385000", "2026-11-20"),
                       _chq("772140", "300000", "2026-11-26")])
    t = text("s138", c)
    assert "INR 6,85,000/-" in t
    # Round two: left out in silence. Now said, with the reason and the right reserved.
    assert "cheque no. 772110 dated" in t and "is not the subject of this notice" in t
    assert "returned unpaid vide bank memo dated 25.08.2026" in t and "from receipt of the bank's memo" in t and "expired on 24.09.2026" in t
    assert "reserves its right to recover it, together with interest, by civil proceedings" in t
    assert "The sum of INR 3,00,000/- covered by cheque no. 772110" in t
    assert "772110 |" not in t                     # not in the cheque table
    r = V.validate("s138", c)
    assert not r.blockers
    assert any("772110" in f[1] and "Left out" in f[1] for f in r.flags if f[0] == "crit")
    # all three late: nothing to draft on, so it still blocks
    late = _s138(notice_date="2026-12-16", cheques=[_chq("1", "100", "2026-08-01"), _chq("2", "100", "2026-08-02")])
    assert V.validate("s138", late).blockers


def test_cheque_notice_says_it_is_in_time_and_gives_each_presentation_date():
    c = _s138(notice_date="2026-12-16", amount="625000",
              cheques=[_chq("772104", "350000", "2026-11-24", "2026-11-18"),
                       _chq("772118", "275000", "2026-11-28", "2026-11-24")])
    t = text("s138", c)
    assert "were received by the Company on 24.11.2026 and 28.11.2026 respectively" in t
    assert "issued within 30 (thirty) days of such receipt" in t
    assert "Cheque No. | Presented on | Returned unpaid on" in t and "772104 | 18.11.2026" in t
    assert "Total |  | 6,25,000 |" in t


def test_an_llp_is_not_called_a_partnership_firm():
    c = _s138(noticee_type="Partnership + partners", noticee_name="M/s Brahmaputra Auto LLP",
              noticee_cin="AAH-7721", directors=[dict(name="Mr. A"), dict(name="Ms. B")])
    t = text("s138", c)
    assert "(LLPIN AAH-7721), are a limited liability partnership incorporated under the Limited " \
           "Liability Partnership Act, 2008" in t
    assert "designated partners" in t and "Designated Partner, M/s Brahmaputra Auto LLP" in t
    assert "Indian Partnership Act" not in t and "obligations of the said firm" not in t


def test_a_label_is_not_printed_as_the_dealing_paragraph():
    c = _s138(background="m/s Brahmaputra Auto LLP, Guwahati, Dealer Code CEAT/E/GHY/0318")
    t = text("s138", c)
    assert "That m/s" not in t
    assert "a dealer of the Company at Guwahati, under Dealer Code CEAT/E/GHY/0318." in t


def _konark(**kw):
    c = dict(noticee_type="Company + directors", noticee_name="M/s KONARK ROADLINES PRIVATE LIMITED",
             noticee_address="Plot N1/142, Nayapalli, Bhubaneswar 751015", directors=[dict(name="Mr. B. K. Nayak")],
             agreement_name="Transport Services Agreement", agreement_date="2025-04-15", clause_no="9.1 and 11.1",
             obligation="The Transporter was required to maintain, at its own cost, a goods-in-transit policy. "
                        "The Transporter was also not to sub-contract the services without consent.",
             breach_facts="The policy lapsed on 2026-10-31. A fire at the Transporter's godown on 2026-11-21 "
                          "destroyed goods with declared value 4120000. The internal email dated 2026-12-14 "
                          "also records that the Transporter sub-contracted the Raipur lanes.",
             cure_period="30 (THIRTY) days", amount="4120000",
             schedule=[dict(ref="KRL/2026/4411", date="2026-11-08", amt="4120000",
                            finding="lost in godown fire on 2026-11-21")],
             prior="No", signatory_name="Ramesh Iyer, General Manager – Legal",
             signatory_desig="General Manager – Legal", authority_confirmed=True, notice_date="2026-12-16")
    c.update(kw)
    return c


def test_a_loss_claim_is_not_called_dues_and_money_does_not_cure_the_breach():
    t = text("breach", _konark())
    assert "default in payment of outstanding dues" not in t
    assert "separate claim of INR 41,20,000/- (Rupees Forty One Lakh Twenty Thousand Only) for loss" in t
    assert "remedy/cure the aforesaid breaches within 30 (THIRTY) days from the date of receipt of this notice, " \
           "and for that purpose to:" in t
    assert "payment of it does not cure the breaches" in t
    assert "by paying to the Company" not in t and "pay to the Company the outstanding sum" not in t


def test_the_cure_undoes_the_breach_policy_produced_and_sub_contracting_stopped():
    # Round two: the cure for a lapsed policy and a sub-contract was "pay".
    t = text("breach", _konark())
    cure = t[t.index("remedy/cure the aforesaid breach"):t.index("Separately, and in addition")]
    assert "take out (or reinstate) the insurance cover" in cure and "produce to the Company a copy of the policy" in cure
    assert "stop the sub-contracting" in cure
    assert "INR" not in cure                       # money is not the cure
    assert "towards the loss caused to the Company by reason of the said breach" in t


def test_typed_cure_steps_are_used_as_given():
    c = _konark()
    c["cure_steps"] = "Take out the transit policy and produce it; end the Raipur sub-contract"
    t = text("breach", c)
    assert "(a)\ttake out the transit policy and produce it;" in t or "take out the transit policy and produce it; and" in t
    assert "end the Raipur sub-contract." in t


def test_a_payment_breach_is_cured_by_paying():
    c = _konark()
    c.update(obligation="make payment for all Products supplied within 30 days of the invoice",
             breach_facts="invoices of INR 7,90,500 remain unpaid", dues="790500")
    c.pop("amount", None)
    t = text("breach", c)
    assert "default in payment of outstanding dues of INR 7,90,500/-" in t
    assert "pay to the Company the outstanding sum of INR 7,90,500/-" in t
    assert "Separately, and in addition" not in t


def test_breach_notice_speaks_to_the_transporter_as_you():
    t = text("breach", _konark())
    assert "engaged in the business of transportation of goods" in t
    assert "The Transporter" not in t and "you were required to maintain, at your own cost" in t
    assert "You were also not to sub-contract" in t
    assert "breach of the said obligations" in t
    assert "internal email" not in t and "It has also come to the Company's notice that you sub-contracted" in t
    assert "declared value of INR 41,20,000/-" in t
    assert "lost in godown fire on 21.11.2026" in t and "2026-11-21" not in t
    assert "Ramesh Iyer\nGeneral Manager – Legal" in t


def test_reply_says_no_record_as_a_denial_and_answers_the_threat_to_sue():
    from core import validate as V
    from core import fixtures as F
    c = dict(F.CONSUMER_FIXED)
    c["paras"] = [dict(n="1", stance="Deny", text="CEAT internal record notes that the claimant runs a fleet. "
                                                  "No CEAT record found of any complaint dated 03.05.2026."),
                  dict(n="2", stance="", text="No reply called for. Para 2 is a statement of intention to sue.")]
    t = text("consumer", c)
    assert "No CEAT record found" not in t and "CEAT internal record" not in t
    assert "Our records show that your client runs a fleet." in t
    assert ("We have no record of any complaint dated 03.05.2026; the same is denied and your client is "
            "put to strict proof thereof.") in t
    assert "With reference to para 2 of the Said Notice, the same is merely a statement of your " \
           "client's intention and calls for no reply" in t
    assert not any("Para 2 has no stance" in b for b in V.validate("consumer", c).blockers)


def test_reply_opening_does_not_make_a_firm_reside_and_states_the_record_whole():
    from core import fixtures as F
    c = dict(F.CONSUMER_FIXED)
    c.update(client_name="M/s Shivneri Logistics, a proprietary concern of Mr. Dattatray Shinde",
             client_relation="Proprietary concern operating a fleet of goods carriages",
             client_address="Plot 14, Transport Nagar, Pune 411028", claim_date="2026-10-18",
             inspection="inspection report TS/PN/2026/118 dated 08.11.2026 records that 3 tyres were "
                        "accepted and 9 tyres were rejected",
             goodwill="the 9 rejected tyres are retained at the dealer's premises")
    t = text("consumer", c)
    assert "having its place of business at Plot 14" in t and "residing at" not in t
    assert "Proprietary concern operating" not in t
    assert "item was found inspection report" not in t
    assert "Inspection report TS/PN/2026/118 dated 08.11.2026 records that three tyres were accepted" in t
    assert "The items not accepted are accordingly not eligible" in t
    assert "we state that the nine rejected tyres are retained" in t


def test_figures_beside_money_words_are_written_as_money():
    t = C.slips("Invoice total is 660000, comprising tyre amount INR 5,94,000/-, service 9600, and "
                "CGST plus SGST 56400. Pune 411030; 12 tyres; in 2026; policy 445566.")
    assert "Invoice total is INR 6,60,000/-" in t and "service INR 9,600/-" in t
    assert "SGST INR 56,400/-" in t
    assert "Pune 411030" in t and "12 tyres" in t and "in 2026" in t and "policy 445566" in t


def _sahyadri(**kw):
    c = dict(noticee_type="Company + directors", noticee_name="M/s Sahyadri Wheels Private Limited",
             noticee_address="42/1180, Banerji Road, Kochi – 682018", directors=[dict(name="Mr. Joseph Mathew")],
             agreement_name="Dealership Agreement", agreement_date="2024-07-01", clause_no="16.2",
             subject_of="your appointment as dealer", ground="Convenience",
             notice_period="90 (ninety) days' written notice", deposit_held="250000", dues="318000",
             wind_down="pay all amounts then due", jurisdiction="Mumbai", prior="No",
             signatory_name="Meena Marar", signatory_desig="General Manager – Legal",
             authority_confirmed=True, notice_date="2026-12-16")
    c.update(kw)
    return c


def test_termination_for_convenience_refunds_the_deposit_and_runs_from_the_notice_period():
    from core import validate as V
    t = text("termination", _sahyadri())
    assert "by giving 90 (ninety) days' written notice, and has elected" in t
    assert "take effect on the expiry of 90 (ninety) days from the date of receipt of this notice" in t
    assert "Until the Effective Date, the Agreement shall continue" in t
    assert "shall be refunded to you at the final settlement of accounts" in t
    assert "appropriates" not in t and "INR 68,000" not in t
    # A jurisdiction paragraph only when the agreement or the inputs name a
    # place (decision of 23.12.2026): this case names Ernakulam
    assert ("Any legal proceedings arising out of or in connection with this notice shall be subject to the "
            "jurisdiction of the courts at Mumbai.") in t
    assert "None" not in t and "Kochi – 682018" in t.split("Noticee No. 2")[1].split("Sub:")[0]
    assert not V.validate("termination", _sahyadri()).blockers


def _sandhu(**kw):
    c = dict(noticee_type="Individual / sole proprietor", noticee_name="Mr. Harpreet Singh Sandhu",
             firm_name="M/s Trident Tyre Mart", noticee_address="Shop No. 7–8, Gill Road, Ludhiana 141003",
             dealer_code="CEAT/N/JAL/0229",
             cnd_right="CEAT registered trade marks, Reg. No. 302411. CEAT's website carries original product "
                       "descriptions and photographs belonging to the Company.",
             cnd_acts="At M/s Trident Tyre Mart on 28.11.2026, the fascia board read \"CEAT AUTHORISED DEALER\". "
                      "On 28.11.2026, a retreaded tyre bearing CEAT markings was bought.",
             cnd_stop="representing the shop as an authorised CEAT dealer\nremove the fascia board",
             cnd_cease_by="7 (SEVEN) days", cnd_undertaking="15 (FIFTEEN) days", prior="No",
             signatory_name="Meena Marar", signatory_desig="General Manager – Legal",
             authority_confirmed=True, notice_date="2026-12-16")
    c.update(kw)
    return c


def test_cease_and_desist_puts_the_testers_missing_lines_in():
    t = text("cnd", _sandhu())
    assert "Dealer Code" not in t
    assert "You are not an authorised dealer of the Company" in t
    assert "Copyright subsists in the said content" in t
    assert "has learnt that the following" not in t and "has learnt as follows. At M/s" in t
    assert "deliver up to the Company, or destroy" in t
    assert "Nothing in this notice objects to the resale of genuine CEAT tyres" in t
    assert "office and residential address" not in t and "carrying on business at Shop No." in t


def test_non_renewal_says_it_is_in_time_and_dates_the_handover():
    c = dict(noticee_type="Partnership + partners", noticee_name="M/s TAPTI WAREHOUSING LLP",
             noticee_address="Jalgaon 425003", directors=[dict(name="Mr. R. Patil")],
             agreement_name="Carrying and Forwarding Agent Agreement", agreement_date="2022-04-01",
             expiry_date="2027-03-31", clause_no="3.2", intent="Do not renew", notice_period="60 (sixty) days",
             wind_down="Clause 18.1(a): Hand over all goods then lying with the Agent within 30 (thirty) days;\n"
                       "Clause 18.1(e): Remove all signage.",
             prior="No", signatory_name="Meena Marar", signatory_desig="General Manager – Legal",
             authority_confirmed=True, notice_date="2026-12-16")
    t = text("renewal", c)
    assert "limited liability partnership" in t and "carrying and forwarding and warehousing" in t
    assert "stand expired by efflux of time on 31.03.2027" in t
    assert "the last date for giving such notice under Clause 3.2 being 30.01.2027" in t
    assert "Until 31.03.2027, the Agreement shall continue in force" in t
    assert "(a) hand over all goods then lying with you within 30 (thirty) days of expiry, that is, on or " \
           "before 30.04.2027 (Clause 18.1(a)); and" in t
    assert "(b) remove all signage (Clause 18.1(e))." in t


def test_force_majeure_two_events_estimate_and_cancellation_right():
    from core import fixtures as F  # noqa: F401
    c = dict(noticee_type="Company + directors", noticee_name="M/s MALABAR COACH WORKS LIMITED",
             noticee_cin="U35202KL2016PLC045512", noticee_address="Kozhikode – 673586",
             agreement_name="Supply Agreement", agreement_date="2025-04-01", clause_no="14",
             direction="CEAT is invoking it", fm_date="2026-12-12",
             fm_event="inundation following landfall of Cyclone Mithra; District Collector, Thane order "
                      "directing closure of industrial units",
             affected="its December 2026 deliveries", impact="Approximately 21 days from the date of the event, "
             "i.e. on or about 02.01.2027, comprising de-watering 5 days, trial runs 4 days; estimate subject to "
             "the Collector's order being lifted",
             quantities=[dict(period="December 2026", sched="900", done="0", pend="900",
                              due="14.12.2026 – 24.12.2026")],
             mitigation="salvage being carried out", relief="suspension of obligations actually prevented",
             fm_continue="If a Force Majeure event continues for more than 30 (thirty) days, the Buyer may cancel",
             prior="No", signatory_name="Meena Marar", signatory_desig="General Manager – Legal",
             authority_confirmed=True, notice_date="2026-12-16")
    t = text("fm", c)
    assert "a company incorporated under the Companies Act, 2013 (CIN U35202KL2016PLC045512)." in t
    assert "the following events occurred: inundation following landfall of Cyclone Mithra, and an order of " \
           "the District Collector, Thane directing closure" in t
    assert "| Delivery window" in t
    assert "de-watering" not in t
    assert "The Company presently estimates that normal operations will resume approximately 21 days" in t
    # round four: the estimate is stated once and referred back to
    assert "the event is not expected to continue for more than 30 (thirty) days" in t
    # a single relief runs into its lead sentence (final fix list, round four)
    assert "to confirm the following" not in t
    assert "In consequence, the Company records the suspension of obligations actually prevented." in t


def test_price_working_reads_as_a_letter():
    t = text("price", _hosted_price(
        reason="rubber/raw-material movement",
        price_working="Supply Agreement dated 01.10.2025, Clause 7.2: CRMI base is 100.00\n"
                      "Raw Material Index Sheet, month ended 30.11.2026: CRMI is 111.40",
        pre_orders="Clause 7.5: Orders accepted by the Supplier before the effective date shall be supplied "
                   "at the prevailing price."))
    assert "rubber and raw material movement" in t
    # round four: "Label under Clause N: value.", as CEAT's approved price notice lists it
    assert "(a) CRMI base under Clause 7.2: 100.00." in t
    assert "(b) CRMI for the month ended 30.11.2026: 111.40." in t and "Index Sheet" not in t
    assert "In terms of Clause 7.5, orders accepted by the Company before" in t
    assert "stand revised to the above extent only, with effect from 01.11.2026" in t


def test_recovery_uses_the_agreements_days_to_pay_and_flags_a_short_discount():
    from core import fixtures as F
    from core import validate as V
    c = dict(F.RECOVERY_FIXED)
    c.update(demand_days="15", notice_date="2026-12-16", discount_pct="10", discount_by="2026-12-21",
             mode="BY SPEED POST")
    assert "within 15 days from the date of receipt of this notice" in text("recovery", c)
    flags = [f[1] for f in V.validate("recovery", c).flags if f[0] == "crit"]
    # round four: the offer runs from receipt, so it is measured in days from receipt
    assert any("open for 5 day(s) from receipt" in f for f in flags) is False
    c["discount_by"] = "2026-12-19"
    flags = [f[1] for f in V.validate("recovery", c).flags if f[0] == "crit"]
    assert any("open for 3 day(s) from receipt" in f for f in flags)
    assert "within 3 (three) days of receipt of this notice" in text("recovery", c)


def test_internal_words_left_in_a_notice_are_flagged():
    from core import validate as V
    assert V.internal_words("see Highway_SOA.xlsx and the internal memo; Authority confirmed") == \
        ["Highway_SOA.xlsx", "internal memo", "Authority confirmed"]
    assert V.internal_words("the Company at www.ceat.com, Clause 4.1") == []


# ===================================================== round two (18 Dec) ===
# The testers' "outstanding gaps after round two". One test per gap.
def test_no_criminal_section_on_non_payment_alone():
    t = text("s138", S138_FIXED)
    assert "316(2)" not in t and "318(4)" not in t and "tainted with fraud" not in t
    r = text("recovery", RECOVERY_FIXED)
    assert "316(2)" not in r and "fraudulent intention" not in r and "civil as well as criminal" not in r
    assert "initiate appropriate legal proceedings against you" in r


def test_a_criminal_section_only_on_pleaded_facts():
    c = dict(S138_FIXED, dishonest_facts="the cheque was drawn on an account closed on 02.04.2026, two "
                                         "months before it was handed over")
    t = text("s138", c)
    assert "That the cheque was drawn on an account closed on 02.04.2026" in t
    assert "cheating punishable under Section 318(4) of the Bharatiya Nyaya Sanhita, 2023" in t
    assert "316(2)" not in t                                  # nothing was entrusted
    r = dict(RECOVERY_FIXED, dishonest_facts="the 86 tyres were consignment stock held for the Company, "
                                             "and were sold and the proceeds kept")
    t = text("recovery", r)
    assert "Section 316(2)" in t and "civil as well as criminal" in t


def test_an_unsupported_criminal_allegation_is_flagged():
    c = dict(BREACH_FIXED, breach_facts="you cheated the Company by diverting stock")
    assert "alleges a criminal offence" in flags("breach", c)


def test_the_deadline_takes_a_number_and_a_unit_only():
    from core.normalise import period
    assert period("Within 15 days of receipt of the notice") == "15 (FIFTEEN) days"
    assert period("48 hours") == "48 (FORTY-EIGHT) hours"
    assert period("twenty-one days") == "21 (TWENTY-ONE) days"
    assert period("please draft a notice in that manner") is None
    assert period("15 days, failing which we will sue") is None


def test_generic_deadline_is_never_pasted_in_raw():
    from core import fixtures as F
    c = dict(_generic(), gen_deadline="Within 15 days of receipt of the notice")
    t = text("generic", c)
    assert "within 15 (FIFTEEN) days from the date of receipt of this notice" in t
    assert "Within 15 days" not in t and "within Within" not in t
    c["gen_deadline"] = "as discussed with the dealer on the call"
    assert "A deadline is a number and a unit" in blockers("generic", c)
    assert "as discussed" not in text("generic", c)


def _generic(**kw):
    c = dict(noticee_type="Individual / sole proprietor", noticee_name="Mr. K. Raman",
             firm_name="M/s Nilgiri Tyre Centre", noticee_address="12 Mettupalayam Road, Coimbatore – 641043",
             gen_title="Return of equipment", gen_subject="Return of the Company's equipment",
             gen_facts="The Company lent you two tyre changers under the Equipment Loan Agreement dated "
                       "12.08.2023. The dealership was terminated on 30.11.2026.",
             gen_demand="return the two tyre changers", gen_deadline="15 days",
             gen_consequences="initiate appropriate legal proceedings", dealer_code="CEAT/S/CBE/0101",
             mode="BY SPEED POST", notice_date="2026-12-16", signatory_name="Meena Marar",
             signatory_desig="General Manager – Legal", authority_confirmed=True, prior="No")
    c.update(kw)
    return c


def test_force_majeure_rule_facts_conclusion_and_sub_clauses():
    from contract_fixtures import FM
    c = dict(FM, fm_notice_days="10", fm_notice_clause="14.2", fm_def_clause="14.1",
             fm_relief_clause="14.3", fm_mitigate_clause="14.4")
    t = text("fm", c)
    assert "Clause 14.2 of the Agreement requires notice to be given within 10 (ten) days" in t
    assert "This notice is therefore given within the time allowed by Clause 14.2." in t
    assert "within the meaning of Clause 14.1" in t and "in terms of Clause 14.3" in t
    assert "day(s)" not in t


def test_force_majeure_table_matches_the_part_claimed():
    from contract_fixtures import FM
    t = text("fm", FM)
    assert "Less: to be met from the Company's Halol plant |  |  | 120 |" in t
    assert "Affected by the event (claimed) |  |  | 520 |" in t
    assert "confined to the balance of 520 units" in t


def test_the_force_majeure_clause_is_read_sub_clause_by_sub_clause():
    from core import clauses as K
    from core.extract import Doc
    txt = ("14. Force Majeure\n14.1 “Force Majeure” means any event beyond the reasonable control of a Party.\n"
           "14.2 The affected Party shall give written notice to the other Party within 10 (ten) days of the "
           "occurrence of the event.\n14.3 The affected Party's obligations shall be suspended and the time "
           "for performance extended.\n14.6 If the event continues for more than 60 (sixty) days, either "
           "Party may terminate.\n15. Notices\n")
    m = K.fm_map([Doc(name="a", kind="text", text=txt, digest="x")], "14")
    assert m == {"definition": "14.1", "notice": "14.2", "notice_days": 10, "relief": "14.3", "continue": "14.6"}


def test_interest_is_worked_out_to_the_notice_date():
    c = dict(RECOVERY_FIXED, interest_from="from the due date of each invoice")
    t = text("recovery", c)
    assert "Days to 20.08.2026 | Interest (INR)" in t
    assert "CEAT/CH/2026/0251 | 1,62,500 | 12.05.2026 | 100 | 3,562" in t
    assert "The interest due as on 20.08.2026 is accordingly INR 13,930/-" in t


def test_termination_interest_from_the_dates_of_credit_is_worked_out_in_the_schedule():
    c = _hosted_termination(wind_down="pay the balance with interest at 12% per annum from the respective "
                                      "dates of credit within 15 days")
    t = text("termination", c)
    assert "Days to 22.09.2026 | Interest (INR)" in t
    assert re.search(r"Interest at 12% per annum on each sum, from its date to the date of this notice, "
                     r"amounts to INR [\d,]+/-", t)


def test_a_consumer_reply_names_the_act_and_the_provision():
    t = text("consumer", CONSUMER_FIXED)
    assert "is made under the Consumer Protection Act, 2019 (“the Act”)" in t
    assert "Section 2(10) of the Act" in t


def test_inspection_report_reference_is_not_stitched_in_as_the_finding():
    c = dict(CONSUMER_FIXED, inspection="inspection Report No. TS/AH/2026/77 dated 14.05.2026 — impact damage")
    t = text("consumer", c)
    assert "found inspection" not in t
    assert "Our Inspection Report No. TS/AH/2026/77 dated 14.05.2026 records impact damage" in t


def test_the_supplied_our_records_does_not_appear():
    body, _ = D.reply_voice("The supplied CEAT records show that the tyre was sold in 2024.")
    assert "supplied our" not in body and body.startswith("Our records show that")


def test_a_summary_does_not_reject_a_claim_partly_accepted():
    c = dict(CONSUMER_FIXED, inspection="2 tyres impact damaged; 1 tyre accepted for pro-rata replacement")
    t = text("consumer", c)
    assert "it is accordingly not eligible" not in t and "The claim is accordingly not eligible" not in t
    assert "items not accepted are accordingly not eligible" in t


def test_no_dealer_code_once_the_dealership_has_ended():
    t = text("termination", _hosted_termination())
    assert "(Dealer Code: CEAT/S/HYD/0342)" not in t and "(Dealer Code CEAT/S/HYD/0342)" not in t
    g = text("generic", _generic())
    assert "Dealer Code" not in g


def test_goods_held_are_the_companys_with_no_lien():
    c = _generic(stock_held="2 tyre changers valued at INR 1,10,000 and 86 tyres of consignment stock "
                            "valued at INR 4,12,000", stock_clause="9.2")
    t = text("generic", c)
    assert ("are, and remain, the property of the Company under Clause 9.2 of the Agreement: two tyre changers "
            "valued at INR 1,10,000/-") in t
    assert "and 86 tyres of consignment stock valued at INR 4,12,000/-" in t
    assert "have no lien over them, nor any other right to retain them" in t


def test_a_cap_in_the_papers_must_be_dealt_with_before_a_money_demand():
    c = dict(RECOVERY_FIXED, cap_clause="Clause 16.2: The aggregate liability of either Party shall not "
                                        "exceed the value of the order concerned.")
    assert "may cap, limit, exclude or time-bar" in blockers("recovery", c)
    c["cap_answer"] = "the clause limits damages, and this is a demand for the price of goods delivered"
    assert "may cap" not in blockers("recovery", c)
    t = text("recovery", c)
    assert "The Company has considered Clause 16.2 of the Agreement, which provides that “The aggregate" in t
    assert "That provision does not limit the present claim, because the clause limits damages" in t


def test_no_self_help_and_registrations_in_capitals_and_no_day_s():
    t = C.slips("failing which we will take steps to take back possession of the equipment at mh12ab1234 "
                "within 4 day(s)")
    assert "take back possession" not in t
    assert "initiate appropriate legal proceedings for recovery of possession of the equipment" in t
    assert "MH12AB1234" in t and "4 days" in t and "day(s)" not in t


def test_the_second_of_two_periods_takes_the_standard_default():
    c = _sandhu(cnd_cease_by="48 (FORTY-EIGHT) hours", cnd_undertaking="")
    t = text("cnd", c)
    assert "within 7 (SEVEN) days from the date of receipt of this notice" in t
    assert "[●" not in t.split("Yours faithfully")[0] or "period for the undertaking" not in t


def test_an_instruction_clears_a_blocker_and_stays_as_a_note():
    c = dict(RECOVERY_FIXED, cap_clause="Clause 16.2: The aggregate liability of either Party shall not "
                                        "exceed the value of the order concerned.")
    c["_narrative"] = "Clause 16.2 does not apply to the price of goods — proceed."
    r = validate("recovery", copy.deepcopy(c))
    assert not any("may cap" in b for b in r.blockers)
    assert any("Cleared on your instruction" in f for _, f in r.flags)


def test_an_override_typed_under_a_blocker_clears_it():
    from core import instructions as INS
    c = dict(RECOVERY_FIXED, cap_clause="Clause 16.2: The aggregate liability shall not exceed INR 1,00,000.")
    b = next(x for x in validate("recovery", copy.deepcopy(c)).blockers if "may cap" in x)
    c["_overrides"] = {INS.bkey(b): "Proceed — legal has confirmed the cap does not reach unpaid price"}
    assert validate("recovery", copy.deepcopy(c)).ok


def test_every_instruction_is_reported_back_never_dropped():
    c = dict(RECOVERY_FIXED, _narrative="Demand interest at 8% from the due date. Mention the meeting at "
                                        "Ludhiana on 14.07.2026 where the dealer admitted the dues.")
    fl = flags("recovery", c)
    assert "Instruction applied: “Demand interest at 8% from the due date.”" in fl
    assert "Your instruction “Mention the meeting at Ludhiana on 14.07.2026" in fl and "does not reflect it" in fl


def test_a_fact_with_despite_does_not_clear_a_check():
    from core import instructions as INS
    assert not INS.clears("Despite reminders dated 30.06.2026 the dealer has not paid.",
                          "The reminder of 30.06.2026 is after the due date.")


def test_the_only_letterhead_line_is_under_the_website_and_the_footer_has_no_running_title():
    # Round three: the testers asked for the black rule under www.ceat.com back
    # (the brass one under the whole letterhead had been taken out in round two).
    import io, docx as _docx
    d = _docx.Document(io.BytesIO(D.to_docx("recovery", copy.deepcopy(RECOVERY_FIXED))))
    bdrs = d.element.body.xpath(".//*[local-name()='pBdr']")
    assert len(bdrs) == 1
    assert bdrs[0].getparent().getparent().xpath("string(.)").strip() == "www.ceat.com"
    foot = " ".join(p.text for p in d.sections[0].footer.paragraphs)
    assert "Demand notice" not in foot and "—" not in foot and "Page" in foot


# ---- round two, recheck: what the second pass over the drafts found -----------

def test_entrusted_goods_are_breach_of_trust_not_never_intended_to_pay():
    r = dict(RECOVERY_FIXED, dishonest_facts="the 86 tyres were consignment stock held for the Company, "
                                             "and were sold and the proceeds kept")
    t = text("recovery", r)
    assert "dishonestly misappropriated, or converted to your own use, the Said Materials entrusted to you" in t
    assert "never intended to pay" not in t and "318(4)" not in t         # no deceit at the outset pleaded
    r["dishonest_facts"] += "; you had falsely represented that you held a bonded godown"
    t = text("recovery", r)
    assert "Section 316(2)" in t and "Section 318(4) of the said Sanhita" in t


def test_interest_from_the_invoice_dates_or_a_stated_date_is_worked_out():
    t = text("recovery", dict(RECOVERY_FIXED, interest_from="from the date of each invoice"))
    assert "The interest @ 8% p.a. from the date of each invoice, worked out" in t
    t = text("recovery", dict(RECOVERY_FIXED, interest_from="01.07.2026"))
    assert "from 01.07.2026, worked out to the date of this notice" in t
    fl = flags("recovery", dict(RECOVERY_FIXED, interest_from="last Diwali"))
    assert "could not be turned into a date" in fl
    fl = flags("recovery", dict(RECOVERY_FIXED, interest_from=""))
    assert fl.count("start date") == 1                         # said once, not twice


def test_a_period_given_in_the_instructions_is_applied():
    c = dict(BREACH_FIXED, cure_period="as discussed on the call", _narrative="Give them 7 days to cure the breach.")
    r = validate("breach", c)
    assert r.ok and c["cure_period"] == "7 (SEVEN) days"
    assert any("‘Cure period’ set to 7 (SEVEN) days" in f for _, f in r.flags)
    assert "within 7 (SEVEN) days from the date of receipt of this notice" in text("breach", c)
    c = dict(BREACH_FIXED, _narrative="Give them 7 days to cure the breach.")
    validate("breach", c)
    assert c["cure_period"] == "15 (FIFTEEN) days"              # a proper answer is never replaced
    c = _sandhu(cnd_cease_by="", cnd_undertaking="",
                _narrative="They must stop within 48 hours and give a written undertaking within 7 days.")
    validate("cnd", c)
    assert (c["cnd_cease_by"], c["cnd_undertaking"]) == ("48 (FORTY-EIGHT) hours", "7 (SEVEN) days")


def test_a_period_typed_under_its_blocker_is_applied():
    from core import instructions as INS
    c = dict(BREACH_FIXED, cure_period="as discussed on the call")
    bs = validate("breach", copy.deepcopy(c)).blockers
    c["_overrides"] = {INS.bkey(b): "Go ahead anyway, the dealer agreed 10 days on the call." for b in bs}
    r = validate("breach", c)
    assert r.ok and not r.blanks and c["cure_period"] == "10 (TEN) days"


def test_a_loss_entered_as_dues_is_still_called_a_loss():
    c = _konark(dues="340000", breach_facts="The policy lapsed on 2026-10-31 and the Company has suffered a loss "
                                            "of INR 3,40,000 on tyres damaged while uninsured.")
    c.pop("amount", None)
    t = text("breach", c)
    assert "for loss caused by the breach" in t and "being the dues outstanding" not in t


def test_no_follow_ups_are_asserted_that_are_not_on_record():
    t = text("breach", _konark())
    assert "Despite the Company's follow-ups" not in t
    assert "The breach subsists." in t or "The said breaches subsist as on the date of this notice." in t


def test_self_help_after_and_keeps_the_sentence_whole():
    t = C.slips("the Company shall be constrained to terminate the Agreement and we will take steps to take "
                "back possession of the stock")
    assert "terminate the Agreement and initiate appropriate legal proceedings for recovery of possession" in t


def test_one_late_cheque_and_one_invoice_read_in_the_singular():
    c = _s138(notice_date="2026-12-16", amount="685000",
              cheques=[_chq("772110", "300000", "2026-08-25"), _chq("772131", "385000", "2026-11-20")],
              invoices=[dict(no="INV/1", date="2026-08-01", amt="685000")])
    t = text("s138", c)
    assert "concerns the dishonoured cheque set out below, for INR 3,85,000/-." in t
    assert "also issued against the said invoice," in t
    assert "returned unpaid vide bank memo dated 25.08.2026, is not the subject" in t
    assert "against the invoice set out above" in t


def test_none_in_the_instructions_is_applied_or_contradicted():
    from core import instructions as INS

    class R:
        flags = []
    INS.ledger({"_narrative": "Prior notices: None sent to this dealer"}, "The Company supplied goods.", R)
    assert "nothing to include" in R.flags[-1][1]
    INS.ledger({"_narrative": "No interest is to be claimed."}, "Interest at 8% is claimed.", R)
    assert R.flags[-1][0] == "warn" and "says there is none" in R.flags[-1][1]


def test_the_act_paragraph_says_no_more_than_is_so():
    t = D.governing_act_para({}, "Inspection executed on 03.08.2026; wear normal")
    assert "is in substance a claim under the Consumer Protection Act, 2019" in t
    assert "lies only" not in t and "inspection having found" not in t        # "executed" is not a cut
    t = D.governing_act_para({}, "manufacturing defect found in one tyre, replacement offered", part=True)
    assert "Save as to the items the Company has accepted, no such defect" in t


def test_the_consequences_clause_is_not_mistaken_for_the_obligation():
    c = dict(BREACH_FIXED, consequences="terminate the Agreement under Clause 19 and proceed under Clause 21")
    assert "The facts rely on Clause(s) 19" not in flags("breach", c)


def test_non_renewal_uses_the_template_wording_without_a_drift_note():
    from contract_fixtures import REN
    c = dict(REN, intent="Do not renew")
    t = text("renewal", c)
    assert "does not intend to renew the Agreement, which shall accordingly stand expired by efflux of time" in t
    assert "expired/terminated" not in t
    assert "Template drift" not in flags("renewal", c)


# ---- round two, independent review: each finding pinned -----------------------

def test_a_no_answer_is_never_printed_as_fact():
    for v in ("No", "No such facts", "No, ordinary default", "None known", "N/A"):
        t = text("recovery", dict(RECOVERY_FIXED, dishonest_facts=v))
        assert "318(4)" not in t and "civil as well as criminal" not in t and "These facts show" not in t
        assert not blockers("recovery", dict(RECOVERY_FIXED, dishonest_facts=v))
    assert "property of the Company" not in text("generic", _generic(stock_held="No"))
    c = dict(RECOVERY_FIXED, cap_clause="Clause 16.2: The aggregate liability shall not exceed INR 1,00,000.",
             cap_answer="N/A")
    assert "may cap" in blockers("recovery", c) and "because N/A" not in text("recovery", c)
    assert "to N/A" not in text("breach", _konark(cure_steps="N/A"))


def test_a_fact_sharing_a_number_or_date_does_not_clear_a_statutory_check():
    from core import fixtures as F
    c = dict(F.S138_FIXED, notice_date="2026-08-25")
    assert validate("s138", copy.deepcopy(c)).blockers
    for s in ("Go ahead and give them 30 days to pay.",
              "We are aware the dealer shifted premises on 20.06.2026.",
              "The dealer deliberately stopped answering calls after the cheque 004512 bounced."):
        assert validate("s138", dict(copy.deepcopy(c), _narrative=s)).blockers, s


def test_a_note_under_a_check_must_say_go_ahead():
    from core import fixtures as F, instructions as INS
    c = dict(F.S138_FIXED, notice_date="2026-08-25")
    b = validate("s138", copy.deepcopy(c)).blockers[0]
    for txt in ("Do not proceed — wait for legal", "why is this blocked?", "no"):
        r = validate("s138", dict(copy.deepcopy(c), _overrides={INS.bkey(b): txt}))
        assert not r.ok and any("does not say to go ahead" in f for _, f in r.flags), txt
    r = validate("s138", dict(copy.deepcopy(c), _overrides={INS.bkey(b): "Proceed: legal accepts the risk"}))
    assert r.ok and r.cleared and r.cleared[0][0] == b


def test_the_breach_sum_is_the_stated_total_not_the_last_invoice():
    t = text("breach", BREACH_FIXED)
    assert "outstanding dues of INR 7,90,500/-" in t and "INR 1,94,000/- (Rupees" not in t
    c = dict(BREACH_FIXED, breach_facts="invoice A outstanding INR 1,00,000\ninvoice B outstanding INR 2,00,000")
    assert "outstanding sum of INR" not in text("breach", c)


def test_cheque_numbers_in_a_list_stay_numbers():
    t = C.slips("The sum of INR 4,00,000/- covered by cheque nos. 772110 and 772120, also issued")
    assert "cheque nos. 772110 and 772120" in t
    assert not C.lint("The sum of INR 4,00,000/- covered by cheque nos. 772110 and 772120.")


def test_the_cure_is_read_from_what_the_words_mean():
    t = text("breach", _konark(obligation="The Dealer shall adhere to the Company's pricing policy.",
                               breach_facts="The Dealer sold below the minimum price.", amount="", schedule=[]))
    assert "insurance cover" not in t
    t = text("breach", _konark(obligation="The Dealer shall sell the Products only within the assigned territory.",
                               breach_facts="The Dealer sold 400 tyres in Pune.", amount="", schedule=[]))
    assert "sub-contracting" not in t and "confine your sales to the territory" in t
    t = text("breach", _konark(obligation="The Transporter shall maintain a goods-in-transit policy and pay the "
                                          "premium on time.", dues="4120000", amount=""))
    assert "default in payment" not in t and "for loss caused by the breach" in t


def test_the_agreement_is_read_clause_by_clause():
    from core import clauses as K
    from core.extract import Doc
    agr = ("7.1 Payment must be made within 30 days of the date of each invoice.\n7.2 The credit limit of the "
           "Dealer shall not exceed INR 10,00,000 at any time.\n16. Limitation of Liability\n16.1 Neither Party "
           "shall be liable for any indirect or consequential loss.\n16.2 The aggregate liability of either Party "
           "under this Agreement\nshall not exceed the value of the order concerned.\n9.1 Title to the Products "
           "shall vest in the Dealer upon delivery.\n")
    d = [Doc(name="a", kind="text", text=agr, digest="x")]
    lim = K.limits(d)
    assert lim[0] == ("16.2", "The aggregate liability of either Party under this Agreement shall not exceed the "
                              "value of the order concerned.")
    assert not any(c in ("7.1", "7.2", "16") for c, _ in lim)
    assert K.title_clause(d) is None


def test_a_refused_claim_is_not_read_as_accepted():
    assert not D.part_accepted({}, "impact damage; claim not accepted")
    assert not D.part_accepted({}, "cut on the sidewall, not covered; no pro-rata allowed")
    assert D.part_accepted({}, "1 tyre accepted for pro-rata replacement; 2 rejected")


def test_a_late_force_majeure_notice_does_not_state_its_own_lateness():
    from contract_fixtures import FM
    c = dict(FM, fm_notice_days="10", fm_notice_clause="14.2", notice_date="2026-08-25")
    assert "requires notice to be given within" not in text("fm", c)
    assert any(s == "crit" and f.startswith("LATE:") for s, f in validate("fm", copy.deepcopy(c)).flags)


def test_suspended_despatch_is_not_stock_met():
    from contract_fixtures import FM
    c = dict(FM, mitigation="despatch of 400 units from the Nashik plant is suspended until the water recedes")
    assert "will be met from" not in text("fm", c)


def test_visiting_to_collect_is_a_request_not_self_help():
    assert C.slips("permit the Company's representatives to visit your premises and collect the display material") \
        == "permit the Company's representatives to visit your premises and collect the display material"
    assert "take back possession" in C.slips("You shall allow the Company to take back possession of the stock.")
    assert C.slips("The Company will enter your premises and seize the stock.") == \
        "The Company will initiate appropriate legal proceedings to recover the stock."
    assert C.slips("registered as 12 of 2026") == "registered as 12 of 2026"


def test_a_period_is_taken_only_where_the_sentence_ties_it_to_the_field():
    from core import instructions as INS
    c = {"_narrative": "The breach was not remedied for 3 months despite reminders; give them 15 days to cure."}
    INS.apply_periods("breach", c)
    assert c["cure_period"] == "15 (FIFTEEN) days"
    c = {"_narrative": "The credit was 30 days from invoice."}
    INS.apply_periods("generic", c)
    assert "gen_deadline" not in c


def test_a_reply_denying_cheating_is_not_flagged_as_alleging_it():
    c = copy.deepcopy(CONSUMER_FIXED)
    c["paras"] = list(c.get("paras") or []) + [dict(n="9", stance="Deny",
                                                    text="It is denied that the Company cheated your client.")]
    assert "alleges a criminal offence" not in flags("consumer", c)


def test_facts_are_not_read_as_leave_out_instructions():
    from core import instructions as INS

    class R:
        flags = []
    INS.ledger({"_narrative": "The dealer never paid invoice CEAT/CH/2026/0251."},
               "Invoice CEAT/CH/2026/0251 is unpaid.", R)
    assert "asked for something to be left out" not in R.flags[-1][1]
    assert INS.sentences("Demand only the balance after cheque No. 772110 was returned.") == \
        ["Demand only the balance after cheque No. 772110 was returned."]


def test_the_stated_credit_period_is_used_throughout():
    c = dict(RECOVERY_FIXED, interest_from="from the due date of each invoice",
             relationship="Appointed as an authorised CEAT dealer on 01.04.2022, purchasing Goods on credit with "
                          "payment due within 45 days from the date of each invoice.")
    t = text("recovery", c)
    assert "assurance of payment within 45 (forty-five) days" in t and "within 30 days from the date of invoice" not in t
    assert "(45 days from its date, as stated above)" in t


def test_clear_and_calendar_days_are_kept_as_said():
    from core.normalise import period
    assert period("7 clear days") == "7 (SEVEN) clear days"
    assert period("15 calendar days") == "15 (FIFTEEN) calendar days"
    assert D.undertaking_default("7 (SEVEN) working days") == "15 (FIFTEEN) days"


# ---- legal gaps, round three ("gaps open in legal.docx") ---------------------

def _docx_xml(kind, case):
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(D.to_docx(kind, copy.deepcopy(case))))
    return z.read("word/styles.xml").decode(), z.read("word/document.xml").decode()


def test_the_notice_file_names_times_new_roman_in_its_defaults_and_normal_style():
    styles, doc = _docx_xml("recovery", RECOVERY_FIXED)
    dd = re.search(r"<w:docDefaults>.*?</w:rPrDefault>", styles, re.S).group(0)
    assert 'w:ascii="Times New Roman"' in dd and 'w:hAnsi="Times New Roman"' in dd and 'w:val="22"' in dd
    normal = re.search(r'<w:style [^>]*w:styleId="Normal".*?</w:style>', styles, re.S).group(0)
    assert 'w:ascii="Times New Roman"' in normal
    assert "Georgia" not in styles + doc


def test_the_rule_sits_under_www_ceat_com_black_one_and_a_half_point_six_point_gap():
    _, doc = _docx_xml("s138", S138_FIXED)
    i = doc.find(">www.ceat.com<")
    p = doc[doc.rfind("<w:p>", 0, i):i]
    assert '<w:bottom w:val="single" w:sz="12" w:space="6" w:color="000000"/>' in p
    assert p.index("<w:pBdr>") < p.index("<w:spacing") < p.index("<w:jc")        # schema order
    assert "CIN:" not in p                                         # the website is a line of its own


def test_the_sign_off_is_as_each_types_approved_template_has_it():
    assert T.faithfully("recovery") and T.faithfully("consumer")
    assert T.faithfully("termination") and T.faithfully("cnd")
    for k in ("s138", "breach", "fm", "price", "renewal", "generic"):
        assert not T.faithfully(k), k
    assert "Yours faithfully,\nFor CEAT Limited" in text("recovery", RECOVERY_FIXED)
    t = text("s138", S138_FIXED)
    assert "Yours faithfully" not in t and "For CEAT Limited" in t
    assert "Yours faithfully" not in text("fm", FM) and "Yours faithfully" not in text("renewal", REN)


def test_force_majeure_table_claims_only_the_part_the_facts_say_is_prevented():
    c = dict(FM, mitigation="insurer surveyor appointed",
             quantities=[dict(period="December 2026", sched="2400", done="0", pend="2400",
                              due="14.12.2026 – 24.12.2026")],
             affected="Its December 2026 delivery obligation of 2,400 tyres is affected. Of these, 1,500 tyres "
                      "can be met from the Nashik plant and only 900 tyres of size 11R22.5 16PR are prevented.")
    t = text("fm", c)
    assert "Less: to be met from the Company's Nashik plant |  |  | 1,500 |" in t
    assert "Affected by the event (claimed) |  |  | 900 |" in t
    assert "performing its December" not in t                    # a sentence with its own verb stands alone
    # "not affected" is not a claim
    c["affected"] = "Of 2,400 tyres, 900 tyres are not affected."
    assert "(claimed) |  |  | 900" not in text("fm", c)


def test_a_delivery_window_keeps_both_dates_however_it_arrives():
    from core.normalise import _rows
    from core import freetext as F
    from core.words import fmt_window
    assert _rows("quantities", [dict(due="14.12.2026 – 24.12.2026")])[0]["due"] == "2026-12-14 – 2026-12-24"
    assert fmt_window("2026-12-14 – 2026-12-24") == "14.12.2026 – 24.12.2026"
    assert fmt_window("2026-12-14") == "14.12.2026"
    rows_ = F._rows_from_lines("December 2026 | 2400 | 0 | 2400 | 14.12.2026 to 24.12.2026",
                               ["period", "sched", "done", "pend", "due"])
    assert rows_[0]["due"] == "2026-12-14 – 2026-12-24"
    c = dict(FM, quantities=[dict(period="December 2026", sched="10", done="0", pend="10",
                                  due="2026-12-14 – 2026-12-24")])
    t = text("fm", c)
    assert "Delivery window" in t and "14.12.2026 – 24.12.2026" in t


_FM_AGREEMENT = """14. Force Majeure
14.1 "Force Majeure" means any event beyond the reasonable control of the affected Party, including flood.
14.2 The Party affected by Force Majeure shall give written notice to the other Party within 10 (ten) days of the occurrence of the event.
14.3 During the Force Majeure period, the affected Party's obligations shall be suspended to the extent they are prevented.
14.4 The affected Party shall use all reasonable endeavours to mitigate the effect of the Force Majeure event.
14.5 Force Majeure shall not excuse any obligation to pay money due for Products already delivered.
14.6 If the Force Majeure event continues for more than 30 (thirty) days, the Buyer may cancel the affected quantities.
14.7 The affected Party shall notify the other Party within 3 (three) days of the Force Majeure event coming to an end.
"""


def test_force_majeure_money_already_due_and_notice_when_the_event_ends():
    from core import clauses as K
    from core.extract import Doc
    docs = [Doc(name="agreement.txt", text=_FM_AGREEMENT)]
    m = K.fm_map(docs, "14")
    assert m["payment"] == "14.5" and m["end_notice"] == "14.7" and m["end_days"] == 3
    assert m["notice"] == "14.2" and m["notice_days"] == 10 and m["continue"] == "14.6"
    found = A._clause_facts("fm", dict(FM), docs, A.Found())
    assert found.values["fm_payment_clause"] == "14.5" and found.values["fm_end_clause"] == "14.7"
    t = text("fm", dict(FM, **found.values))
    assert "in terms of Clause 14.7, will notify you within 3 (three) days of the said event coming to an end" in t
    assert "In terms of Clause 14.5, the said event does not excuse any obligation to pay money already due" in t
    t0 = text("fm", FM)
    assert "14.5" not in t0 and "coming to an end" not in t0          # nothing without the clause


def test_cease_and_desist_cites_the_approved_trade_mark_sections_on_their_facts():
    t = text("cnd", _sandhu())
    assert "Section 29(1) and Section 29(2)(c)" in t and "Section 29(6)" in t
    assert "Section 27(2) of the Trade Marks Act, 1999" in t
    assert "Section 135 of the Trade Marks Act, 1999" in t
    assert "within the meaning of Section 134(2) of the Trade Marks Act, 1999" in t
    assert "Section 103" not in t and "316(2)" not in t          # no counterfeit or false mark on these facts
    assert "Copyright Act" not in t                               # not in CEAT's approved template
    # one paragraph, as in the approved notice, not split at its sentences
    p29 = next(p for p in t.split("\n\n") if "Section 29(1)" in p)
    assert "Section 29(6)" in p29
    f = text("cnd", _sandhu(cnd_acts="On 28.11.2026 the investigator bought two counterfeit tyres bearing the "
                                     "CEAT mark at the shop; they are not manufactured by the Company."))
    assert "Section 103" in f and "Section 104" in f and "Section 105" in f and "Section 316(2)" in f
    assert "lodge a criminal complaint" in f
    n = text("cnd", _sandhu(cnd_acts="The shop sells tyres that are not counterfeit, under the name SEAT, "
                                     "deceptively similar to CEAT."))
    assert "Section 29(1)" not in n and "Section 27(2)" in n and "Section 103" not in n


def test_a_cease_and_desist_for_a_right_that_is_not_a_trade_mark_cites_nothing():
    t = text("cnd", _sandhu(cnd_right="Confidential dealer pricing information under the Dealership Agreement"))
    assert "Trade Marks Act" not in t and "Section 1" not in t


def test_non_renewal_says_the_goods_lying_with_them_are_the_companys():
    c = dict(REN, intent="Do not renew", stock_held="", wind_down=(
        "Clause 18.1(a): You shall hand over to the Company or its nominee all goods of the Company then "
        "lying with it, within 30 days;\nClause 18.1(b): The Agent shall hand over all records."))
    t = text("renewal", c)
    assert "All goods of the Company lying with you are, and remain, the property of the Company" in t
    assert "no lien over them" in t
    assert "you shall" not in t.lower() and "lying with it" not in t
    assert "hand over to the Company or its nominee all goods of the Company then lying with you" in t
    c["stock_held"] = "312 tyres of consignment stock valued at INR 18,40,000"
    assert "The following goods in your possession are, and remain, the property of the Company" in \
        text("renewal", c)


def test_agreement_titles_keep_small_words_in_lower_case():
    from core import freetext as F
    assert C.title_case("Carrying And Forwarding Agent Agreement") == "Carrying and Forwarding Agent Agreement"
    assert C.title_case("CARRYING AND FORWARDING AGENT AGREEMENT") == "Carrying and Forwarding Agent Agreement"
    assert C.title_case("C&F Agent Agreement with LLP") == "C&F Agent Agreement with LLP"
    t = text("renewal", dict(REN, agreement_name="Carrying And Forwarding Agent Agreement"))
    assert "Carrying And" not in t and "Carrying and Forwarding Agent Agreement" in t


def test_a_cap_clause_given_only_as_a_number_is_named_not_quoted_empty():
    for cc in ("14.3", "Clause 14.3", "Cl. 14.3"):
        p = D.cap_para(dict(cap_clause=cc, cap_answer="the cap excludes wilful default"))
        assert "“”" not in p and p.startswith("The Company has considered Clause 14.3 of the Agreement.")
    p = D.cap_para(dict(cap_clause="Cl. 14.3 – liability shall not exceed INR 5 lakh", cap_answer="it excludes fraud"))
    assert "which provides that “liability shall not exceed INR 5 lakh”" in p
    p = D.cap_para(dict(cap_clause="30 days after delivery no claim shall lie", cap_answer="it excludes fraud"))
    assert "Clause 30" not in p


def test_an_empty_quotation_or_a_table_that_is_not_there_is_critical(monkeypatch):
    c = _konark(cap_clause="14.3", cap_answer="the cap excludes wilful default")
    r = validate("breach", copy.deepcopy(c))
    assert not any("empty quotation" in f for _, f in r.flags)
    # forced: a quotation that did not fill, and a pointer to a table that is not there
    monkeypatch.setattr(D, "cap_para", lambda case: "The Company has considered Clause 14.3, which provides "
                                                    "that “”. The figures are in the demands table.")
    r = validate("breach", copy.deepcopy(c))
    crit = [f for sev, f in r.flags if sev == "crit"]
    assert any("empty quotation marks" in f for f in crit)
    assert not any("no table" in f for f in crit)                  # the breach notice has its Schedule
    r = validate("generic", copy.deepcopy(_generic()))
    crit = [f for sev, f in r.flags if sev == "crit"]
    assert any("demands table" in f and "no table" in f for f in crit)


def test_consumer_reply_pointing_to_a_demands_table_answers_the_demands_below():
    c = copy.deepcopy(CONSUMER_FIXED)
    if not c.get("paras"):
        pytest.skip("fixture has no para-wise answers")
    c["paras"][0] = dict(c["paras"][0], stance="Deny",
                         text="The remaining demands are addressed separately in the demands table.")
    t = text("consumer", c)
    assert "demands table" not in t and "addressed separately" not in t
    if any(len(str(x.get("d") or "")) > 3 for x in c.get("demands") or []):
        assert "dealt with below" in t and ("demand" in t.split("dealt with below", 1)[1])
    r = validate("consumer", copy.deepcopy(c))
    assert not any("no table" in f for _, f in r.flags)


def test_the_third_person_becomes_you_only_where_it_is_the_subject():
    assert C.house_you("The money outstanding from the dealer is nil.")[0] == "The money outstanding from you is nil."
    assert C.house_you("The dealer replied on 27.11.2026 that he would attend to this.")[0] == \
        "You replied on 27.11.2026 that you would attend to this."
    assert C.house_you("The Dealer holds the equipment as a bailee.")[0] == "You hold the equipment as a bailee."
    assert C.house_you("The dealer said the manager was away and he would call.")[0] == \
        "You said the manager was away and he would call."              # "he" is the manager
    assert C.house_you("Mr. R. Selvakumar replied that he would attend.")[0] == \
        "Mr. R. Selvakumar replied that he would attend."
    assert C.house_you("The Dealer's account shows dues.")[0] == "Your account shows dues."


def test_a_return_demand_carries_the_asset_codes_and_serial_numbers():
    c = _generic(gen_facts="The equipment at the premises consists of Wheel aligner, 3D camera type, asset code "
                           "CL/EQ/2023/0447, serial no. WA-3307-K, book value 385000; Wheel balancer, automatic, "
                           "asset code CL/EQ/2023/0448, serial no. WB-1142-K, book value 120000.",
                 gen_demand="return the wheel aligner and the wheel balancer")
    t = text("generic", c)
    # round four: the equipment is set out once, in the Schedule after the signature
    assert "The equipment to be returned is identified in the Schedule." in t
    assert "The equipment at the premises is as set out in the Schedule." in t
    assert "1 | Wheel aligner, 3D camera type | CL/EQ/2023/0447 | WA-3307-K | 3,85,000" in t
    assert "| Total |  |  | 5,05,000" in t
    # a demand that already names the codes is left as it is
    c["gen_demand"] = "return the wheel aligner (asset code CL/EQ/2023/0447)"
    assert "identified in the Schedule" not in text("generic", c)


def test_the_honorific_comes_from_the_case_and_is_never_guessed():
    c = _generic(noticee_name="R. Selvakumar",
                 gen_facts="On 27.11.2026, Mr. R. Selvakumar replied that he would attend to this.")
    t = text("generic", c)
    assert "\nMr. R. Selvakumar\n" in t
    assert not any("No Mr." in f for _, f in validate("generic", copy.deepcopy(c)).flags)
    c["gen_facts"] = "On 27.11.2026, the proprietor replied that the machines would be returned."
    t = text("generic", c)
    assert "\nR. Selvakumar\n" in t and "Mr. R. Selvakumar" not in t
    assert any("No Mr. / Ms. / Mrs. before “R. Selvakumar”" in f
               for _, f in validate("generic", copy.deepcopy(c)).flags)


# ================================================ final fix list, round four ===
# The testers' run of 21.12.2026, rebuilt as cases (core/fixtures_round4.py).
from core import fixtures_round4 as R4                          # noqa: E402


def _r4(name, **kw):
    kind, case = R4.CASES[name]
    c = copy.deepcopy(case)
    c.update(kw)
    return kind, c


def _r4_text(name, **kw):
    return text(*_r4(name, **kw))


def _r4_notes(name, **kw):
    kind, c = _r4(name, **kw)
    notes = []
    D.build(kind, c, notes)
    return " | ".join(notes)


def _r4_flags(name, level=None, **kw):
    kind, c = _r4(name, **kw)
    return " | ".join(f for k, f in validate(kind, c).flags if level is None or k == level)


@pytest.mark.parametrize("name", sorted(R4.CASES))
def test_round_four_tester_defects_are_gone_and_approved_wording_stays(name):
    t = _r4_text(name)
    left = [b for b in R4.BAD.get(name, []) if b in t]
    assert not left, f"{name}: still prints {left}"
    lost = [k for k in R4.KEEP.get(name, []) if k not in t]
    assert not lost, f"{name}: approved wording lost {lost}"


# ---- B: one finishing pass -------------------------------------------------
def test_one_name_for_ceat_after_paragraph_one():
    for name in ("fm", "breach", "renewal", "generic"):
        body = _r4_text(name).split("(“the Company”)", 1)[1].split("For CEAT Limited")[0]
        assert "CEAT Limited" not in body and "CEAT LIMITED" not in body, name
    t = _r4_text("generic")
    assert "(a) The Company and M/s NILGIRI TYRE CENTRE" in t
    assert "pay the Company the written down book value" in t
    # brand uses stay
    assert "CEAT logo" in _r4_text("cnd") and "genuine CEAT tyres" in _r4_text("cnd")


def test_consumer_reply_speaks_as_we():
    t = _r4_text("consumer")
    assert "We accepted three tyres as manufacturing defects" in t
    assert "CEAT's inspection" not in t and "CEAT accepted" not in t and "CEAT disputes" not in t


def test_finish_pass_house_style():
    f = lambda s: C.finish(s, "breach").replace("\u2019", "'")
    assert f("3 Tyres were accepted.") == "Three tyres were accepted."
    assert f("That Noticee No. 1 has paid.") == "That Noticee No. 1 has paid."
    assert f("90 (ninety) days written notice") == "90 (ninety) days' written notice"
    assert f("28 nos, and 46 nos.") == "28 nos., and 46 nos."
    assert f("8420 tyres under cheque no. 772118") == "8,420 tyres under cheque no. 772118"
    assert f("approx. 240 units") == "approximately 240 units"
    assert f("in place and appears working") == "in place and appearing to be in working order"
    # quoted words are the other side's and stay as they were
    assert "“3 year warranty as per CEAT policy”" in C.finish("the words \"3 year warranty as per CEAT policy\"", "cnd")


def test_smart_quotes_and_the_designation_dash():
    t = D.to_text(*_r4("cnd"))
    assert "“CEAT AUTHORISED DEALER”" in t and "\"CEAT" not in t
    assert "General Manager – Legal" in t and "General Manager - Legal" not in t


def test_a_sole_noticee_is_not_noticee_no_1():
    for name in ("fm", "price"):
        t = _r4_text(name)
        assert "Noticee No. 1" not in t, name
    assert "2. That you, M/s MALABAR COACH WORKS LIMITED, are a company" in _r4_text("fm")
    # with directors named, the numbering stays
    assert "That you Noticee No. 1, M/s SAHYADRI WHEELS PRIVATE LIMITED" in _r4_text("termination")


def test_internal_wording_is_a_critical_flag():
    facts = R4.generic["gen_facts"] + "\n(j) The exact handover place is TBD"
    assert "internal wording: “TBD”" in _r4_flags("generic", "crit", gen_facts=facts)
    assert "internal wording" not in _r4_flags("generic")


# ---- A: jurisdiction only where the approved samples carry it ---------------
def test_jurisdiction_paragraph_where_a_place_is_named():
    # s138 never; termination and breach when the agreement or the inputs name
    # a place (decision of 23.12.2026); recovery, cnd and generic as before
    assert "subject to the jurisdiction of the courts" not in _r4_text("s138", jurisdiction="Mumbai")
    assert "no jurisdiction paragraph" in _r4_notes("s138", jurisdiction="Mumbai")
    for name in ("breach", "termination"):
        assert "subject to the jurisdiction of the courts at Mumbai" in _r4_text(name, jurisdiction="Mumbai"), name
        assert "jurisdiction of the courts" not in _r4_text(name, jurisdiction=""), name
    assert "template has no jurisdiction paragraph" in _r4_notes("termination")
    for name in ("recovery", "cnd", "generic"):
        assert "subject to the jurisdiction of the courts" in _r4_text(name), name


# ---- C: force majeure ---------------------------------------------------------
def test_fm_event_order_and_estimate():
    t = _r4_text("fm")
    # the verb straight after the head noun (hosted e2e, 22.12.2026)
    assert ("4. On 12.12.2026, inundation occurred at the Company's Ambernath Plant following landfall of Cyclone "
            "Mithra. This was followed by Order No. DC/TNE/DM/2026/1194 dated 13.12.2026 of the District "
            "Collector, Thane, requiring units") in t
    assert "Each is an event beyond the Company's reasonable control within the meaning of Clause 14.1." in t
    assert "you may, by 7 (seven) days' written notice, cancel" in t and "the Buyer" not in t
    assert "On the Company's present estimate stated in paragraph 6, the event is not expected" in t
    assert "(a) an insurer surveyor was appointed on 13.12.2026;\n   (b) salvage" in t
    assert "(c) the supply of 600 tyres of size 295/80 R22.5 from Nashik." in t
    assert "Nashik because the mould" not in t
    assert "The supply from another plant is stated as a mitigation step" in _r4_notes("fm")


# ---- C: cease and desist ------------------------------------------------------
def test_cnd_rights_acts_and_reliefs():
    t = _r4_text("cnd")
    assert ("The Company is the proprietor of, and exclusively entitled to, the following registered trade marks:\n"
            "   Sr. | Trade mark | Registration No. | Class |") in t
    assert "1 | CEAT (word) | 302411 | 12 |" in t
    assert "5. Copyright subsists in the said content as original literary and artistic works." in t
    assert ("6. You are not an authorised dealer of the Company. The Company has not appointed, licensed or "
            "authorised you in any capacity, nor authorised you to use the said rights in any manner.") in t
    assert "The Company has learnt as follows. At M/s Trident Tyre Mart" in t
    assert "At the same premises on the same date, a rear room" in t
    assert "On the same date, an investigator engaged by the Company purchased" in t
    assert "With the test purchase, the staff issued" in t
    assert "The Company may also seek an ex parte injunction and interlocutory orders under Section 135(2)" in t
    assert "Tyres, Tubes and Flaps (“the Products”)" in D.to_text(*_r4("cnd"))


# ---- C: breach ----------------------------------------------------------------
def test_breach_obligations_facts_cap_and_cure():
    t = _r4_text("breach")
    assert "you were required to collect the Company's goods" in t
    assert "to hold the goods in safe custody at all times while in your possession" in t
    assert "5. You were also required not to sub-contract the whole or any part" in t
    assert "expired on 31.10.2026 and was not renewed" in t
    assert "were lying at the said godown on that date" in t
    assert ("The Company has considered Clause 9.3 of the Agreement. The limit in that Clause does not apply to "
            "the present claim: by its proviso, the limit does not apply and you are liable for the whole of the "
            "loss where the loss arises in circumstances in which you were in breach of Clause 9.1, or where the "
            "loss arises from your wilful default or that of any person to whom you have entrusted") in t
    assert ("remedy/cure the aforesaid breaches within 30 (THIRTY) days from the date of receipt of this notice, by "
            "maintaining the insurance") in t
    assert "reserving all rights" not in t


def test_breach_clause_relied_on_but_not_cited_is_critical():
    assert "rely on Clause(s) 9.1, but the notice cites Clause(s) 12.1" in _r4_flags("breach", "crit")
    ob = R4.breach["obligation"] + " The Transporter shall comply with Clause 9.1."
    t = _r4_text("breach", obligation=ob)
    assert "Ref: Transport Services Agreement dated 15.04.2025 — Clause 12.1 read with Clause 9.1." in t


# ---- C: termination -------------------------------------------------------------
def test_termination_receipt_wording_dues_and_periods():
    t = _r4_text("termination")
    assert "take effect on the expiry of 90 (ninety) days from the date of receipt of this notice" in t
    assert "(a) pay all amounts due to the Company at the final settlement of accounts (Clause 17.1(a))" in t
    assert ("are within the credit period of 30 (thirty) days and are not presently overdue. They are payable on "
            "their respective due dates and, in any event, at the final settlement of accounts.") in t
    assert "within 15 (fifteen) days of receipt of this notice (Clause 17.1(b))" in t
    assert "within the respective periods stated above" in t
    assert "approximately 240 units of unsold CEAT stock." in t and "statement to be called for" not in t
    n = _r4_notes("termination")
    assert "working note" in n and "statement to be called for" in n


# ---- C: renewal -----------------------------------------------------------------
def test_renewal_wording():
    t = _r4_text("renewal")
    assert "it does not intend to renew the Agreement" in t
    assert ("This notice is given more than 60 (sixty) days before the expiry of the Agreement, the last date for "
            "giving such notice under Clause 3.2 being 30.01.2027.") in t
    assert "8,420 tyres of consignment stock" in t
    # the Agent's "held … on CEAT Limited's account" is not said twice next to
    # "You hold them on the Company's behalf" (hosted e2e, 22.12.2026)
    assert "held by" not in t and "CEAT Limited's account" not in t
    assert "lying at the warehouse as on 30.11.2026. You hold them on the Company's behalf" in t
    assert "remove all signage bearing the Company's marks and cease to describe yourself" in t


# ---- C: Section 138 ---------------------------------------------------------------
def test_s138_dealer_paragraph_and_memo_receipt():
    t = _r4_text("s138")
    assert ("That Noticee No. 1 has at all material times been a dealer of the Company, on credit terms of 30 "
            "(thirty) days from the date of invoice.") in t
    assert ("That the bank's return memos in respect of the said cheques were received by the Company on "
            "21.11.2026 and 01.12.2026 respectively, and this notice is issued within 30 (thirty) days of such "
            "receipt") in t
    chq = copy.deepcopy(R4.s138["cheques"])
    chq[0].pop("memo_recd")
    # held, not warned (testers' decisions, 28.12.2026)
    r = validate("s138", dict(copy.deepcopy(R4.s138), cheques=copy.deepcopy(chq)))
    assert not r.ok and any("Memo received on" in b for b in r.blockers)
    chq[0]["memo_recd"] = "2026-11-01"
    assert "memo received on 01.11.2026, 45 days before the notice date" in _r4_flags("s138", "crit", cheques=chq)


def test_s138_cheque_table_has_the_memo_received_column():
    from core import schema as SC
    from core import freetext as FT
    assert ("memo_recd", "Memo received on") in SC.TABLE_COLS["cheques"]
    p = A._prompt("s138", {}, [])
    assert "'memo_recd' is the date CEAT received that memo" in p and "never copy the memo date" in p
    rows_ = FT._cheques("Cheque no. 772118 dated 12.11.2026 for Rs. 2,75,000 drawn on Axis Bank returned "
                        "unpaid on 20.11.2026; memo received on 21.11.2026.")
    assert rows_ and rows_[0].get("memo_recd") == "2026-11-21"


# ---- C: recovery ------------------------------------------------------------------
def test_recovery_paragraph_three_interest_and_tables():
    t = _r4_text("recovery")
    assert "Indian Partnership Act, 1932, engaged in" in t
    assert "Noticee No. 1 holds a non-exclusive dealership for the sale of tyres, tubes and flaps" in t
    assert "SR No. | Invoice / Reference | Outstanding (INR) | Interest from" in t
    assert "interest continues to run @ 12% p.a. on the outstanding sum" in t
    assert "per annum" not in t


def test_recovery_settlement_offer_runs_from_receipt_and_names_the_file():
    t = _r4_text("recovery_offer")
    assert ("in full and final settlement of the said principal sum and all interest thereon, being a reduction "
            "of INR 84,600/- (10%), provided the said amount is received by the Company within 4 (four) days of "
            "receipt of this notice") in t
    assert D.filename(*_r4("recovery_offer")).startswith("CEAT_Recovery_Notice_Settlement_Offer_")
    assert "Settlement_Offer" not in D.filename(*_r4("recovery"))


def test_an_arbitration_clause_in_the_agreement_is_flagged():
    from types import SimpleNamespace
    from core import clauses as K
    doc = SimpleNamespace(text="20.1 Notices shall be in writing.\n21.1 All disputes arising out of this "
                               "Agreement shall be referred to arbitration by a sole arbitrator. The seat of "
                               "arbitration shall be Chennai.\n22.1 Governing law.")
    assert K.dispute_clause([doc]) == ("21.1", "Chennai")
    # invoked, not left to a warning (testers' decision, 28.12.2026)
    f = _r4_flags("recovery", "warn", dispute_clause="21.1", arbitration_seat="Chennai")
    assert "refer the dispute to arbitration under Clause 21.1" in f


# ---- C: consumer reply ----------------------------------------------------------------
def test_consumer_records_wording_rotates_and_proof_is_put_once():
    t = _r4_text("consumer")
    assert ("We have no record of the alleged purchases for several years; the same is denied and your "
            "client is put to strict proof thereof.") in t
    assert "There is nothing in our records to support the alleged fitment or use; the same is denied" in t
    assert "We have no record that three vehicles remained off road for about 28 days; the same is denied" in t
    assert "Our records show that the tyres were bought for commercial use." in t
    assert "claim no. WC/PN/2026/3341 was lodged through M/s Sahyadri Tyre House" in t
    assert "three tyres accepted as manufacturing defect for an invoice value of INR 1,65,000/- and nine tyres" in t
    for para in t.split("\n\n"):
        assert para.count("strict proof") <= 1, para
    body, _ = D.reply_voice("No CEAT record provided confirms the sale. No CEAT record provided verifies the "
                            "dates.")
    assert body == ("We have no record of the sale; the same is denied and your client is put to strict proof "
                    "thereof. Our records do not bear out the dates.")


def test_consumer_paragraph_b_is_the_approved_block_only():
    t = _r4_text("consumer")
    b = [p for p in t.split("\n\n") if p.startswith("B) ")][0]
    assert b.endswith("our Engineer may inspect at the consumer's premises if desired.")
    assert "Goods once sold" not in t
    assert "Paragraph B prints CEAT's approved warranty block only" in _r4_notes("consumer")


def test_money_after_value_is_not_read_as_a_range_of_tyres():
    assert (C.money_full("for invoice value 165000 and 9 tyres", words=False)
            == "for invoice value INR 1,65,000/- and 9 tyres")
    assert C.money_full("value 5000 to 6000 tyres", words=False) == "value 5000 to 6000 tyres"


# ---- C: price -------------------------------------------------------------------------
def test_price_defines_the_index_once_and_lists_the_working_as_approved():
    t = _r4_text("price")
    assert ("2. On account of the movement in the composite Raw Material Index (“CRMI”), and in terms of "
            "Clause 7.3") in D.to_text(*_r4("price"))
    assert t.count("Raw Material Index") == 1
    assert "(a) Base CRMI as at 01.10.2025 under Clause 7.2: 100.00." in t
    assert "(c) Movement against the base shown in the CRMI: +11.40%." in t
    assert "(d) Threshold under Clause 7.3: CRMI movement by more than 5%" in t
    assert "irrespective of the extent of the movement in the CRMI." in t
    assert "(h) Effective-date rule under Clause 7.4: revision may take effect only" in t
    # nothing to define when the answers never spell the abbreviation out
    li = D._define_abbrevs(["the XYZ rose", "the XYZ fell"], "no expansion here")
    assert li == ["the XYZ rose", "the XYZ fell"]


# ---- C: generic -----------------------------------------------------------------------
def test_generic_noticee_is_you_and_the_company_keeps_itself():
    t = _r4_text("generic")
    assert "M/s NILGIRI TYRE CENTRE, your proprietary concern, executed" in t
    assert "By email dated 27.11.2026, you responded that you would attend" in t
    assert "without prejudice to the Company's right to recover possession of the equipment itself." in t
    # a firm's name is never turned into "you"
    assert D.name_to_you("M/s X Traders replied", {"noticee_name": "M/s X Traders"}) == "M/s X Traders replied"


def test_generic_particulars_are_set_out_once_in_a_schedule():
    t = _r4_text("generic")
    body, sched = t.split("SCHEDULE", 1)
    assert "CL/EQ/2023/0447" not in body and "294000" not in body and "2,94,000" not in body
    assert "the CEAT equipment set out in Part A of the Schedule was still lying at the premises;" in body
    assert "as on 30.11.2026 is as set out in Part B of the Schedule. No sales have been reported" in body
    # each part under its own clause since round five (the facts put the
    # consignment stock under Clause 4.1)
    assert ("The following goods in your possession are, and remain, the property of the Company, namely:\n"
            "   (a) the equipment on loan still lying at the premises, as set out in Part A of the Schedule (Clause "
            "1.2 of the Agreement); and\n   (b) the unsold consignment stock lying at the premises, as set out in "
            "Part B of the Schedule (Clause 4.1 of the Agreement).") in body
    assert "(a) hand over to the Company the equipment set out in Part A of the Schedule;" in body
    assert ("(b) hand over to the Company all unsold consignment stock lying at the premises, as set out in Part B "
            "of the Schedule;") in body
    assert "Encl.: Schedule (Part A: equipment; Part B: consignment stock)" in body
    assert "Part A – Equipment" in sched and "Part B – Consignment stock" in sched
    assert ("1 | Wheel aligner, 3D camera type | CL/EQ/2023/0447 | WA-3307-K | 3,85,000 | In place and appearing "
            "to be in working order") in sched
    assert "| Total |  |  | 5,80,000 |" in sched
    assert "1 | Passenger radial | 28 | 2,94,000" in sched and "| Total | 46 | 5,12,000" in sched


def test_generic_consequences_have_one_proceedings_limb():
    t = _r4_text("generic")
    assert ("the Company will initiate appropriate legal proceedings before the competent courts at Coimbatore for "
            "recovery of possession of the equipment and consignment stock, claim compensation for the period "
            "during which") in t
    assert ", and claim the written down book value for any equipment found damaged or missing, at your entire risk" in t
    assert t.count("initiate appropriate") == 1


def test_a_cheque_number_in_a_table_is_not_an_ungrouped_amount():
    # hosted end-to-end run, 22.12.2026: "772118" under the header "… Amount (INR) | Drawn on"
    assert "without grouping" not in _r4_flags("s138")
    assert any("without grouping" in x for x in C.lint("The sum of INR 2,75,000/- and a further sum of 410000 is due."))


def test_an_offer_date_turned_into_days_from_receipt_counts_as_reflected():
    # Hosted e2e, 22.12.2026: "by or before 20 December 2026" on a notice of
    # 16.12.2026 is drafted as "within 4 (four) days of receipt", and the
    # read-back said the instruction was not reflected (not found: 20).
    from core import instructions as INS

    class R:
        flags = []
    case = {"_narrative": "Offer a 10% discount on the total overdue amount if it is paid by or before "
                          "20 December 2026.", "discount_pct": "10", "discount_by": "2026-12-20",
            "notice_date": "2026-12-16"}
    text = ("the Company is willing to accept INR 7,61,400/- in full and final settlement of the total "
            "overdue amount, being a reduction of 10%, provided the said amount is paid within 4 (four) "
            "days of receipt of this notice.")
    INS.ledger(case, text, R)
    assert not any("does not reflect" in m for _, m in R.flags), R.flags
    R.flags = []
    INS.ledger(case, text.replace("4 (four) days of receipt", "7 (seven) days of the date"), R)
    assert any("does not reflect" in m for _, m in R.flags)


def test_a_denial_is_of_the_fact_not_of_the_allegation():
    # Hosted e2e, 22.12.2026: "We have no record of the allegation of purchases
    # for several years" denied having a record of the allegation itself.
    out, _ = D.reply_voice("No CEAT record verifies the allegation of purchases for several years.")
    assert "allegation" not in out and "the alleged purchases for several years" in out, out
    out, _ = D.reply_voice("No CEAT record confirms the allegation that the tyres failed within a month.")
    assert "allegation" not in out and "record that the tyres failed within a month" in out, out


def test_no_limited_admission_warning_when_block_c_is_the_limited_warranty():
    # Hosted e2e, 22.12.2026: the note said the no-privity block "is still
    # included" right after the note saying it had been replaced.
    from core import fixtures_round4 as F4
    c = dict(F4.consumer, dealer_authorised="Yes")
    assert any(str(p.get("stance") or "").startswith("Admit") for p in c["paras"])
    flags = " ".join(m for _, m in validate("consumer", copy.deepcopy(c), {}).flags)
    assert "no-privity block is still" not in flags
    c2 = dict(copy.deepcopy(c), dealer_authorised="No")
    assert "no-privity block is still" in " ".join(m for _, m in validate("consumer", c2, {}).flags)


def test_dues_within_the_credit_period_are_not_demanded_when_listed_one_per_line():
    # Hosted e2e, 22.12.2026: the live model listed the wind-down one duty per
    # line, so "; current outstanding invoices are … within the 30-day credit
    # period or marginally beyond" stayed inside item (a) and was demanded.
    from core import fixtures_round4 as F4
    c = copy.deepcopy(F4.termination)
    c["wind_down"] = "\n".join([
        "Pay all amounts then due to the Company (Clause 17.1(a)); current outstanding invoices are INR 318000 as "
        "on 30.11.2026 and are all within the 30-day credit period or marginally beyond.",
        "Submit a statement of unsold Company stock within 15 (fifteen) days of this notice (Clause 17.1(b)).",
        "Remove all signage, fascia and display material bearing the Company's marks within 15 (fifteen) days of "
        "the effective date (Clause 17.1(c)).",
        "Cease to describe yourself as an authorised dealer of the Company on and from the effective date of "
        "termination (Clause 17.1(d))."])
    t = text("termination", c)
    assert "marginally" not in t and "pay the said sum" not in t
    assert "(a) pay all amounts due to the Company at the final settlement of accounts (Clause 17.1(a));" in t
    assert "are within the credit period of 30 (thirty) days and are not presently overdue" in t


def test_breach_clause_check_ignores_the_termination_only_obligation_clause():
    # Hosted e2e, 22.12.2026: the live model filled obligation_clause=9.1 on a
    # breach notice; the check compared against it and passed, while the Ref
    # line and recital cited only Clause 12.1 and the cure required Clause 9.1.
    from core import fixtures_round4 as F4
    c = dict(copy.deepcopy(F4.breach), obligation_clause="9.1")
    t = text("breach", copy.deepcopy(c))
    assert "Clause 9.1" not in t.split("Sir/Madam")[0]          # not printed on the Ref line
    crit = " ".join(m for lv, m in validate("breach", c, {}).flags if lv == "crit")
    assert "The facts rely on Clause(s) 9.1, but the notice cites Clause(s) 12.1" in crit


def test_fm_event_verb_follows_a_short_head_noun():
    assert C._occurred("inundation at the Company's Ambernath Plant following landfall") == \
        "inundation occurred at the Company's Ambernath Plant following landfall"
    assert C._occurred("a major fire in the Halol warehouse") == "a major fire occurred in the Halol warehouse"
    assert C._occurred("landfall of Cyclone Mithra") == "landfall of Cyclone Mithra occurred"
    # a head with its own verb is not split ("the plant was flooded occurred at …")
    assert "flooded occurred" not in C._occurred("the plant was flooded at night by the river")


def test_a_supply_step_stops_at_the_plant_without_its_list_joiner():
    # Hosted e2e, 22.12.2026: the note quoted "… in October 2026; and". The
    # supply is a step now (28.12.2026), without the reason for it.
    from core import fixtures_round4 as F4
    notes = _r4_notes("fm", mitigation=F4.fm["mitigation"].replace("October 2026; the", "October 2026; and the"))
    assert "“the supply of 600 tyres of size 295/80 R22.5 from Nashik”" in notes and "; and”" not in notes


@pytest.mark.parametrize("reason", [
    "Composite Raw Material Index / raw-material movement",
    "Composite Raw Material Index (CRMI) movement",
    "Composite Raw Material Index",
    "movement in the Composite Raw Material Index (CRMI)",
])
def test_the_index_is_defined_once_however_the_reason_is_written(reason):
    # Hosted e2e, 22.12.2026: the live model capitalised "Composite", and the
    # "Raw Material Index Sheet" label was no longer read as the CRMI; other
    # shapes printed "(“CRMI”) (CRMI)" or "On account of composite Raw …".
    t = _r4_text("price", reason=reason)
    assert "On account of the movement in the Composite Raw Material Index (“CRMI”), and in terms of" in t, t
    assert t.count("Raw Material Index") == 1 and "(CRMI)" not in t
    assert "(c) Movement against the base shown in the CRMI: +11.40%." in t


def test_a_typed_undertaking_demand_is_not_asked_for_twice():
    # Hosted e2e, 22.12.2026: (e) "furnish a written undertaking confirming
    # cessation of the above acts" and (g) "confirm in writing that you have
    # ceased the said acts and undertake not to resume them".
    from core import fixtures_round4 as F4
    stop = F4.cnd["cnd_stop"] + ("\nrender true accounts of retreaded tyres bearing CEAT markings sold\n"
                                 "furnish a written undertaking confirming cessation of the above acts")
    t = _r4_text("cnd", cnd_stop=stop)
    assert "written undertaking confirming cessation" not in t
    assert t.count("undertake not to resume them") == 1 and "render true accounts" in t
    assert "Left out of the demands because the notice's own undertaking" in _r4_notes("cnd", cnd_stop=stop)


def test_a_cease_and_desist_does_not_ask_for_the_executed_agreement():
    from core import fixtures_round4 as F4
    ann = validate("cnd", copy.deepcopy(F4.cnd), {}).annexures
    assert "copy of the executed agreement" not in ann and any("trade mark registrations" in a for a in ann)


@pytest.mark.parametrize("tail", [", at your entire risk as to costs and consequences.",
                                  ", entirely at your risk as to the costs and consequences arising therefrom", "."])
def test_generic_consequences_one_proceedings_limb_and_one_risk_clause(tail):
    # Hosted e2e, 22.12.2026: two "initiate … proceedings" limbs stayed when the
    # answer ended with its own risk clause, which was then printed twice.
    cq = ("If the above is not complied with within 15 days of receipt of this notice, the Company will initiate "
          "appropriate legal proceedings for recovery of possession of the equipment and consignment stock, claim "
          "compensation for the period during which the equipment and stock have continued to be retained after "
          "the due date for return, claim the written down book value for any equipment found damaged or missing, "
          "and initiate appropriate proceedings before the competent courts at Coimbatore" + tail)
    t = _r4_text("generic", gen_consequences=cq)
    para = next(p for p in t.split("\n\n") if "If the above is not complied with" in p)
    assert para.count("proceedings") == 1 and para.count("risk") == 1, para
    assert "initiate appropriate legal proceedings before the competent courts at Coimbatore for recovery" in para


def test_a_long_generic_title_is_cut_at_a_word_in_the_file_name():
    f = D.filename("generic", {"gen_title": "Demand for Return of CEAT Equipment and Consignment Stock",
                               "noticee_name": "Mr. R. Selvakumar", "notice_date": "2026-12-16"})
    assert f == "CEAT_Demand_for_Return_of_CEAT_Equipment_Mr_R_Selvakumar_20261216.docx", f


def test_generic_consequences_as_the_testers_typed_them_keep_one_proceedings_limb():
    # Hosted check after deploy, 22.12.2026: "take steps to take back possession"
    # became a proceedings limb in the final pass, after the limbs were merged.
    cq = ("If the above is not complied with within 15 days of receipt of this notice, CEAT will take steps to "
          "take back possession of the equipment and consignment stock, claim for the period during which the "
          "equipment and stock have continued to be retained after the due date for return, claim the written "
          "down book value for any equipment found damaged or missing, and initiate appropriate proceedings "
          "before the competent courts at Coimbatore.")
    t = _r4_text("generic", gen_consequences=cq)
    para = next(p for p in t.split("\n\n") if "If the above is not complied with" in p)
    assert para.count("proceedings") == 1 and para.count("risk") == 1, para
    assert ("the Company will initiate appropriate legal proceedings before the competent courts at Coimbatore "
            "for recovery of possession of the equipment and consignment stock, claim compensation for the period"
            ) in para, para


# ======================================================== round five ===
# "CEAT Legal Open Gaps To Fix" (22.12.2026), rebuilt in core/fixtures_round5.py.
from core import fixtures_round5 as R5                          # noqa: E402
from core import clauses as K                                   # noqa: E402


def _r5(name, **kw):
    kind, c = R5.CASES[name]
    c = copy.deepcopy(c)
    c.update(kw)
    return kind, c


def _r5_text(name, **kw):
    return text(*_r5(name, **kw)).replace("\u201c", '"').replace("\u201d", '"')


def _r5_notes(name, **kw):
    kind, c = _r5(name, **kw)
    notes = []
    D.build(kind, c, notes)
    return " | ".join(notes)


class _Doc:
    def __init__(self, text):
        self.text = text


@pytest.mark.parametrize("name", sorted(R5.CASES))
def test_round_five_tester_defects_are_gone_and_approved_wording_stays(name):
    t = _r5_text(name)
    left = [b for b in R5.BAD.get(name, []) if b in t]
    gone = [k for k in R5.KEEP.get(name, []) if k not in t]
    assert not left, f"{name}: still prints {left}"
    assert not gone, f"{name}: lost {gone}"


# ---- A: finishing rules -----------------------------------------------------
def test_numbers_one_to_nine_are_words_in_running_text():
    f = lambda t: C.finish(t, "cnd")                                    # noqa: E731
    assert f("this notice is given on 16.12.2026, 4 days later.").endswith("16.12.2026, four days later.")
    assert f("tables for 7 CEAT products, 14 product photographs") == \
        "tables for seven CEAT products, 14 product photographs"
    assert f("7 CEAT products were copied.") == "Seven CEAT products were copied."
    assert f("and 9 tyres were rejected: 4 for under-inflation") == "and nine tyres were rejected: four for under-inflation"
    # references, units, money, the "N (words)" form and lists of references stay
    for keep in ("Noticee Nos. 2 and 3, Mr. X", "under Clause 9 of the Agreement", "Section 9 of the Act",
                 "Plot 9, Khurda", "within 7 (seven) days", "2 nos. of boards", "at 9 am", "INR 5 lakh",
                 "stated in paragraph 6 above", "Clauses 3.1, 9 and 11", "size 9.00-20 16PR", "Shop No. 7-8"):
        assert f(keep) == keep, keep
    assert f("between 2 and 3 weeks") == "between two and three weeks"
    # quoted words are the other side's and stay
    assert "\u201c3 year warranty\u201d" in f('the words "3 year warranty" on the card')


def test_trade_mark_spelling_and_pin_codes():
    assert C.trade_mark("the Company's registered trademarks") == "the Company's registered trade marks"
    assert C.trade_mark("TRADEMARK") == "TRADE MARK" and C.trade_mark("Trade Marks Act") == "Trade Marks Act"
    assert C.pin_dash("Ludhiana 141003, Punjab") == "Ludhiana \u2013 141003, Punjab"
    assert C.pin_dash("Ludhiana - 141003") == "Ludhiana \u2013 141003"
    assert C.pin_dash("Cheque 772118 and Invoice 123456") == "Cheque 772118 and Invoice 123456"
    t = _r5_text("cnd")
    assert "Ludhiana \u2013 141003, Punjab" in t.split("Sub:")[0]        # the address block too
    assert "trademark" not in t.lower().replace("trade mark", "")


def test_a_bare_money_figure_after_value_is_written_as_money():
    assert C.slips("The declared value of the said six consignments is 4120000. You did not") == \
        "The declared value of the said six consignments is INR 41,20,000/-. You did not"


def test_salutation_follows_the_addressee():
    assert "\nDear Sir,\n" in _r5_text("cnd")                        # Mr. Harpreet Singh Sandhu
    assert "\nDear Sir,\n" in _r5_text("generic")                    # Mr. R. Selvakumar
    assert "\nDear Madam,\n" in _r5_text("generic", noticee_name="Mrs. Annie Joseph")
    # (the firm name says "a proprietary concern of Mr. R. Selvakumar", so a
    # name the papers do not mention)
    assert "\nSir/Madam,\n" in _r5_text("generic", noticee_name="K. Ramesh")
    assert "\nDear Sir/Madam,\n" in _r5_text("cnd", noticee_name="K. Ramesh", firm_name="M/s Ramesh Tyres")
    assert "\nDear Sir/Madam,\n" in _r5_text("consumer")             # "A. K. Pathak, Advocate"
    assert "\nDear Madam,\n" in _r5_text("consumer", advocate_name="Ms. A. K. Pathak")
    assert "\nSir/Madam,\n" in _r5_text("s138") and "\nSir/Madam,\n" in _r5_text("breach")


# ---- B: breach ----------------------------------------------------------------
def test_breach_cites_each_duty_to_its_own_clause():
    t = _r5_text("breach")
    para = next(p for p in t.split("\n\n") if "you were required" in p)
    assert para.startswith("4. Under Clause 3.1 of the Agreement, you were required to hold")
    assert "Under Clause 9.1, you were required to take out and maintain" in para
    assert "at your own cost" in para and "at its own cost" not in t
    assert "Under Clause 11.1, you were required not to sub-contract" in para
    assert "Ref: Transport Services Agreement dated 15.04.2025 \u2014 Clauses 3.1, 9.1, 11.1 and 12.1." in t
    # without the agreement the duties stay under the one clause, said as a
    # sentence, with a note to check
    t2 = _r5_text("breach", _clauses=[])
    assert "In terms of Clause 12.1 of the Agreement, you were required to hold" in t2
    assert "your obligations were as follows" not in t2 and "at your own cost" in t2
    assert "several duties, all cited to the one clause" in _r5_notes("breach", _clauses=[])
    # a "(Clause N)" after each duty works without the agreement
    tagged = ("you were required to hold the goods in safe custody (Clause 3.1); to insure the goods at its own "
              "cost (Clause 9.1); and not to sub-contract the services (Clause 11.1)")
    t3 = _r5_text("breach", _clauses=[], obligation=tagged)
    assert "Under Clause 3.1 of the Agreement, you were required to hold the goods in safe custody." in t3
    assert "Under Clause 9.1, you were required to insure the goods at your own cost." in t3


def test_clause_for_needs_a_clear_match():
    idx = R5._TSA
    assert C.clause_for("not to sub-contract the whole or any part of the services", idx) == "11.1"
    assert C.clause_for("insurance policy renewal", idx) in ("9.1", "")
    assert C.clause_for("pay", idx) == ""


def test_breach_cure_leaves_out_money_and_reads_after_by():
    t = _r5_text("breach")
    cure = t[t.index("You are hereby called upon to remedy"):].split("\n\n")[0]
    assert cure.startswith("You are hereby called upon to remedy/cure the aforesaid breaches within 30 (THIRTY) days "
                           "from the date of receipt of this notice, by:\n   (a) maintaining the insurance")
    assert "making good" not in cure and "41,20,000" not in cure
    assert "Separately, and in addition to curing the breach" in t
    assert "Left out of the cure because the money is claimed separately" in _r5_notes("breach")
    # steps in the plain form keep "to:"; "-ing" steps among them take the plain form
    t2 = _r5_text("breach", cure_steps="reinstate the insurance; ceasing sub-contracting and confirming compliance")
    assert ("and for that purpose to:\n   (a) reinstate the insurance; and\n   (b) cease sub-contracting and "
            "confirm compliance.") in t2
    # one comma list of "-ing" steps loses only its money part
    t3 = _r5_text("breach", cure_steps=R4_BREACH_STEPS)
    assert ", by maintaining the insurance required under Clause 9.1, furnishing the policy or renewal and " \
           "ceasing sub-contracting" in t3 and "addressing the loss" not in t3


R4_BREACH_STEPS = ("remedy the breach by maintaining the insurance required under Clause 9.1, furnishing the policy "
                   "or renewal, ceasing sub-contracting without the Company's prior written consent, and addressing "
                   "the loss of INR 41,20,000/- for the six consignments destroyed in the fire")


def test_base_verb():
    for g, b in (("maintaining", "maintain"), ("ceasing", "cease"), ("making", "make"), ("submitting", "submit"),
                 ("furnishing", "furnish"), ("removing", "remove"), ("addressing", "address"),
                 ("creating", "create"), ("issuing", "issue"), ("settling", "settle"), ("adding", "add")):
        assert C.base_verb(g) == b, g
    assert C.step_to_base("ceasing sub-contracting, including at any godown, and confirming it") == \
        "cease sub-contracting, including at any godown, and confirm it"


def test_breach_subsists_is_its_own_paragraph_after_a_long_account():
    t = _r5_text("breach")
    assert "\n\n8. The said breaches subsist as on the date of this notice.\n\n" in t
    assert "07.12.2026. The breach subsists." not in t


# ---- C: termination -------------------------------------------------------------
def test_termination_states_the_sum_it_demands_and_cites_the_title_clause():
    t = _r5_text("termination")
    assert ("(a) pay all amounts then due to the Company (Clause 17.1(a)), being INR 3,18,000/- (Rupees Three Lakh "
            "Eighteen Thousand Only);") in t
    assert "and to pay the said sum of INR 3,18,000/-" in t
    n = _r5_notes("termination")
    assert "was not stated earlier in the notice" in n
    # 17.1(b) is the stock statement clause; 10.3 keeps title with the Company
    assert "the property of the Company under Clause 10.3 of the Agreement: approximately 240 units of unsold " \
           "CEAT stock. You hold" in t
    assert "the wind-down relies on it for another obligation" in n
    assert "statement to be called for" not in t and "at dealer" not in t
    # no item asking for the dues: the dues are called for in the wind-down
    # paragraph, so the closing's "said sum" has something to point to
    t2 = _r5_text("termination", wind_down="submit a statement of unsold Company stock (Clause 17.1(b))")
    assert "you are called upon to clear all outstanding dues of INR 3,18,000/-" in t2
    assert "and to pay the said sum of INR 3,18,000/-" in t2


def test_termination_and_breach_jurisdiction_when_a_place_is_named():
    t = _r5_text("termination")
    assert ("Any legal proceedings arising out of or in connection with this notice shall be subject to the "
            "exclusive jurisdiction of the courts at Ernakulam, in terms of Clause 21.1 of the Agreement.") in t
    assert "template has no jurisdiction paragraph" in _r5_notes("termination")
    t2 = _r5_text("breach", jurisdiction="Mumbai, Clause 21.1")
    assert "subject to the jurisdiction of the courts at Mumbai, in terms of Clause 21.1 of the Agreement." in t2
    assert "jurisdiction of the courts" not in _r5_text("breach", jurisdiction="")
    assert "jurisdiction of the courts" not in _r5_text("s138", jurisdiction="Guwahati")


def test_clause_readers_for_jurisdiction_index_and_title():
    d = [_Doc("\n".join(f"{n} {t}" for n, t in R5._DA))]
    assert K.jurisdiction_clause(d) == ("21.1", "Ernakulam", True)
    assert [n for n, _ in K.clause_index(d)] == ["10.3", "16.2", "17.1", "21.1"]
    # "shall not pass to the Dealer" keeps title with the Company
    assert K.title_clause(d)[0] == "10.3"
    assert K.jurisdiction_clause([_Doc("22.1 Disputes shall be referred to arbitration seated at Chennai.")]) is None


def test_analysis_reads_the_clauses_jurisdiction_and_title_from_the_agreement():
    d = [_Doc("\n".join(f"{n} {t}" for n, t in R5._DA))]
    f = A.Found(values={"stock_clause": "17.1(b)"})
    out = A._clause_facts("termination", {}, d, f).values
    assert out["_clauses"][0][0] == "10.3"
    assert out["jurisdiction"] == "Ernakulam" and out["jurisdiction_clause"] == "21.1 (exclusive)"
    assert out["stock_clause"] == "10.3"                   # the model's 17.1(b) says nothing about title
    # what the person typed is never replaced
    out2 = A._clause_facts("termination", {"stock_clause": "17.1(b)", "jurisdiction": "Kochi"}, d,
                           A.Found(values={})).values
    assert "stock_clause" not in out2 and "jurisdiction" not in out2
    p = A._clause_facts("price", {}, [_Doc("Open orders accepted and not yet delivered: 3,180 tyres as on "
                                           "15.12.2026.")], A.Found(values={})).values
    assert p["open_orders"] == "3,180 tyres"


# ---- D: generic -----------------------------------------------------------------
def test_generic_consequences_go_to_proceedings_and_say_you():
    t = _r5_text("generic")
    para = next(p for p in t.split("\n\n") if "If the demanded return" in p)
    assert "the Company shall initiate appropriate legal proceedings for recovery of possession of its equipment" \
        in para
    assert "during which you have retained" in para and "the Dealer" not in para
    assert "without prejudice to the Company's rights under" not in para
    assert ("\nAny legal proceedings arising out of or in connection with this notice shall be subject to the "
            "jurisdiction of the courts at Coimbatore.") in t
    # recovery and cease-and-desist keep the approved opener
    assert "Without prejudice to the Company's other rights, any legal proceedings" in _r4_text("recovery")


def test_consent_is_only_a_permission_right_before_the_words():
    assert C.no_self_help("Hand over the stock and permit the Company to take back possession of the goods.") == \
        "Hand over the stock and permit the Company to take back possession of the goods."
    assert "allow the Company's representatives to take back possession" in C.no_self_help(
        "You shall allow the Company's representatives to take back possession of the goods.")
    assert C.no_self_help("If the goods are not returned, the Company will take steps to take back possession of "
                          "them.") == ("If the goods are not returned, the Company shall initiate appropriate legal "
                                       "proceedings for recovery of possession of them.")


def test_generic_goods_parts_each_cite_their_own_clause():
    t = _r5_text("generic")
    assert ("The following goods in your possession are, and remain, the property of the Company, namely:\n"
            "   (a) the equipment on loan still lying at the premises, as set out in Part A of the Schedule "
            "(Clause 1.2 of the Agreement); and\n   (b) the unsold consignment stock lying at the premises, as set "
            "out in Part B of the Schedule (Clause 4.1 of the Agreement).") in t
    # read from the typed facts when no agreement is attached
    assert "(Clause 4.1 of the Agreement)" in _r5_text("generic", _clauses=[])


# ---- E: other types ---------------------------------------------------------------
def test_price_reason_and_open_orders():
    t = _r5_text("price")
    assert 'On account of the increase in the Composite Raw Material Index ("CRMI"), and in terms of Clause 7.3' in t
    assert "This includes the open orders for 3,180 tyres accepted and not yet delivered as on 15.12.2026." in t
    t2 = _r5_text("price", pre_orders="honoured at existing prices")
    assert "The orders accepted and not yet delivered amount to 3,180 tyres as on 15.12.2026" in t2


def test_fm_table_claims_only_the_affected_rows():
    t = _r5_text("fm")
    assert "December 2026 - 11R22.5 16PR, Ambernath | 900 | 0 | 900 |" in t
    # every row stays, and the Claimed column says which are claimed (28.12.2026)
    assert ("in respect of the quantities under the December 2026 Schedule No. MCW/DS/2026/12 shown as claimed below:"
            in t)                                            # the schedule is named (29.12.2026)
    assert "Nashik | 520 | 0 | 520 | Nil |" in t and "Total | 2,400 | 0 | 2,400 | 900 |" in t
    # totals are grouped
    t2 = _r5_text("fm", quantities=[dict(period="December 2026", sched="2400", done="0", pend="2400",
                                         due="24.12.2026"),
                                    dict(period="January 2027", sched="1200", done="0", pend="1200",
                                         due="24.01.2027")], affected="Deliveries of 3,600 tyres are prevented.")
    assert "Total | 3,600 | 0 | 3,600 |" in t2 and "| 2,400 |" in t2
    # the table and the text disagree: a warning
    c = copy.deepcopy(R5.fm)
    c["quantities"] = [dict(period="December 2026", sched="600", done="0", pend="600", due="24.12.2026")]
    assert "quantities table claims 600 units, but the affected obligations say 900" in flags("fm", c)


def test_fm_fragments_are_sentences_and_ref_cites_the_notice_sub_clause():
    t = _r5_text("fm")
    assert "(a) a surveyor was appointed on 13.12.2026;\n   (b) salvage and de-watering are being carried out " \
           "under survey; and\n   (c) the supply of 600 tyres" in t
    assert "02.01.2027. This estimate is subject to the Collector's order being lifted." in t
    assert "this notice is given on 16.12.2026, four days later." in t
    assert "Ref: Supply Agreement dated 01.04.2025 \u2014 Clause 14.2." in t
    assert C.verbless_to_sentence("Estimate subject to the order being lifted.") == \
        "The estimate is subject to the order being lifted."
    assert C.verbless_to_sentence("the surveyor's report was received") == "the surveyor's report was received"


def test_cnd_field_visit_and_duplicate_undertaking():
    t = _r5_text("cnd")
    assert ("The Company has learnt as follows. During a field visit to M/s Trident Tyre Mart, Shop No. 7-8, Gill "
            "Road, Near Bhattian Chowk, Ludhiana \u2013 141003, Punjab, on 28.11.2026, the following was observed: "
            "the fascia board") in t
    assert "undertaking confirming compliance" not in t
    assert "confirm in writing that you have ceased the said acts" in t
    assert "provide a written undertaking confirming compliance" in _r5_notes("cnd")


def test_s138_dealer_label_and_memo_dates_are_sentences():
    t = _r5_text("s138")
    assert ("3. That Noticee No. 1 has at all material times been a dealer of the Company at Guwahati, under Dealer "
            "Code CEAT/E/GHY/0318, on credit terms of 30 (thirty) days from the date of invoice.") in t
    assert ("That the bank's return memos in respect of the said cheques were received by the Company on [\u25cf date the "
            "bank's return memo was received], and this notice is issued within 30 (thirty) days of such receipt") in t
    assert "on or after those dates" not in t
    # with the dates of receipt given, those are stated instead
    assert "received by the Company on 21.11.2026 and 01.12.2026 respectively" in _r4_text("s138")


def test_consumer_reply_counts_are_words():
    t = _r5_text("consumer")
    assert "nine tyres" in t and " 9 tyres" not in t and " 3 tyres" not in t


def test_a_third_person_duty_is_said_to_you_without_a_lead_in():
    # "The Transporter was required to …" is "you were required to …" in the
    # notice: no "your obligations were as follows:" before it (round five recheck)
    t = text("breach", _konark())
    assert ("In terms of Clauses 9.1 and 11.1 of the Agreement, you were required to maintain, at your own cost, a "
            "goods-in-transit policy.") in t
    assert "your obligations were as follows" not in t


def test_duty_tags_naming_the_cited_clause_are_not_repeated():
    ob = "you were required to hold the goods in safe custody (Clause 9.1); to insure the goods at its own cost (Clause 9.1)"
    t = _r5_text("breach", _clauses=[], obligation=ob, clause_no="9.1")
    assert ("In terms of Clause 9.1 of the Agreement, you were required to hold the goods in safe custody; and to "
            "insure the goods at your own cost.") in t
    # tags naming other clauses carry something and stay
    ob2 = ("you were required to hold the goods in safe custody (Clause 3.1); to insure the goods (Clause 9.1); and "
           "not to sub-contract the services")
    assert "safe custody (Clause 3.1); to insure the goods (Clause 9.1); and not to sub-contract" in \
        _r5_text("breach", _clauses=[], obligation=ob2, clause_no="9.1")
    assert "insure the goods (Clause 9.1)" in _r5_text("breach", _clauses=[], obligation="insure the goods (Clause 9.1)",
                                                      clause_no="9.12")


# ---- round five, recheck: a second reading of the changes ------------------
def test_recheck_numbers_leave_dates_units_names_and_quotes_alone():
    f = lambda t: C.finish(t, "breach")                                 # noqa: E731
    for keep in ("since 5 October 2026", "on 9 December 2026", "a rise of 5 per cent", "with 8 metres of hose",
                 "a 8 x 4 board", "between 5 and 6 pm", "at 5 Mall Road", "the dealer, 3 Star Tyres", "about 5 to 6 kg"):
        assert f(keep) == keep, keep
    assert f("1 Jan 2027 was the date") == "1 Jan 2027 was the date"
    # a figure after a closing quote is not the start of a sentence
    assert f('you used the mark "CEAT" 5 times') == "you used the mark \u201cCEAT\u201d five times"
    assert f("this notice is given on 16.12.2026, 4 days later.").endswith("four days later.")


def test_recheck_trade_mark_keeps_title_case_and_pin_dash_skips_references():
    assert C.trade_mark("the Trademarks Act") == "the Trade Marks Act"
    assert C.trade_mark("the Trademark CEAT") == "the Trade Mark CEAT"
    assert C.trade_mark("Trademark rights are") == "Trade mark rights are"
    for keep in ("Job Card 412345", "Invoices 412345", "Cheques 412345 and 412346", "Lot 412345", "Pincode 141003",
                 "Rs 141003"):
        assert C.pin_dash(keep) == keep, keep
    assert C.finish('the card read "Ludhiana 141003"', "cnd") == "the card read \u201cLudhiana 141003\u201d"
    assert C.pin_dash("at Ludhiana 141003, Punjab") == "at Ludhiana \u2013 141003, Punjab"


def test_recheck_counts_are_not_money():
    assert C.slips("The balance quantity yet to be supplied is 24000. Next") == \
        "The balance quantity yet to be supplied is 24000. Next"
    assert C.slips("The amount of tyres lying with you is 12500.") == "The amount of tyres lying with you is 12500."
    assert C.slips("the value of the stock is 450000.") == "the value of the stock is INR 4,50,000/-."


def test_recheck_requests_to_let_the_company_take_the_goods_stay():
    for keep in ("permit the Company's representatives to visit your premises and take back possession of the stock",
                 "allow the Company or its representatives to take back possession of the stock",
                 "permit the Company and its transporters to take back possession of the stock",
                 "permit the Company to inspect and take back possession of the goods"):
        assert C.no_self_help(keep) == keep, keep
    assert "legal proceedings" in C.no_self_help(
        "If you fail to permit the Company to inspect, the Company will take steps to take back possession of the goods")


def test_recheck_fm_notes_become_sentences_and_sentences_stay():
    v = C.verbless_to_sentence
    assert v("Surveyor appointed by the insurer on 13.12.2026") == "A surveyor was appointed by the insurer on 13.12.2026"
    assert v("The Company informed all customers of the delay") == "The Company informed all customers of the delay"
    assert v("Company diverted 600 tyres to Nashik") == "Company diverted 600 tyres to Nashik"
    assert v("Movement pass applied for on 14.12.2026;") == "A movement pass was applied for on 14.12.2026;"
    assert v("priority allocation promised on resumption.") == "a priority allocation was promised on resumption."


def test_recheck_plain_verbs_are_words():
    for g, b in (("insuring", "insure"), ("servicing", "service"), ("writing", "write"), ("filing", "file"),
                 ("moving", "move"), ("improving", "improve"), ("advertising", "advertise"), ("disclosing", "disclose"),
                 ("visiting", "visit"), ("monitoring", "monitor"), ("developing", "develop"), ("cancelling", "cancel"),
                 ("installing", "install"), ("stating", "state"), ("negotiating", "negotiate"), ("adding", "add"),
                 ("lying", "lie"), ("excusing", "excuse"), ("delivering", "deliver"), ("treating", "treat")):
        assert C.base_verb(g) == b, g
    # nouns in "-ing" after "and" are not verbs
    assert C.step_to_base("maintaining insurance in transit and warehousing") == \
        "maintain insurance in transit and warehousing"
    assert C.step_to_base("removing all signage and branding from the premises") == \
        "remove all signage and branding from the premises"


def test_recheck_only_the_loss_leaves_the_cure():
    keep, gone = C.drop_money_steps(["paying the renewal premium and reinstating the insurance policy",
                                     "furnishing a bank guarantee of INR 10,00,000/-",
                                     "making good the loss of INR 41,20,000/-"])
    assert keep == ["paying the renewal premium and reinstating the insurance policy",
                    "furnishing a bank guarantee of INR 10,00,000/-"]
    assert gone == ["making good the loss of INR 41,20,000/-"]


def test_recheck_tagged_duties_without_to_are_split():
    ob = ("hold the goods in safe custody (Clause 3.1); insure the goods at its own cost (Clause 9.1); and not "
          "sub-contract the services (Clause 11.1)")
    t = _r5_text("breach", _clauses=[], obligation=ob)
    assert ("Under Clause 3.1 of the Agreement, you were required to hold the goods in safe custody. Under Clause "
            "9.1, you were required to insure the goods at your own cost. Under Clause 11.1, you were required not "
            "to sub-contract the services.") in t
    assert "read with" not in t.split("Ref:")[1].split("\n")[0]


def test_recheck_credit_terms_over_ninety_nine_days():
    t = _r5_text("s138", background="M/s Brahmaputra Auto LLP, Guwahati, Dealer Code CEAT/E/GHY/0318; credit terms "
                                    "are 120 days from invoice date")
    assert "on credit terms of 120 (one hundred twenty) days from the date of invoice" in t


def test_recheck_jurisdiction_place_is_a_name_and_exclusive_is_said_once():
    d = [_Doc("21.1 The courts of competent jurisdiction at Ernakulam shall have exclusive jurisdiction.")]
    assert K.jurisdiction_clause(d) == ("21.1", "Ernakulam", True)
    assert K.jurisdiction_clause([_Doc("21.1 The courts at Mumbai and Pune shall have jurisdiction.")])[1] == "Mumbai"
    assert K.jurisdiction_clause([_Doc("21.1 Subject to the jurisdiction of the courts of the State of Kerala.")]) \
        is None
    t = _r5_text("termination", jurisdiction="Ernakulam (exclusive)", jurisdiction_clause="")
    assert "the exclusive jurisdiction of the courts at Ernakulam." in t and "(exclusive)" not in t


def test_recheck_fm_rows_that_cannot_be_diverted_are_claimed():
    for lab in ("Ambernath, non-divertible", "Ambernath, cannot be diverted", "Ambernath, not divertible"):
        c = copy.deepcopy(R5.fm)
        c["quantities"] = [dict(period=lab, sched="600", done="0", pend="600", due="24.12.2026"),
                           dict(period="Nashik, divertible", sched="300", done="0", pend="300", due="24.12.2026")]
        kept, out = D.fm_rows(c)
        assert [r["period"] for r in kept] == [lab] and [r["period"] for r in out] == ["Nashik, divertible"], lab


def test_recheck_fm_warning_reads_counts_not_sizes():
    c = copy.deepcopy(R5.fm)
    c["affected"] = "Deliveries of 11R22.5 tyres to the Ambernath depot are prevented."
    assert "quantities table claims" not in flags("fm", c)
    c["affected"] = "Deliveries of 600 11R22.5 tyres are prevented."
    assert "quantities table claims 900 units, but the affected obligations say 600" in flags("fm", c)


def test_recheck_goods_paragraph_note_dash_and_title_clause():
    t = _r5_text("termination", stock_held="Tyres - 240 nos, tubes - 120 nos; statement to be called for")
    assert "Agreement: tyres - 240 nos., tubes - 120 nos. You hold them" in t
    # the wind-down cites the title clause itself: it stays
    t2 = _r5_text("termination", _clauses=[], stock_clause="10.3",
                  wind_down="return all goods, which remain the Company's property (Clause 10.3); pay all amounts "
                            "then due to the Company (Clause 17.1(a) of the Agreement)")
    assert "the property of the Company under Clause 10.3 of the Agreement:" in t2
    # the figure goes after the whole bracket
    assert ("pay all amounts then due to the Company (Clause 17.1(a) of the Agreement), being INR 3,18,000/- "
            "(Rupees Three Lakh Eighteen Thousand Only)") in t2


def test_recheck_memo_dates_follow_the_cheques():
    case = dict(notice_date="2026-12-16")
    t = D.in_time_line(case, [dict(memo_recd="2026-12-05")] * 2 + [dict(memo_recd="2026-11-30")])
    assert "on 30.11.2026 and 05.12.2026, and" in t and "respectively" not in t
    # the memo's own date never stands in for its receipt
    assert "[\u25cf" in D.in_time_line(case, [dict(memo="2026-12-05"), dict(memo="2026-11-30")])
    t = D.in_time_line(case, [dict(memo_recd="2026-12-06"), dict(memo_recd="2026-12-01")])
    assert "on 06.12.2026 and 01.12.2026 respectively" in t


def test_recheck_several_cease_and_desist_noticees_get_the_samples_salutation():
    assert D.salutation(dict(noticee_type="Company + directors", noticee_name="M/s X Ltd"), "cnd") == "Dear Sir/Madam,"
    assert D.salutation(dict(noticee_type="Company + directors", noticee_name="M/s X Ltd"), "generic") == "Sir/Madam,"


# ---------------------------------------------------------------- hosted check, 24.12.2026
# What the testers' own 22.12 matters still got wrong, drafted on the live model.
_TSA_THIRD = (
    "The Transporter was required to hold the Company's goods in safe custody at all times while in its possession, "
    "including at any transit godown; to take out and maintain at all times during the term, at its own cost, a "
    "goods-in-transit and storage insurance policy for a sum insured of not less than INR 5,00,00,000 covering the "
    "Company's goods in its custody, whether in transit or at any transit godown, and to furnish a copy of the policy "
    "and every renewal to the Company within 7 (seven) days of issue; and not to sub-contract the whole or any part "
    "of the services without the prior written consent of the Company.")


def test_hosted_duties_said_of_the_transporter_get_their_own_clauses():
    t = _r5_text("breach", obligation=_TSA_THIRD)
    assert "Under Clause 3.1 of the Agreement, you were required to hold" in t
    assert "Under Clause 9.1, you were required to take out" in t and "at your own cost" in t
    assert "Under Clause 11.1, you were required not to sub-contract" in t
    assert "In terms of Clause 12.1 of the Agreement, you were required" not in t


@pytest.mark.parametrize("said,place", [
    ("the courts at Mumbai shall have exclusive jurisdiction", "Mumbai"),
    ("Courts at Mumbai (exclusive)", "Mumbai"), ("Mumbai courts", "Mumbai"), ("Mumbai", "Mumbai"),
    ("courts in Mumbai shall have jurisdiction (Clause 16.1)", "Mumbai"),
    ("exclusive jurisdiction of the courts at New Delhi", "New Delhi"),
    ("Courts at Ernakulam, Kerala", "Ernakulam, Kerala"), ("", ""),
    ("the courts at Chennai alone shall have jurisdiction, Clause 20.1", "Chennai"),
])
def test_hosted_jurisdiction_answer_gives_the_bare_place(said, place):
    assert D.court_place(said) == place


def test_hosted_jurisdiction_sentence_reads_right_in_every_type_that_prints_it():
    said = "the courts at Mumbai shall have exclusive jurisdiction"
    t = _r5_text("breach", jurisdiction=said, jurisdiction_clause="16.1")
    assert "the exclusive jurisdiction of the courts at Mumbai, in terms of Clause 16.1 of the Agreement." in t
    for kind in ("termination", "generic", "cnd"):
        t = _r5_text(kind, jurisdiction=said)
        assert "courts at Mumbai" in t and "Mumbai shall have" not in t and "courts at the courts" not in t, kind


@pytest.mark.parametrize("oo", [
    "3,180 tyres as on 15.12.2026 accepted and not yet delivered", "3,180 tyres as on 15.12.2026",
    "3,180 tyres accepted and not yet delivered as on 15.12.2026", "3,180 tyres"])
def test_hosted_open_orders_are_dated_once(oo):
    t = _r5_text("price", open_orders=oo)
    assert t.count("not yet delivered") == 1 and "3,180 tyres accepted and not yet delivered" in t


def test_hosted_quotation_ending_a_sentence_takes_no_second_stop():
    assert C.end_stop("the website states \"3 year warranty on all tyres.\"") .endswith("tyres.\"")
    assert "tyres.\u201d Next" in C.finish("It states \"warranty on all tyres.\". Next.")
    assert C.finish("the card is headed \"CEAT WARRANTY CARD\".").endswith("CARD\u201d.")


def test_hosted_presentation_dates_in_the_table_are_not_called_missing():
    from core.validate import missing_optional_keys
    case = dict(cheques=[dict(no="1", pres="2026-11-16", memo="2026-11-20"), dict(no="2", pres="2026-11-26", memo="")])
    keys = missing_optional_keys("s138", case)
    assert "presented_date" not in keys and "memo_date" in keys


def test_hosted_one_spelling_of_the_party_and_of_clause():
    t = _r5_text("generic", firm_name="M/s Nilgiri Tyre Centre",
                 gen_facts="The Company and M/s NILGIRI TYRE CENTRE executed the Agreement. Under clause 1.1, the "
                           "Company lent the equipment. Sub-clause 2 is not used.")
    assert "NILGIRI TYRE CENTRE" not in t and "M/s Nilgiri Tyre Centre executed" in t
    assert "Under Clause 1.1" in t and "Sub-clause 2" in t


# ---------------------------------------------------------------- edge cases, 24.12.2026
@pytest.mark.parametrize("kind,key", [
    ("termination", "jurisdiction"), ("breach", "jurisdiction"), ("generic", "jurisdiction"),
    ("breach", "agreement_date"), ("price", "clause_no"), ("s138", "notice_date"), ("cnd", "mode")])
@pytest.mark.parametrize("said", ["N/A", "TBC", "not known", "-", "to be confirmed"])
def test_edge_a_placeholder_is_not_printed_as_the_answer(kind, key, said):
    case = dict(copy.deepcopy(R5.CASES[kind][1]), **{key: said})
    blank_ = dict(case, **{key: ""})
    assert D.to_text(kind, case) == D.to_text(kind, blank_)
    assert "Read as not answered" in flags(kind, case)


def test_edge_a_critical_placeholder_blocks_the_notice():
    r = validate("recovery", dict(RECOVERY_FIXED, noticee_name="N/A"))
    assert r.blockers
    from core.schema import placeholders
    assert placeholders(dict(a="Nil", b="No", c="None", d="Navi Mumbai", e="श्री राम", _x="N/A")) == []


@pytest.mark.parametrize("kind,case", [("recovery", RECOVERY_FIXED), ("s138", R5.CASES["s138"][1])])
@pytest.mark.parametrize("amt", ["0", "-500", "0.00"])
def test_edge_an_amount_of_nought_blocks_and_does_not_crash(kind, case, amt):
    c = dict(copy.deepcopy(case), amount=amt)
    assert "INR 0/-" not in D.to_text(kind, c) and "INR -500" not in D.to_text(kind, c)
    assert validate(kind, c).blockers


def test_edge_no_interest_accrued_prints_no_empty_figure():
    notes = []
    c = dict(copy.deepcopy(RECOVERY_FIXED), notice_date="2024-02-29")
    D.build("recovery", c, notes)
    t = D.to_text("recovery", c)
    assert "INR 0/-" not in t and "()" not in t and any("No interest has accrued" in n for n in notes)


def test_edge_court_answers_without_a_place_and_odd_characters():
    assert D.court_place("courts") == "" and D.court_place("subject to Kolkata jurisdiction only") == "Kolkata"
    assert D.court_place("Navi Mumbai") == "Navi Mumbai"
    t = _r5_text("price", open_orders="\\g<0> 3,180 tyres \\1")
    assert "open orders for the open orders" not in t
    assert C.finish("which is due to expire on on receipt of this notice.") == "which is due to expire on receipt of this notice."


@pytest.mark.parametrize("kind,case,company,role", [
    ("recovery", RECOVERY_FIXED, "Company + directors", "director"),
    ("s138", R5.CASES["s138"][1], "Company + directors", "designated partner"),
    ("recovery", RECOVERY_FIXED, "Partnership firm + partners", "partner")])
def test_edge_one_director_is_its_director(kind, case, company, role):
    c = dict(copy.deepcopy(case), noticee_type=company)
    c["directors"] = c["directors"][:1]
    t = D.to_text(kind, c)
    assert f"is its {role} responsible for its management" in t
    assert "are its" not in t and "are liable under Section 141" not in t


def test_edge_a_company_with_no_director_named_is_not_a_proprietor():
    c = dict(copy.deepcopy(RECOVERY_FIXED), noticee_type="Company + directors", directors=[])
    t = D.to_text("recovery", c)
    assert "sole proprietor" not in t and "[●" not in t and "jointly and severally" not in t
    assert "are a company registered in India engaged in the business" in t and "Noticee No." not in t


# ============================================================ round six ===
# "CEAT Console Open Item Decisions" (28.12.2026): the testers' 24.12.2026
# drafts, and the same facts in other words.
from core import fixtures_round6 as R6                       # noqa: E402


def _r6(name, **kw):
    kind, c = R6.CASES[name]
    return kind, dict(copy.deepcopy(c), **copy.deepcopy(kw))


def _r6_text(name, **kw):
    return text(*_r6(name, **kw)).replace("\u201c", '"').replace("\u201d", '"')


@pytest.mark.parametrize("name,must,never", [
    ("breach", ["Clauses 3.1, 9.1 and 11.1.", "Under Clause 3.1 of the Agreement, you were required to hold the goods in safe "
                "custody", "INR 5,00,00,000/-", "you are liable for the whole of the loss", "referred to arbitration in terms of "
                "Clause 16.1 of the Agreement and, subject thereto, to the jurisdiction of the courts at Mumbai"],
     ["internal email", "shall NOT", "CEAT's", "4120000"]),
    ("cnd", ["2 | CEAT device / logo | 302412 | 12 |", "courts at Mumbai, the Company actually and voluntarily carrying on "
             "business"], ["Ludhiana have", "courts at Ludhiana"]),
    ("fm", ["| Pending | Claimed |", "Total | 2,400 | 0 | 2,400 | 900 |", "(c) the supply of 600 tyres of 295/80 R22.5 from Nashik.",
            "Order No. DC/TNE/DM/2026/1194 dated 13.12.2026"], ["electrical inspection", "Order No.\n", "and District Collector"]),
    ("termination", ["reserves its option under Clause 17.1(b) to repurchase the unsold stock at invoice price less 5%"],
     ["the property of the Company", "you shall continue to perform its"]),
    ("recovery", ["shall refer the dispute to arbitration in terms of Clause 20.1 of the Agreement", "Under the Dealership Agreement "
                  "executed at Coimbatore on 01.07.2019 (\"the Agreement\"), the Company appointed you"],
     ["legal proceedings", "Dealership under the Dealership", "courts at"]),
    ("recovery_offer", ["shall refer the dispute to arbitration in terms of Clause 20.1", "within 4 (four) days"],
     ["legal proceedings", "courts at"]),
    ("consumer", ["INR 1,65,000/-", "ur records"], ["CEAT records", "165000"]),
    ("s138", ["[\u25cf date the bank's return memo was received]", "That Noticee No. 1 has at all material times been a dealer"],
     ["on or after those dates"]),
])
def test_round_six_tester_decisions(name, must, never):
    t = _r6_text(name)
    assert not [m for m in must if m not in t], f"{name}: lost"
    assert not [m for m in never if m in t], f"{name}: still prints"


@pytest.mark.parametrize("i", range(len(R6.VARIANTS)))
def test_round_six_in_other_words(i):
    name, kw, must, never = R6.VARIANTS[i]
    t = _r6_text(name, **kw).replace('"', "")
    assert not [m for m in must if m not in t], (name, t)
    assert not [m for m in never if m in t], (name, t)


def _recd(*dates):
    return [dict(c, memo_recd=d) for c, d in zip(copy.deepcopy(R4.s138["cheques"]), dates)]


def test_round_six_cheque_notice_is_held_until_the_memo_receipt_date_is_given():
    r = validate(*_r6("s138"))
    assert not r.ok and any("772118, 772131" in b and "Memo received on" in b for b in r.blockers)
    assert validate(*_r6("s138", cheques=_recd("about 22.11.2026", "01.12.2026"))).ok
    r = validate(*_r6("s138", cheques=_recd("22.11.2026", "")))
    assert not r.ok and any("772131" in b and "772118" not in b for b in r.blockers)
    # words are not a date; nor is one before the memo or after the notice
    assert not validate(*_r6("s138", cheques=_recd("last week", "01.12.2026"))).ok
    assert any("before its own date" in b for b in validate(*_r6("s138", cheques=_recd("18.11.2026", "01.12.2026"))).blockers)
    assert any("after the date of this notice" in b
               for b in validate(*_r6("s138", cheques=_recd("22.11.2026", "20.12.2026"))).blockers)


def test_round_six_the_thirty_days_run_from_receipt():
    # the memos are more than 30 days old, their receipt is not: in time
    kind, c = _r6("s138", notice_date="2026-12-31", cheques=_recd("05.12.2026", "06.12.2026"))
    r = validate(kind, c)
    assert r.ok, r.blockers
    assert "05.12.2026 and 06.12.2026 respectively" in text(kind, c) and "not the subject of this notice" not in text(kind, c)
    # both received too long ago: held
    assert not validate(*_r6("s138", notice_date="2027-01-20", cheques=_recd("05.12.2026", "06.12.2026"))).ok


def test_round_six_typed_receipt_dates_keep_their_about():
    from core import freetext as FT
    base = "Cheque no. 772118 dated 12.11.2026 for Rs. 2,75,000 drawn on Axis Bank returned unpaid on 20.11.2026; "
    for said, want in (("memo received on or about 22.11.2026.", "about 2026-11-22"),
                       ("memo was received by us about 22.11.2026.", "about 2026-11-22"),
                       ("CEAT received the bank's return memo on 22.11.2026.", "2026-11-22")):
        assert FT._cheques(base + said)[0]["memo_recd"] == want, said


_SURVEY = _Doc("SURVEY REPORT\n1. The fire began at the electrical distribution board.\n"
               "2. No fire detection or suppression system was installed\nat the godown.\n"
               "3. Tyres were stacked directly against the wall carrying the distribution board.\n"
               "4. The Khurda premises were never notified to CEAT.\n3.1 The Transporter shall notify every godown.")
_LOG = _Doc("MITIGATION LOG\nApplication made on 14.12.2026 to the Tahsildar, Dombivli for a movement pass in terms of the order.\n"
            "Available stock is to be allocated on priority to the MCW December schedule.")


def _say(**facts):
    import json as _j
    return lambda messages: _j.dumps({"facts": {k[1:]: v for k, v in facts.items()}})


def test_round_six_facts_the_reading_left_out_are_added_once_and_checked(monkeypatch):
    f = A._complete("breach", {}, [_SURVEY], A.Found(values={"breach_facts": "The policy expired on 31.10.2026."}), chat=_say(
        _1="No fire detection or suppression system was installed at the godown.",
        _2="The tyres were stacked directly against the wall carrying the distribution board.",
        _3="The Khurda premises were not notified to the Company on 01.01.2026."))
    got = f.values["breach_facts"]
    assert "No fire detection" in got and "stacked directly against the wall" in got
    assert "01.01.2026" not in got                           # a date the papers do not give is refused
    assert any("premises were never notified" in n and "Consider adding" in n for n in f.notes)
    # once: not again when the person has taken it out
    done = f.values["_completed"]["breach_facts"]["done"]
    again = A._left_out("breach", got, [_SURVEY])
    assert [m[0] for m in again] == ["premises used without notice to the Company"] and len(done) == 2
    f2 = A._complete("breach", {"breach_facts": "The policy expired.", "_from_docs": ["breach_facts"],
                                "_completed": done + ["breach_facts: premises used without notice to the Company"]},
                     [_SURVEY], A.Found(), chat=_say(_1="x"))
    assert "breach_facts" not in f2.values and not f2.notes


def test_round_six_missed_mitigation_steps_and_a_typed_answer_left_alone():
    chat = _say(_1="The Company applied on 14.12.2026 to the Tahsildar, Dombivli for a movement pass in terms of the order.",
                _2="Available stock is to be allocated on priority to the MCW December schedule.")
    f = A._complete("fm", {}, [_LOG], A.Found(values={"mitigation": "A surveyor was appointed on 13.12.2026."}), chat=chat)
    t = _r6_text("fm", mitigation=f.values["mitigation"])
    assert "(b) the Company applied on 14.12.2026 to the Tahsildar, Dombivli for a movement pass" in t
    assert "allocated on priority" in t
    typed = A._complete("fm", {"mitigation": "Surveyor appointed."}, [_LOG], A.Found(), chat=chat)
    assert "mitigation" not in typed.values and sum("Consider adding" in n for n in typed.notes) == 2
    # with no model the papers' sentence is shown, not lost and not pasted in
    bare = A._complete("fm", {}, [_LOG], A.Found(values={"mitigation": "A surveyor was appointed."}),
                       chat=lambda m: "not json")
    assert bare.values["mitigation"] == "A surveyor was appointed." and any("movement pass" in n for n in bare.notes)


def test_round_six_custody_clause_is_a_note_over_a_typed_obligation():
    kind, c = _r6("breach", _from_docs=[])
    notes = []
    D.build(kind, c, notes)
    assert "Clause 3.1 of the Agreement" not in text(kind, c)
    assert any("Clause 3.1" in n and "Consider adding" in n for n in notes)


@pytest.mark.parametrize("period", ["not less than 90 (ninety) days' prior written notice", "at least 90 (ninety) days",
                                    "a minimum period of 90 (ninety) days", "90 (ninety) days' written notice",
                                    "a period of not less than 90 (ninety) days"])
def test_round_six_termination_takes_effect_on_one_date(period):
    # Hosted check, 28.12.2026: "to take effect on the expiry of not less than 90 (ninety) days".
    t = _r6_text("termination", notice_period=period)
    assert "to take effect on the expiry of 90 (ninety) days from the date of receipt of this notice" in t


def test_round_six_a_step_an_order_only_allows_is_shown_not_stated():
    doc = _Doc("Movement passes may be obtained on application to the Tahsildar, Dombivli.\n\n"
               "Priority allocation on recommissioning to the affected schedule.")
    f = A._complete("fm", {}, [doc], A.Found(values={"mitigation": "A surveyor was appointed."}), chat=_say(
        _1="The Company applied to the Tahsildar, Dombivli for movement passes.",
        _2="Priority allocation on recommissioning will be given to the affected schedule."))
    assert "Tahsildar" not in f.values["mitigation"] and "Priority allocation on recommissioning" in f.values["mitigation"]
    assert any("Movement passes may be obtained" in n and "do not show that CEAT took it" in n for n in f.notes)


# ---------------------------------------------------------------- round seven
# "CEAT_Console_Gaps_29122026": seven gaps in the drafts of 29.12.2026, and what
# reading those drafts in full turned up beside them.
from core import fixtures_round7 as R7                       # noqa: E402
from core import validate as V                                # noqa: E402


def _r7(name, **kw):
    kind, c = R7.CASES[name]
    return kind, dict(copy.deepcopy(c), **copy.deepcopy(kw))


def _r7_text(name, **kw):
    return text(*_r7(name, **kw)).replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")


def _r7_notes(name, **kw):
    notes = []
    D.build(*_r7(name, **kw), notes)
    return " | ".join(notes)


@pytest.mark.parametrize("name,must,never", [
    ("s138", ["been an authorised dealer of the Company under dealer code CEAT/E/GHY/0318, on credit terms of 30 (thirty) days "
              "from the date of invoice."], ["That dealership", "the Company/E/GHY"]),
    ("fm", ["the December 2026 Schedule No. MCW/DS/2026/12 shown as claimed below:", "as Clause 14.3 requires",
            "invokes force majeure in respect of the December 2026 Schedule No. MCW/DS/2026/12",
            "at the Company's Ambernath Plant, MIDC Addl. Ambernath, District Thane"],
     ["movement passes", "Tahsildar", "14.2, 14.3", "Clauses 14.2 and 14.3 require"]),
    ("consumer", ["Sahyadri Tyre House, Pune describes itself as an authorised dealer of the Company", "We allowed the claim",
                  "Our records do not contain proof"], ["We record identify", "this draft", "CEAT allowed", "as an authorised dealer. "]),
    ("breach", ["your transit godown"], ["godown of M/s Konark Roadlines", "it has entrusted"]),
    ("cnd", ["14.02.1975", "13.02.2032"], ["goods: tyres", "applied 1975"]),
    ("price", ["the movement in the Composite Raw Material Index"], ["the reason composite", "owing to composite"]),
    ("renewal", ["Mr. Jignesh Patel"], ["Mr. Jignesh Patel, Designated Partner", "stock/property"]),
])
def test_round_seven_tester_gaps(name, must, never):
    t = _r7_text(name)
    for m in must:
        assert m in t, m
    for n in never:
        assert n not in t, n


@pytest.mark.parametrize("name", list(R7.CASES))
def test_round_seven_every_paragraph_is_a_sentence_and_names_no_working_paper(name):
    kind, c = _r7(name)
    assert not V.own_workings_left(text(kind, c))
    r = validate(kind, c)
    assert not [x for s, x in r.flags if s == "crit" and "sentence" in x], r.flags


@pytest.mark.parametrize("said,want", [
    ("dealer code CEAT/E/GHY/0318, dealership, 30 days credit",
     "an authorised dealer of the Company under dealer code CEAT/E/GHY/0318, on credit terms of 30 (thirty) days"),
    ("Dealership since 2019; code CEAT/E/GHY/0318", "an authorised dealer of the Company since 2019 under dealer code CEAT/E/GHY/0318."),
    ("non-exclusive dealership\ndealer code CEAT/E/GHY/0318\npayment within 30 days of invoice",
     "a non-exclusive dealer of the Company under dealer code CEAT/E/GHY/0318, on credit terms of 30 (thirty) days"),
    ("Distributor; credit terms: 60 days", "a distributor of the Company, on credit terms of 60 (sixty) days"),
])
def test_round_seven_dealing_notes_become_one_sentence(said, want):
    out, note = C.fit_background(said, {}, False)
    assert want in out and ";" not in out and not note and not C.not_a_sentence(out)
    assert "Noticee No. 1 has" in C.fit_background(said, {}, True)[0]


@pytest.mark.parametrize("said", ["dealer; Guwahati; good payer", "dealership; long standing"])
def test_round_seven_notes_that_make_no_sentence_are_left_out_with_a_note(said):
    out, note = C.fit_background(said, {}, False)
    assert out == "" and "one sentence" in note


@pytest.mark.parametrize("said,bad", [
    ("That dealership; dealer code X/1; credit terms are 30 days.", True),
    ("The equipment on loan.", True), ("No cover from 01.11.2026.", True),
    ("The dealer paid late; long standing.", True),
    ("That you are liable.", False), ("The Company relies on the agreement; the invoices; and the return memo.", False),
    ("The Company relies on: the agreement; the invoices.", False),
    ("The goods were lost in the fire; the insurer was told.", False),
])
def test_round_seven_a_paragraph_needs_a_verb(said, bad):
    assert bool(C.not_a_sentence(said)) is bad


@pytest.mark.parametrize("step,only", [
    ("Applications for movement passes may be made to the Tahsildar, Ambernath.", True),
    ("The Company may apply for passes.", True), ("The Company is entitled to seek a pass.", True),
    ("Passes are to be obtained from the Tahsildar.", True), ("Movement is permitted with a pass.", True),
    ("CEAT could shift production to Halol.", True),
    ("The Company applied on 14.12.2026 to the Tahsildar for a pass so that despatch may resume.", False),
    ("Application made to the Tahsildar for a movement pass.", False),
    ("Available stock is to be allocated on priority to the MCW December schedule.", False),
    ("A surveyor was appointed, who may visit again.", False), ("Goods are being moved as the order allows.", False),
])
def test_round_seven_a_permission_is_not_a_step(step, only):
    assert D.only_allowed(step) is only


def test_round_seven_the_permission_is_asked_about_and_the_other_steps_stay():
    t = _r7_text("fm")
    assert "(a) a surveyor was appointed on 13.12.2026" in t.lower() and "600 tyres of size 295/80 R22.5 from Nashik" in t
    assert "Has CEAT taken this step?" in _r7_notes("fm")
    alone = _r7_text("fm", mitigation="Applications for movement passes may be made to the Tahsildar, Ambernath.")
    assert "Tahsildar" not in alone and "is taking the following step to mitigate" in alone


@pytest.mark.parametrize("paper,no", [
    ("Schedule No.: MCW/DS/2026/12", "MCW/DS/2026/12"), ("Delivery Schedule No | MCW/DS/2026/12 | Date", "MCW/DS/2026/12"),
    ("DELIVERY SCHEDULE\nRef: MCW/DS/2026/12", "MCW/DS/2026/12"), ("Schedule No. MCW/DS/\n2026/12", "MCW/DS/2026/12"),
    ("Delivery schedule number MCW-26/12", "MCW-26/12"), ("Schedule No. 1 to the Agreement", ""), ("Schedule: A", ""),
    ("schedule 14.12.2026/16.12.2026", ""), ("the December schedule 295/80 R22.5", ""),
])
def test_round_seven_schedule_number_is_read_whole_or_not_at_all(paper, no):
    assert (K.schedule_no([paper]) or "") == no


def test_round_seven_a_schedule_number_only_in_the_papers_is_flagged():
    kind, c = _r7("fm", fm_schedule="")
    c["quantities"] = [dict(r, period=r["period"].replace("MCW/DS/2026/12", "").strip()) for r in c["quantities"]]
    assert "MCW/DS/2026/12" not in text(kind, c)
    r = validate(kind, c, [A.Doc(name="schedule.txt", text="Delivery Schedule No. MCW/DS/2026/12 dated 16.11.2026")])
    assert any(s == "crit" and "MCW/DS/2026/12" in x for s, x in r.flags)


@pytest.mark.parametrize("said,want", [
    ("as Clauses 14.2, 14.3 requires:", "as Clauses 14.2 and 14.3 require:"),
    ("Clauses 9.1, 11.1 and 12.1 provides that", "Clauses 9.1, 11.1 and 12.1 provide that"),
    ("The breach of Clauses 3.1 and 9.1 is material.", "The breach of Clauses 3.1 and 9.1 is material."),
])
def test_round_seven_plural_clauses_take_a_plural_verb(said, want):
    assert C.finish(said, "breach") == want


@pytest.mark.parametrize("said,want", [
    ("CEAT records identify the dealer.", "Our records identify the dealer."),
    ("CEAT records reveal no claim.", "Our records reveal no claim."),
    ("CEAT records also prove supply.", "Our records also prove supply."),
    ("As per CEAT records, the claim was lodged.", "As per our records, the claim was lodged."),
    ("CEAT records that the claim was late.", "We record that the claim was late."),
    ("CEAT records its objection.", "We record its objection."),
    ("CEAT requested a copy.", "We requested a copy."),
    ("CEAT branded tyres were sold.", "CEAT branded tyres were sold."),
])
def test_round_seven_ceat_records_noun_or_verb(said, want):
    assert C.finish(said, "consumer") == want


@pytest.mark.parametrize("said,want", [
    ("The documents supplied for this draft do not show it.", "The documents do not show it."),
    ("Our records, as provided for the draft, show the sale.", "Our records show the sale."),
    ("The records available for drafting this reply are silent.", "The records are silent."),
    ("The demand draft for INR 5,000/- was returned.", "The demand draft for INR 5,000/- was returned."),
    ("The terms in this draft agreement stand.", "The terms in this draft agreement stand."),
])
def test_round_seven_the_draft_is_never_named(said, want):
    got = C.finish(said, "consumer")
    assert got == want and not V.own_workings_left(got)


@pytest.mark.parametrize("said,held", [
    ("as recorded in our internal email", True), ("The drafting console could not read the memo", True),
    ("This draft reply is based on the uploaded document", True),
    ("the console was damaged", False), ("The demand draft was returned", False), ("\u201cin this draft\u201d, the notice says", False),
])
def test_round_seven_a_notice_naming_the_console_or_internal_papers_is_held(said, held):
    assert bool(V.own_workings_left(said)) is held


def test_round_seven_naming_the_draft_holds_the_notice():
    kind, c = _r7("consumer")
    c["paras"][6]["text"] = "This draft reply does not deal with the hire charges."
    assert any("draft" in b for b in validate(kind, c).blockers)


@pytest.mark.parametrize("said", [
    "Sahyadri Tyre House is our authorised dealer.",
    "We confirm that M/s Sahyadri Tyre House is an authorised CEAT dealer.",
    "Our records show M/s Sahyadri Tyre House, Pune as an authorised dealer of CEAT Limited and invoice STH/1 dated 14.03.2026.",
    "The tyres were sold by M/s Sahyadri Tyre House, an authorised dealer of CEAT, on 14.03.2026.",
    "As per our records, the dealer was appointed as an authorised dealer of CEAT.",
])
def test_round_seven_one_position_on_the_dealer(said):
    c = dict(dealer="M/s Sahyadri Tyre House, Pune", dealer_authorised="Yes")
    got, odd = D.dealer_voice(said, c)
    assert "describes itself as an authorised dealer of the Company" in got and not odd
    assert "Company and invoice" not in got and ", The dealer" not in got


def test_round_seven_dealer_wording_that_cannot_be_put_right_is_flagged_and_theirs_is_left():
    c = dict(dealer="M/s Sahyadri Tyre House, Pune", dealer_authorised="Yes")
    for said in ("CEAT appointed M/s Sahyadri Tyre House as authorised dealer in 2019.", "M/s Sahyadri Tyre House was authorised by us."):
        assert D.dealer_voice(said, c)[1] == [said]
    theirs = "The Said Notice says it bought from your authorised dealer M/s Sahyadri Tyre House."
    assert D.dealer_voice(theirs, c) == (theirs, [])


@pytest.mark.parametrize("said,want", [
    ("The insurance policy No. GIT/OR/2025/44187 for M/s Konark Roadlines Private Limited expired on 31.10.2026.",
     "your insurance policy No. GIT/OR/2025/44187 expired on 31.10.2026."),
    ("A fire occurred at the transit godown of M/s Konark Roadlines Private Limited.", "A fire occurred at your transit godown."),
    ("The goods were entrusted to M/s Konark Roadlines Private Limited.", "The goods were entrusted to you."),
])
def test_round_seven_the_noticee_is_you(said, want):
    assert C.noticee_named(said, "M/s Konark Roadlines Private Limited").lower() == want.lower()


# Hosted check, 30.12.2026: four wording points the live redrafts showed.
def test_round_seven_breaches_are_plural_all_through_or_not_at_all():
    t = _r7_text("breach")
    assert "The said breaches subsist" in t and "remedy/cure the aforesaid breaches within" in t
    assert not re.search(r"\b(?:aforesaid|said|the) breach\b(?! of)", t), t        # the subject line too
    one = text(*_r4("breach", obligation="Under Clause 9.1 the Transporter shall maintain insurance.", clause_no="9.1"))
    if "The said breach subsists" in one or "the breach subsists" in one:
        assert "aforesaid breach within" in one and "breaches" not in one


@pytest.mark.parametrize("said,want", [
    ("If the breach is not remedied, the Company may terminate.", "If the breaches are not remedied, the Company may terminate."),
    ("Should you fail to cure the said breach within the period", "Should you fail to cure the said breaches within the period"),
    ("The breach of Clause 9.1 is material.", "The breach of Clause 9.1 is material."),
    ("any breach", "any breach"),
])
def test_round_seven_breach_to_breaches(said, want):
    assert D._breaches(said) == want


@pytest.mark.parametrize("last,gone", [
    ("Proceedings, if required, are contemplated before the courts at Coimbatore.", True),
    ("Any legal proceedings shall be subject to the jurisdiction of the courts at Coimbatore.", True),
    ("Such proceedings will be instituted in the competent courts at Coimbatore.", True),
    ("Proceedings for possession and damages will be filed before the courts at Coimbatore.", False),
    ("Legal proceedings shall be subject to the exclusive jurisdiction of the courts at Coimbatore.", False),
    ("Proceedings are contemplated before the courts at Chennai.", False),
])
def test_round_seven_the_courts_are_named_once(last, gone):
    first = "If you do not comply, the Company will take back its equipment."
    li = [first + " " + last, last]
    out = D.one_forum(li, "Coimbatore")
    assert (out == [last]) is gone and li[0] == (first if gone else first + " " + last)
    assert li[1] == last                                     # a paragraph is never emptied


def test_round_seven_generic_names_the_courts_once():
    t = _r7_text("generic", jurisdiction="Coimbatore")
    assert t.count("courts at Coimbatore") == 1 and "without prejudice" in t.lower() and "\n7. If the demands" in t
    assert "last paragraph names the courts at Coimbatore" in _r7_notes("generic", jurisdiction="Coimbatore")


def test_round_seven_the_record_is_not_repeated_in_the_para_wise_reply():
    copy_ = "Copy was furnished to your client through the dealer on 09.11.2026."
    kind, c = _r7("consumer")
    insp = C.end_stop(c["inspection"].strip()) + " " + copy_
    c["inspection"] = insp
    before = c["paras"][5]["text"]
    c["paras"][5]["text"] = before + " " + copy_
    t, notes = text(kind, c), []
    D.build(kind, c, notes)
    assert t.count(copy_) == 1 and "We allowed the claim for three tyres" in t
    assert any("already stated in the" in n and "Para 6" in n for n in notes)
    # an answer that is nothing else is kept: a paragraph has to be answered
    c["paras"][5]["text"] = copy_
    assert text(kind, c).count(copy_) == 2


def test_round_seven_supply_the_event_does_not_touch_is_not_asked_about():
    kw = dict(mitigation="A surveyor was appointed on 13.12.2026.\n"
              "CEAT can continue supply of 520 tyres of size 10.00-20 16PR from Nashik because that quantity is not affected.\n"
              "Applications for movement passes may be made to the Tahsildar, Ambernath.")
    notes = []
    D.build(*_r7("fm", **kw), notes)
    asked = next(n for n in notes if "Has CEAT taken this step?" in n)
    assert "Tahsildar" in asked and "520" not in asked
    assert any("does not affect" in n and "520 tyres" in n for n in notes)
    assert "continue supply" not in _r7_text("fm", **kw)
