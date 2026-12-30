"""The question set and the field model.

One flat list of questions per notice type, exactly as the console shows them.
`critical` marks the handful of fields a notice cannot assert without —
everything else is optional and renders as [● ...] if left open.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field

from .words import find_amounts, to_float


@dataclass
class Q:
    id: str
    ask: str
    fills: list[str]                     # field keys this answer supplies
    kind: str = "textarea"               # textarea | text | date | choice | chips | table | period
    hint: str = ""
    ph: str = ""
    options: list = field(default_factory=list)
    attach: bool = False                 # show the inline uploader
    rows: int = 3
    table: str = ""                      # for kind == "table"
    # Shown only when this returns True for the case — the details of an
    # earlier notice are asked once "Yes" is picked, not of everyone.
    when: object = None

    def applies(self, case: dict) -> bool:
        return self.when is None or bool(self.when(case))


MODES = ["BY SPEED POST",
         "BY SPEED POST AND EMAIL",
         "BY REGISTERED POST A.D.",
         "BY REGISTERED POST A.D. AND EMAIL",
         "BY REGISTERED POST A.D. AND SPEED POST",
         "THROUGH SPEED POST / EMAIL / WHATSAPP",
         "BY EMAIL", "BY WHATSAPP", "BY COURIER", "BY HAND DELIVERY"]
# Modes that put the notice in the post, so it needs a full postal address.
POSTAL_MODES = ("SPEED POST", "REGISTERED POST", "COURIER")

# human labels for every field key the app can hold
LABELS = {
    "noticee_type": "Noticee type", "noticee_name": "Noticee name",
    "noticee_address": "Address", "firm_name": "Proprietorship concern",
    "business": "Nature of the company's business", "directors": "Directors",
    "background": "How the dealing arose", "relationship": "How the dealing arose",
    "invoices": "Invoices", "cheques": "Cheque particulars", "soa": "Statement of account",
    "presented_date": "Date presented", "dishonour_date": "Date of dishonour",
    "dishonour_reason": "Reason on the memo", "memo_date": "Bank memo date",
    "part_payment": "Part-payments", "part_paid": "Part-payment received (INR)",
    "part_paid_date": "Part-payment date", "amount": "Amount", "amount_words": "Amount in words",
    "as_on_date": "Outstanding as on", "interest": "Interest rate",
    "interest_from": "Interest runs from",
    "principal": "Principal component", "tax": "GST / tax component",
    "jurisdiction": "Place of jurisdiction", "prior": "Prior notice",
    "prior_date": "Prior notice date", "prior_ref": "Prior notice subject",
    "current_instrument": "This notice covers only",
    "mode": "Mode of service", "signatory_name": "Signatory",
    "signatory_desig": "Designation", "authority_confirmed": "Signing authority confirmed",
    "notice_date": "Date of notice", "extra_notes": "Anything else",
    "incoming": "Incoming notice", "advocate_name": "Advocate's name",
    "advocate_address": "Advocate's address", "reply_date": "Date of this reply",
    "client_name": "Client's name", "client_relation": "Client described as",
    "client_address": "Client's address", "product": "Product purchased",
    "dealer": "Dealer / OEM", "dealer_authorised": "Bought from an authorised CEAT dealer?",
    "claim_date": "Warranty claim received",
    "inspection": "Inspection finding", "rejection": "Disposition communicated",
    "paras": "Para-by-para responses", "demands": "Demands raised",
    "blk_a": "Block A — principal to principal", "blk_b": "Block B — warranty procedure",
    "blk_c": "Block C — no privity",
    "agreement_name": "Agreement title", "agreement_date": "Agreement date",
    "clause_no": "Clause", "obligation_clause": "Clause containing the obligation",
    "attn_name": "Kind attention", "attn_desig": "Designation (kind attention)",
    "email": "Email address", "notice_ref": "Their notice reference",
    "dealer_code": "Dealer / account code", "warranty_note": "Warranty scope note",
    "noticee_cin": "CIN / LLPIN", "demand_days": "Days to pay",
    "goodwill": "Without-prejudice offer",
    "deposit_held": "Security deposit held", "effect_on_receipt": "Takes effect on receipt",
    "fm_continue": "If the event continues", "obligation": "The obligation", "breach_facts": "Particulars of the breach",
    "cure_period": "Cure period", "consequences": "Consequences if not cured",
    "subject_of": "What the agreement governs", "ground": "Ground",
    "facts": "Facts", "cure_given_date": "Cure period given on",
    "cure_lapsed_date": "Cure period lapsed on", "notice_period": "Notice period",
    "effective_date": "Effective date", "price_change_pct": "Overall % change", "dues": "Outstanding dues",
    "wind_down": "Wind-down obligations", "expiry_date": "Expiry date",
    "intent": "Intent", "renewal_term": "Renewal term", "revised_terms": "Revised terms",
    "confirm_by": "Confirm acceptance by", "direction": "Direction",
    "fm_event": "The event", "fm_date": "Event began on", "affected": "Affected obligations",
    "impact": "Expected impact / duration", "mitigation": "Mitigation steps",
    "relief": "Relief sought", "reason": "Reason for the revision",
    "prices": "Revised prices", "quantities": "Affected quantities",
    "schedule": "Schedule of particulars", "pre_orders": "Orders placed before the effective date",
    "discount_pct": "Early payment discount (%)", "discount_amt": "Early payment discount (INR)",
    "discount_by": "Discount valid until",
    "cnd_right": "The right being asserted", "cnd_acts": "The offending acts",
    "cnd_stop": "What must stop", "cnd_undertaking": "Undertaking period",
    "cnd_first_noticed": "First noticed on", "cnd_cease_by": "Stop within",
    "gen_subject": "Subject line", "gen_facts": "The facts", "gen_demand": "What the Company requires",
    "gen_deadline": "Deadline", "gen_consequences": "Consequences", "gen_title": "Notice title",
    "price_working": "Working of the revision", "our_ref": "Our reference no.",
    "enclosures": "Enclosures",
    "dishonest_facts": "Facts showing a dishonest intention from the start",
    "cure_steps": "What must be done to cure it",
    "fm_notice_clause": "Sub-clause requiring the notice", "fm_notice_days": "Days allowed for the notice",
    "fm_def_clause": "Sub-clause defining force majeure", "fm_relief_clause": "Sub-clause suspending performance",
    "fm_mitigate_clause": "Sub-clause on mitigation", "fm_continue_clause": "Sub-clause on termination",
    "fm_schedule": "Delivery schedule number",
    "fm_payment_clause": "Sub-clause: force majeure does not excuse money already due",
    "fm_end_clause": "Sub-clause requiring notice when the event ends",
    "fm_end_days": "Days allowed for the notice that the event has ended",
    "cap_clause": "Provision limiting the claim", "cap_answer": "Why it does not limit this claim",
    "stock_held": "Company's goods held by them (quantity and value)",
    "stock_clause": "Clause keeping the goods the Company's",
    "dispute_clause": "Arbitration clause in the agreement", "arbitration_seat": "Seat of arbitration",
    "jurisdiction_clause": "Agreement clause on jurisdiction",
    "open_orders": "Open orders not yet delivered (quantity)",
}

# What each field MEANS. The model used to receive bare keys such as
# "client_name" and had to guess — it once put CEAT itself into the consumer's
# slot. These definitions go into the analysis prompt verbatim.
FIELD_HELP = {
    "jurisdiction": "the bare place whose courts have jurisdiction, e.g. 'Mumbai' — never the clause's sentence",
    "jurisdiction_clause": "the number of the agreement's clause naming the courts with jurisdiction, e.g. "
                           "'21.1' — only when the agreement has one",
    "open_orders": "price: the quantity on orders accepted and not yet delivered, with unit and date, e.g. "
                   "'3,180 tyres as on 15.12.2026'",
    "noticee_name": "the party the notice is addressed to (never CEAT). For a sole proprietorship, "
                    "the proprietor's own name — the individual, not only the firm name",
    "firm_name": "the proprietorship firm's trading name, e.g. 'M/s Sharma Tyres'",
    "noticee_address": "the noticee's postal address",
    "business": "the noticee's line of business as a phrase, e.g. 'the business of purchase and sale "
                "of tyres' — not the relationship history",
    "background": "how the dealing between CEAT and the noticee arose (dealership, since when, terms). "
                  "Not the invoice or cheque particulars",
    "relationship": "how the dealing between CEAT and the noticee arose",
    "amount": "Section 138: the amount demanded = total of the dishonoured cheque(s) minus any "
              "part-payment received AFTER dishonour; never the invoice total. Recovery: the total "
              "outstanding. Digits only",
    "part_payment": "a description of payments received after the cheque bounced. Leave empty if "
                    "none were received",
    "part_paid": "the total amount received after the cheque bounced, digits only; 0 if none",
    "part_paid_date": "date of that part-payment",
    "as_on_date": "the date the outstanding balance is stated as on",
    "interest_from": "when interest starts, e.g. 'from the due date of each invoice'",
    "stock_held": "goods that remain CEAT's property but are in the noticee's hands — consignment stock, "
                  "equipment on loan, display material — with the quantity and the value, e.g. '86 tyres of "
                  "consignment stock valued at INR 4,12,000 and 2 tyre changers valued at INR 1,10,000'",
    "dishonest_facts": "ONLY concrete facts showing the noticee meant not to pay when the goods were "
                       "obtained or the cheque was given (a cheque drawn on an account already closed, "
                       "orders placed while the business was being shut). Never mere non-payment or a "
                       "bounced cheque. Leave empty in the ordinary case",
    "client_name": "consumer reply: the CONSUMER on whose behalf the incoming notice was sent — the "
                   "advocate's client. NEVER CEAT Limited, which is the recipient of that notice",
    "client_relation": "consumer reply: how the consumer describes himself/herself, e.g. 'owner of "
                       "vehicle GJ-01-RK-4567'",
    "client_address": "consumer reply: the CONSUMER's address as given in the incoming notice — never "
                      "CEAT's address",
    "advocate_name": "consumer reply: the advocate who signed the incoming notice",
    "advocate_address": "consumer reply: that advocate's office address",
    "notice_date": "consumer reply: the date printed on the INCOMING notice. Every other type: the "
                   "date this notice will carry",
    "reply_date": "consumer reply: the date CEAT's reply will carry",
    "dealer": "consumer reply: the dealer/OEM the consumer bought from",
    "dealer_authorised": "consumer reply: 'Yes' if that dealer is an authorised CEAT dealer, 'No' if "
                         "not, 'Not sure' otherwise",
    "claim_date": "consumer reply: the date CEAT received the warranty claim, only if CEAT's own "
                  "records show one",
    "inspection": "consumer reply: CEAT's inspection finding, only if an inspection happened",
    "price_change_pct": "price notice: the overall percentage revision, when no SKU-wise table is given",
    "quantities": "force majeure: the affected deliveries — one row per month/period with scheduled, "
                  "delivered, pending and the due date",
    "email": "the recipient's email address, if the notice is also being sent by email",
    "dealer_code": "the dealer or account code identifying this dealership, e.g. CEAT/S/HYD/0342",
    "demand_days": "recovery notice: the number of days the agreement allows the dealer to pay after a "
                   "demand, as a bare number (e.g. 15) — only if the agreement or the user gives one",
    "noticee_cin": "the noticee's own CIN (a company) or LLPIN (an LLP), exactly as in the agreement or "
                   "approval — never CEAT's own CIN L25100MH1958PLC011041",
    "warranty_note": "consumer reply: what the warranty does and does not cover, if legal wants it "
                     "spelt out beyond the standard block",
    "goodwill": "consumer reply: an offer made without admission of liability, e.g. to inspect the "
                "tyres within 15 days",
    "notice_ref": "consumer reply: the reference number printed on the incoming notice",
    "deposit_held": "termination: the security deposit the Company holds, digits only",
    "schedule": "the item-by-item particulars behind the breach — one row per claim, invoice or "
                "transaction, with its reference, date, amount and what was found",
    "effect_on_receipt": "termination: 'Yes' if termination takes effect on receipt of the notice "
                         "rather than on a fixed date",
    "fm_continue": "force majeure: what happens if the event continues beyond a stated period",
    "obligation_clause": "termination: the clause that imposed the obligation breached — usually NOT "
                         "the termination clause, which is clause_no",
    "attn_name": "a contact person the notice is marked for the attention of. NOT a noticee: use this "
                 "for a manager or director named only as a contact, e.g. in a force majeure, renewal "
                 "or price notice",
    "attn_desig": "that contact person's designation",
    "obligation": "breach: what the clause required the other party to do",
    "breach_facts": "breach: what actually happened — the particulars of the breach",
    "consequences": "breach: what CEAT will do if the breach is not cured",
    "discount_pct": "an early payment discount offered as a percentage of the amount demanded, "
                    "digits only. Only if the documents actually say one was offered",
    "discount_amt": "an early payment discount offered as a flat sum in INR, digits only. Only if "
                    "the documents actually say one was offered",
    "discount_by": "the date by which payment must reach the Company for the early payment discount "
                   "to apply",
    "cnd_right": "cease and desist: the right CEAT is asserting — the trademark, trade name, "
                 "copyright, confidential information or contractual right, and how CEAT holds it",
    "cnd_acts": "cease and desist: what the other side is actually doing that infringes that right",
    "cnd_stop": "cease and desist: each act that must stop",
    "cnd_first_noticed": "cease and desist: the date CEAT first became aware of the infringement",
    "cnd_cease_by": "cease and desist: the period within which the acts must stop, if shorter than the "
                    "undertaking period, e.g. '48 (FORTY-EIGHT) hours'",
    "gen_subject": "generic notice: the subject line of the notice",
    "gen_facts": "generic notice: the facts the notice is based on",
    "gen_demand": "generic notice: what the Company requires the other side to do",
    "gen_deadline": "generic notice: the period or date by which it must be done",
    "gen_consequences": "generic notice: what the Company will do if it is not done",
    "gen_title": "generic notice: what this kind of notice is called, e.g. 'Notice of Set-off'",
    "price_working": "price notice: how the revision was worked out, one step per line — the index "
                     "or cost driver, its base and current values with their source, the variation, "
                     "any weightage or threshold the clause applies, and the resulting percentage. "
                     "Copy the figures exactly; never compute a figure the documents do not give",
    "our_ref": "CEAT's own reference number for this notice, e.g. CEAT/LEGAL/BP/2026/044 — only if "
               "the user or a document gives one",
    "enclosures": "what is enclosed with the notice, e.g. 'Schedule of claims' or 'Copy of the test "
                  "purchase invoice' — only if the user says something is enclosed",
    "clause_no": "the clause number only, without the word 'Clause', e.g. '12.1(a)'",
    "agreement_name": "the agreement's title in title case without a leading 'the', e.g. "
                      "'Dealership Agreement'",
    "effective_date": "a calendar date only (YYYY-MM-DD). If termination takes effect on receipt of "
                      "the notice, leave this out and set effect_on_receipt to 'Yes'",
    "facts": "termination: what the other party did or failed to do, with the particulars — the "
             "report or audit relied on (its number and date), the period covered, how many items were "
             "checked and found wrong, the amount involved, and each category of finding",
}

TABLE_COLS = {
    "invoices": [("no", "Invoice no."), ("date", "Date"), ("amt", "Amount (INR)")],
    "cheques":  [("no", "Cheque no."), ("date", "Cheque date"), ("amt", "Amount (INR)"),
                 ("bank", "Drawn on (bank & branch)"), ("pres", "Presented on"),
                 ("dis", "Returned unpaid on"), ("reason", "Return reason"),
                 ("memo", "Bank memo dated"), ("memo_recd", "Memo received on")],
    "soa":      [("ref", "Invoice / reference"), ("date", "Document date"), ("amt", "Outstanding (INR)")],
    "prices":   [("sku", "Product / SKU"), ("old", "Existing price"), ("nw", "Revised price"),
                 ("pct", "% change")],
    "quantities": [("period", "Month / period"), ("sched", "Scheduled"), ("done", "Delivered"),
                   ("pend", "Pending"), ("due", "Due date")],
    "schedule": [("ref", "Reference"), ("date", "Date"), ("amt", "Amount (INR)"),
                 ("finding", "Finding / remark")],
    "directors":[("name", "Director / partner name"), ("address", "Address")],
    "paras":    [("n", "Para"), ("stance", "Stance"), ("text", "Response")],
    "demands":  [("d", "Demand"), ("resp", "Response"), ("note", "Note")],
}
DATE_COLS = {"date", "pres", "dis", "memo", "memo_recd"}
NUM_COLS = {"amt", "old", "nw"}

# Facts that may be carried per cheque instead of once for the whole notice.
# Several cheques from one drawer rarely bounce on the same day.
CHQ_ROLLUP = {"dis": "dishonour_date", "reason": "dishonour_reason", "memo": "memo_date"}

TYPES = {
    "s138":        dict(name="Section 138 demand notice", blurb="Cheque dishonour", tier="approved"),
    "recovery":    dict(name="Recovery notice", blurb="Outstanding dues, no cheque", tier="approved"),
    "consumer":    dict(name="Reply to a consumer notice", blurb="Inbound consumer notice", tier="approved"),
    "breach":      dict(name="Breach / default notice", blurb="Call to cure", tier="ns"),
    "termination": dict(name="Termination notice", blurb="End an agreement", tier="ns"),
    "renewal":     dict(name="Renewal / non-renewal notice", blurb="Nearing expiry", tier="ns"),
    "fm":          dict(name="Force majeure notice", blurb="Invoke or respond", tier="ns"),
    "price":       dict(name="Price adjustment notice", blurb="Price revision", tier="ns"),
    "cnd":         dict(name="Cease and desist notice", blurb="Stop an infringing act", tier="ns"),
    # Deliberately last, and deliberately loose: a notice that fits none of the
    # others still belongs on CEAT's letterhead in CEAT's house style rather
    # than being written from nothing in Word. It carries no type-specific
    # checklist, so its banner says full legal review and cannot be removed.
    "generic":     dict(name="Generic draft", blurb="Anything not listed above", tier="free"),
}

# the only fields that stop a notice being drafted
CRITICAL = {
    # The bank memo date is NOT here on purpose: without it the notice simply
    # reads "[● bank memo date]" and the validator computes the statutory window
    # from the return date instead, flagging that it did so. Blocking on it
    # stopped otherwise-complete matters dead. A judgment call — if CEAT's
    # lawyers want it to be a hard stop, add "memo_date" back to this list.
    "s138":        ["noticee_name", "noticee_address", "cheques", "dishonour_date",
                    "dishonour_reason", "amount"],
    "recovery":    ["noticee_name", "noticee_address", "amount", "as_on_date"],
    "consumer":    ["incoming", "advocate_name", "client_name", "notice_date"],
    "breach":      ["noticee_name", "noticee_address", "agreement_name", "clause_no", "breach_facts"],
    "termination": ["noticee_name", "noticee_address", "agreement_name", "clause_no",
                    "ground", "effective_date"],
    "renewal":     ["noticee_name", "noticee_address", "agreement_name", "expiry_date", "intent"],
    "fm":          ["noticee_name", "noticee_address", "agreement_name", "clause_no",
                    "fm_event", "fm_date"],
    # "prices" is not listed here: a price notice may state a SKU-wise table OR
    # an overall percentage. validate.py requires one of the two.
    "price":       ["noticee_name", "noticee_address", "effective_date"],
    "cnd":         ["noticee_name", "noticee_address", "cnd_right", "cnd_acts", "cnd_stop"],
    # The generic type blocks on nothing but the two things no notice can be
    # addressed without. Everything else it leaves as a visible blank, because
    # the point of the tab is that the drafter decides what the notice contains.
    "generic":     ["noticee_name", "noticee_address"],
}

_PARTY = [
    Q("party", "Who is the noticee?", ["noticee_type"], kind="choice",
      options=[("Individual / sole proprietor", "Individual / proprietor", "Single addressee block"),
               ("Company + directors", "Company + directors", "Joint & several liability"),
               ("Partnership + partners", "Partnership firm + partners", "Joint & several liability")]),
    Q("addr", "Who is it addressed to — full name(s) and address?",
      ["noticee_name", "noticee_address", "attn_name", "attn_desig", "email", "dealer_code",
       "noticee_cin"],
      attach=True,
      hint="For a sole proprietorship, give the proprietor's own name as well as the firm — a "
           "proprietorship is not a separate legal person.",
      ph="e.g. M/s Sharma Tyres, Prop. Mr. Rakesh Sharma, Shop 14, MG Road, Jaipur – 302001. "
         "For a company, add the company name and each director's name."),
]
_SEND = [
    Q("mode", "How is it going out?", ["mode"], kind="chips",
      options=[(m, m.title().replace("Whatsapp", "WhatsApp").replace("A.D.", "A.D."))
               for m in MODES]),
    Q("sig", "Who signs it, and are they currently authorised to sign this type?",
      ["signatory_name", "signatory_desig", "authority_confirmed"],
      ph="e.g. Meena Marar, General Manager – Legal — authority confirmed"),
    Q("ndate", "What date should the notice carry?", ["notice_date"], kind="date"),
    Q("extra", "Anything else I should factor in?", ["extra_notes"],
      ph="e.g. prior reminders sent on specific dates, part payments received, "
         "dealership agreement clause numbers, a shorter demand period"),
    Q("refencl", "Does the notice carry a reference number, or anything enclosed?",
      ["our_ref", "enclosures"],
      hint="Optional. The reference prints above the date; enclosures print as “Encl.:” below "
           "the signature.",
      ph="e.g. Ref. CEAT/LEGAL/BP/2026/044; Encl.: Schedule of claims"),
]
def _yes(key: str):
    return lambda case: str(case.get(key) or "").strip().lower().startswith("y")


_PRIOR = Q("prior", "Has a notice already gone to this party on this matter?", ["prior"],
           kind="chips", options=[("No", "No"), ("Yes", "Yes"), ("Don't know", "Don't know")])
_PRIOR_DET = Q("prior_det", "The earlier notice — its date, what it covered, and what this one covers",
               ["prior_date", "prior_ref", "current_instrument"], when=_yes("prior"),
               ph="e.g. notice dated 02.05.2026 covering cheque 004401 — this one covers only cheque 004512.")
_JUR = Q("jur", "Where would CEAT file if this isn't resolved?", ["jurisdiction"], kind="text",
         hint="Left blank, the jurisdiction paragraph is left out entirely — never invented.",
         ph="e.g. Mumbai")
# The recovery reference file defaults the place to CEAT's registered office,
# so a blank does not drop the paragraph there (draft.py fills it in).
_JUR_RECOVERY = Q("jur", "Where would CEAT file if this isn't resolved?", ["jurisdiction"], kind="text",
                  hint="Left blank, the notice names the courts at Mumbai (CEAT's registered office), "
                       "as the recovery template directs.",
                  ph="e.g. Mumbai")

# Standard on every notice that demands money. The offer is a settlement made
# without prejudice, not a reduction of the debt — the wording in the reference
# files says so, and validate.py refuses a discount that would expire after the
# demand period or that exceeds the sum demanded.
_DISCOUNT = Q("discount", "Is an early payment discount being offered, and for how long?",
              ["discount_pct", "discount_amt", "discount_by"],
              hint="Leave blank for none. Give either a percentage or a flat sum, and how long the offer "
                   "is open. The notice states it as a number of days from receipt of the notice (a date "
                   "is counted from the notice date). The discounted figure is calculated, not typed, so "
                   "it cannot disagree with the principal.",
              ph="e.g. 5% if paid within 7 days. Or: INR 25,000 off if paid within 10 days.")

QUESTIONS: dict[str, list[Q]] = {
    "s138": _PARTY + [
        Q("dealing", "What is the dealing — how did the relationship arise?", ["background"],
          ph="e.g. Appointed as an authorised dealer in 2022 for supply of tyres in the Jaipur territory."),
        Q("chq", "What are the cheque particulars? Number, date, amount, the bank it was drawn on, and — "
                 "where several cheques bounced on different days — the return date, reason and memo date "
                 "for each. For every cheque, give the date CEAT received the bank's return memo "
                 "(“Memo received on”): the notice is held until it is given.",
          ["cheques"], kind="table", table="cheques", attach=True,
          ph="e.g. Cheque 004512 dated 12.06.2026 for INR 7,50,400 drawn on HDFC Bank Ltd., Sector 14, Gurugram"),
        Q("bounce", "If every cheque bounced the same way, say it once here instead: date presented, "
                    "dishonour date, the exact reason on the memo, and the bank memo date.",
          ["presented_date", "dishonour_date", "dishonour_reason", "memo_date"], attach=True,
          hint="Anything left blank here is taken from the cheque table above, row by row.",
          ph="e.g. Presented 18.06.2026; returned unpaid 20.06.2026 for “Funds Insufficient”; memo dated 20.06.2026"),
        Q("inv", "Which invoices does the cheque cover? Invoice numbers, dates and amounts.",
          ["invoices"], attach=True, ph="Invoice no. | date | amount (INR) — one per line"),
        Q("amt", "Have any part-payments been made since it bounced, and what is the balance now demanded?",
          ["amount", "part_payment", "part_paid", "part_paid_date"],
          hint="The demand in a cheque notice is the cheque amount less any payment received after "
               "it bounced — never the invoice total. State any payment as an amount and a date.",
          ph="e.g. no part-payments; INR 7,50,400 demanded in full. "
             "Or: INR 50,000 received on 25.06.2026; balance INR 7,00,400 demanded."),
        Q("crime", "Do the facts show they never meant to pay? Only if so — what are those facts?",
          ["dishonest_facts"],
          hint="Leave blank in the ordinary case. Goods sold on credit are not held in trust, and "
               "non-payment alone does not show a dishonest plan at the start, so the notice cites no "
               "criminal section (BNS 316(2)/318(4)) unless the facts written here support it.",
          ph="e.g. the cheque was drawn on an account closed on 02.04.2026, two months before it was "
             "issued; orders worth INR 9 lakh were placed in the week the shop was shut"),
        _PRIOR, _PRIOR_DET] + _SEND,

    "recovery": _PARTY + [
        Q("dealing", "What is the dealing — how did the relationship arise?", ["relationship"],
          ph="e.g. Appointed as an authorised dealer in 2022 for supply of tyres in the Jaipur territory."),
        Q("soa", "Upload the statement of account or invoice list, or paste the invoice details.",
          ["soa"], attach=True,
          ph="invoice/reference no. | document date | outstanding amount — one per line"),
        Q("total", "What is the total outstanding, and as on what date?", ["amount", "as_on_date"],
          ph="e.g. INR 8,42,150.00 as on 31.08.2026"),
        Q("int", "What interest rate should the notice demand?", ["interest"], kind="chips",
          options=[("8", "8% p.a. (standard)"), ("12", "12% p.a."), ("18", "18% p.a.")]),
        Q("days", "How many days should they get to pay?", ["demand_days"], kind="chips",
          options=[("10", "10 days (template)"), ("15", "15 days"), ("30", "30 days")],
          hint="Use the agreement's period if it sets one — suing before it runs out breaks CEAT's own "
               "contract. Left blank, the template's 10 days is used."),
        Q("int_from", "From when does interest run?", ["interest_from"], kind="chips",
          options=[("from the due date of each invoice", "Due date of each invoice"),
                   ("from the date of this notice", "Date of this notice"),
                   ("from the as-on date stated above", "The as-on date")],
          hint="Without a start date the interest demand cannot be worked out."),
        Q("tax", "Is the outstanding tax-inclusive? If so, the principal and the GST split.",
          ["principal", "tax"],
          ph="e.g. principal INR 7,13,686.44 and GST INR 1,28,463.56 — leave blank to omit the paragraph"),
        Q("crime", "Do the facts show they never meant to pay? Only if so — what are those facts?",
          ["dishonest_facts"],
          hint="Leave blank in the ordinary case. Goods sold on credit are not held in trust, and "
               "non-payment alone does not show a dishonest plan at the start, so the notice cites no "
               "criminal section (BNS 316(2)/318(4)) unless the facts written here support it.",
          ph="e.g. the cheque was drawn on an account closed on 02.04.2026, two months before it was "
             "issued; orders worth INR 9 lakh were placed in the week the shop was shut"),
        Q("stock", "Is any of CEAT's stock or equipment with them that remains CEAT's property? Quantity and value.",
          ["stock_held"],
          hint="Consignment stock, equipment on loan, display units. The notice says they are the Company's "
               "property, gives the quantity and value, and records that the holder has no lien over them.",
          ph="e.g. 86 tyres of consignment stock valued at INR 4,12,000; 2 tyre changers valued at INR 1,10,000"),
        Q("cap", "The papers limit, cap, exclude or time-bar the claim — why does that not limit this "
          "demand?", ["cap_answer"], when=lambda c: bool(str(c.get("cap_clause") or "").strip()),
          hint="A money demand that ignores a cap in the agreement hands the other side its defence. "
               "The provision found is shown below; the notice states it and says why it does not apply. "
               "If it does apply, reduce the demand to the cap and say so here.",
          ph="e.g. Clause 16.2 caps damages for delay; this is a demand for the price of goods "
             "delivered, which the clause does not reach"),
        _DISCOUNT, _JUR_RECOVERY, _PRIOR, _PRIOR_DET] + _SEND,

    "consumer": [
        Q("incoming", "Paste the incoming consumer notice, or attach it.", ["incoming"],
          attach=True, rows=8,
          hint="The reply is built against this text paragraph by paragraph.",
          ph="Paste the complete notice — every numbered paragraph"),
        Q("who", "Who sent it, and when? Advocate's name, address, the date and any reference number.",
          ["advocate_name", "advocate_address", "notice_date", "notice_ref", "email"], attach=True,
          ph="e.g. Adv. S. Krishnan, 22 Law Chambers, Chennai – 600104. Notice dated 04.08.2026."),
        Q("client", "Who is their client, and what did they buy — from whom?",
          ["client_name", "client_relation", "client_address", "product", "dealer"],
          ph="e.g. Mr. A. Kumar, owner of vehicle TN-09-AB-1234, Chennai. Bought from Gill Tyre House, not CEAT."),
        Q("dealer_auth", "Is that dealer an authorised CEAT dealer?", ["dealer_authorised"], kind="chips",
          options=[("Yes", "Yes — authorised CEAT dealer"), ("No", "No — not our dealer / an OEM"),
                   ("Not sure", "Not sure")],
          hint="This decides the no-privity paragraph. Saying the purchase was not from an authorised "
               "dealer when it was would be a false statement in a signed reply."),
        Q("facts", "What are CEAT's own facts? Claim date, inspection finding, what was communicated back.",
          ["claim_date", "inspection", "rejection"], attach=True,
          hint="Leave the finding blank rather than assume one — a blank becomes a VERIFY flag.",
          ph="e.g. claim received 12.05.2026; impact damage, not a manufacturing defect; communicated 20.05.2026"),
        Q("reply", "How should each paragraph be answered?", ["paras"], kind="table", table="paras"),
        Q("demands", "What did they demand, and is any of it conceded?", ["demands"],
          kind="table", table="demands",
          hint="Put the reason for rejecting each demand in the Note column — it is printed against "
               "that demand in the reply."),
        Q("offer", "Any offer to make, without admitting liability?", ["goodwill"],
          hint="An offer to inspect usually settles these before a complaint is filed. It prints as "
               "made without prejudice and without admission.",
          ph="e.g. willing to inspect the tyres within 15 days of receipt, against a claim receipt"),
        Q("wscope", "Anything to add about what the warranty does and does not cover?",
          ["warranty_note"],
          hint="Optional, added to the standard warranty paragraph. Legal should approve the wording.",
          ph="e.g. the warranty covers manufacturing defects only; it guarantees no tread life or "
             "mileage and excludes under-inflation, wrong alignment, overloading and impact damage"),
        Q("rdate", "What date should the reply carry?", ["reply_date"], kind="date"),
        # Not _SEND[1:]: that includes "What date should the notice carry?", which
        # for a reply wrote TODAY into notice_date — the field the "Re: Your Notice
        # dated …" line reads — so replies cited the incoming notice as dated today.
    ] + [_SEND[1], _SEND[3], _SEND[4]],

    "breach": _PARTY + [
        Q("agr", "Which agreement, and which clause has been breached?",
          ["agreement_name", "agreement_date", "clause_no"], attach=True,
          hint="Attach the agreement rather than citing a clause number from memory.",
          ph="e.g. Dealership Agreement dated 04.03.2025; Clause 7.2 (minimum offtake and payment terms)"),
        Q("oblig", "What did that clause require them to do?", ["obligation"],
          ph="e.g. lift a minimum of 400 tyres per quarter and settle invoices within 30 days"),
        Q("facts", "What actually happened — the factual particulars of the breach?",
          ["breach_facts"], attach=True,
          ph="e.g. no orders since 14.02.2026 and January invoices unpaid despite reminders"),
        Q("cure_how", "What must they do to cure it?", ["cure_steps"],
          hint="What undoes the breach — not money, unless the breach is non-payment. Money owed is "
               "claimed separately and labelled as such. Left blank, the cure is worked out from the "
               "obligation (e.g. take out the policy and produce it; stop the sub-contracting).",
          ph="e.g. take out the transit insurance policy and produce a copy; terminate the "
             "sub-contract with Ganesh Logistics and confirm it in writing"),
        Q("cure", "How long should they get to cure it?", ["cure_period"], kind="chips",
          options=[("7 (SEVEN) days", "7 days"), ("15 (FIFTEEN) days", "15 days"),
                   ("30 (THIRTY) days", "30 days")]),
        Q("conseq", "What happens if they don't?", ["consequences"],
          ph="e.g. terminate the Agreement and initiate proceedings for recovery of dues and losses"),
        Q("stock", "Is any of CEAT's stock or equipment with them that remains CEAT's property? Quantity and value.",
          ["stock_held"],
          hint="Consignment stock, equipment on loan, display units. The notice says they are the Company's "
               "property, gives the quantity and value, and records that the holder has no lien over them.",
          ph="e.g. 86 tyres of consignment stock valued at INR 4,12,000; 2 tyre changers valued at INR 1,10,000"),
        Q("cap", "The papers limit, cap, exclude or time-bar the claim — why does that not limit this "
          "demand?", ["cap_answer"], when=lambda c: bool(str(c.get("cap_clause") or "").strip()),
          hint="A money demand that ignores a cap in the agreement hands the other side its defence. "
               "The provision found is shown below; the notice states it and says why it does not apply. "
               "If it does apply, reduce the demand to the cap and say so here.",
          ph="e.g. Clause 16.2 caps damages for delay; this is a demand for the price of goods "
             "delivered, which the clause does not reach"),
        _DISCOUNT, _PRIOR, _PRIOR_DET] + _SEND,

    "termination": _PARTY + [
        Q("agr", "Which agreement is being terminated, what does it govern, and under which clause?",
          ["agreement_name", "agreement_date", "subject_of", "clause_no"], attach=True,
          ph="e.g. Dealership Agreement dated 04.03.2025 governing supply in Jaipur; terminable under Clause 12.1"),
        Q("ground", "On what ground?", ["ground"], kind="chips",
          options=[("Breach", "Breach"), ("Convenience", "Convenience"), ("Expiry", "Expiry of term")]),
        Q("detail", "The detail: for a breach, what was required and what happened, with the cure dates. "
                    "Otherwise the notice period.",
          ["obligation", "obligation_clause", "facts", "cure_given_date", "cure_lapsed_date",
           "notice_period"],
          hint="Name the clause that imposed the obligation — it is usually NOT the termination clause "
               "given above. Writing 'under Clause 7.2' here keeps the two apart in the notice.",
          ph="e.g. under Clause 7.2, required to clear dues within 30 days; cure notice 02.06.2026, "
             "lapsed 17.06.2026, still unpaid"),
        Q("receipt", "Does termination take effect when this notice is received?",
          ["effect_on_receipt"], kind="chips",
          options=[("Yes", "Yes — on receipt"), ("No", "No — from a date the notice states")],
          hint="Most agreements make termination effective when the notice is received, not on a "
               "date you choose."),
        Q("eff", "Effective from what date?", ["effective_date"], kind="date",
          when=lambda c: not _yes("effect_on_receipt")(c)),
        Q("sched", "The particulars, item by item, if you have them", ["schedule"], attach=True,
          hint="One line per claim or invoice: reference | date | amount | what was found. These "
               "are the evidence for the notice and are annexed as a Schedule.",
          ph="CLM/2026/0412 | 14.02.2026 | 12,300 | serial number buffed and re-embossed"),
        Q("deposit", "Do you hold a security deposit, and how much?", ["deposit_held"],
          ph="e.g. security deposit of INR 1,00,000 held"),
        Q("wind", "What must they do on the way out — dues, stock, signage?", ["wind_down", "dues"],
          ph="e.g. clear dues of INR 3,20,000, return Company property and stock, cease use of CEAT marks"),
        Q("stock", "Is any of CEAT's stock or equipment with them that remains CEAT's property? Quantity and value.",
          ["stock_held"],
          hint="Consignment stock, equipment on loan, display units. The notice says they are the Company's "
               "property, gives the quantity and value, and records that the holder has no lien over them.",
          ph="e.g. 86 tyres of consignment stock valued at INR 4,12,000; 2 tyre changers valued at INR 1,10,000"),
        Q("cap", "The papers limit, cap, exclude or time-bar the claim — why does that not limit this "
          "demand?", ["cap_answer"], when=lambda c: bool(str(c.get("cap_clause") or "").strip()),
          hint="A money demand that ignores a cap in the agreement hands the other side its defence. "
               "The provision found is shown below; the notice states it and says why it does not apply. "
               "If it does apply, reduce the demand to the cap and say so here.",
          ph="e.g. Clause 16.2 caps damages for delay; this is a demand for the price of goods "
             "delivered, which the clause does not reach"),
        _DISCOUNT, _PRIOR, _PRIOR_DET] + _SEND,

    "renewal": _PARTY + [
        Q("agr", "Which agreement, when does it expire, and which clause governs renewal?",
          ["agreement_name", "agreement_date", "expiry_date", "clause_no"], attach=True,
          ph="e.g. Dealership Agreement dated 04.03.2023, expiring 03.03.2027; Clause 3.2, 60 days' notice"),
        Q("intent", "Renewing, or not?", ["intent"], kind="chips",
          options=[("Renew", "Renew"), ("Do not renew", "Do not renew")]),
        Q("terms", "On what terms, and by when should they confirm? If not renewing, what must they wind down?",
          ["renewal_term", "revised_terms", "confirm_by", "wind_down", "notice_period"],
          ph="e.g. a further term of 2 years on existing terms; confirm by 01.02.2027"),
        Q("stock", "Is any of CEAT's stock or equipment with them that remains CEAT's property? Quantity and value.",
          ["stock_held"],
          hint="Consignment stock, equipment on loan, display units. The notice says they are the Company's "
               "property, gives the quantity and value, and records that the holder has no lien over them.",
          ph="e.g. 86 tyres of consignment stock valued at INR 4,12,000; 2 tyre changers valued at INR 1,10,000",
          when=lambda c: str(c.get("intent") or "").startswith("Do not")),
    ] + _SEND,

    "fm": _PARTY + [
        Q("dir", "Is CEAT invoking force majeure, or replying to the other side's notice?",
          ["direction"], kind="chips",
          options=[("Invoking", "CEAT is invoking it"),
                   ("Responding", "The other side invoked it — CEAT is replying")],
          hint="This notice type drafts CEAT's own force majeure notice. A reply to the other "
               "side's notice is a different letter, drafted under Generic."),
        Q("agr", "Which agreement, and which force majeure clause?",
          ["agreement_name", "agreement_date", "clause_no"], attach=True,
          ph="e.g. Supply Agreement dated 11.09.2024; force majeure at Clause 14"),
        Q("event", "What happened, and when did it start?", ["fm_event", "fm_date"], attach=True,
          ph="e.g. flooding at the Nashik facility from 10.08.2026 following an evacuation order"),
        Q("fm_notice", "Which sub-clause requires the notice to be given?", ["fm_notice_clause"],
          kind="text", hint="Read from the agreement when it is attached. The notice cites it, says "
                            "what it allows and concludes whether this notice is in time.",
          ph="e.g. 14.2"),
        Q("fm_ndays", "Within how many days of the event must the notice be given?", ["fm_notice_days"],
          kind="text", ph="e.g. 10"),
        Q("fm_pay", "Which sub-clause says force majeure does not excuse money already due?",
          ["fm_payment_clause"], kind="text",
          hint="Read from the agreement when it is attached. The notice records that the event "
               "does not excuse payment of money already due.",
          ph="e.g. 14.5"),
        Q("fm_end", "Which sub-clause requires notice when the event ends?", ["fm_end_clause"], kind="text",
          hint="Read from the agreement when it is attached. The notice says the Company will "
               "notify them within that period of the event coming to an end.",
          ph="e.g. 14.7"),
        Q("fm_edays", "Within how many days of the event ending must that notice be given?", ["fm_end_days"],
          kind="text", ph="e.g. 3", when=lambda c: bool(str(c.get("fm_end_clause") or "").strip())),
        Q("impact", "What can't be performed, for how long, and what is being done about it?",
          ["affected", "impact", "mitigation"],
          ph="e.g. despatches suspended; 6–8 weeks; production shifting to Halol"),
        Q("qty", "The affected quantities, if they can be listed", ["quantities"], attach=True,
          hint="One line per month or delivery: period | scheduled | delivered | pending | due "
               "date. A table is far harder to dispute later than the same figures in a sentence.",
          ph="September 2026 | 400 | 160 | 240 | 25.09.2026"),
        Q("fm_sched", "What is the number of the delivery schedule or order affected?", ["fm_schedule"], kind="text",
          hint="Read from the papers when they are attached. It identifies the obligations affected, so the notice "
               "prints it with the quantities and where force majeure is invoked.",
          ph="e.g. MCW/DS/2026/12"),
        Q("cont", "What happens if the event continues?", ["fm_continue"],
          hint="Most force majeure clauses let either side terminate or renegotiate if the event "
               "runs beyond a stated period.",
          ph="e.g. if it continues beyond 60 days, either party may terminate on 15 days' notice "
             "under Clause 14.4"),
        Q("relief", "What are you asking them to do?", ["relief"],
          ph="e.g. extend the delivery timelines accordingly"),
    ] + _SEND,

    "price": _PARTY + [
        Q("basis", "Under what arrangement, and why is the price changing?",
          ["agreement_name", "agreement_date", "clause_no", "reason"], attach=True,
          ph="e.g. Dealership Agreement dated 04.03.2025, Clause 9.3; movement in raw-material costs"),
        Q("prices", "What are the revised prices? Upload the price list, or list them.",
          ["prices", "price_change_pct"], attach=True,
          hint="One line per product: SKU | existing price | revised price | % change. If only an "
               "overall percentage has been agreed, state that instead.",
          ph="product / SKU | existing price | revised price | % change"),
        Q("working", "How was the revision worked out?", ["price_working"], rows=4,
          hint="Many price-variation clauses make a revision valid only if the notice sets out its "
               "working. One step per line: the index and its source, base and current values, the "
               "variation, any weightage or threshold, and the resulting %.",
          ph="Base price (RSS-4, Kottayam, March 2026): INR 185 per kg\n"
             "Average for July–August 2026: INR 218 per kg\n"
             "Variation: 17.84%, above the 10% threshold in Clause 4.1\n"
             "Revision: 17.84% × 0.35 weightage = 6.2%"),
        Q("eff", "Effective from what date?", ["effective_date"], kind="date"),
        Q("pre", "What happens to orders already placed before that date?", ["pre_orders", "open_orders"],
          ph="e.g. honoured at existing prices provided despatch is taken within 30 days"),
    ] + _SEND,

    "cnd": _PARTY + [
        Q("right", "What right is CEAT asserting, and how does CEAT hold it?", ["cnd_right"],
          attach=True, rows=4,
          hint="Trademark (with the registration number and class if you have them), trade name, "
               "copyright, confidential information, or a surviving post-termination clause of an "
               "agreement. The notice asserts whatever is written here, so be specific.",
          ph="e.g. the registered trade mark CEAT (No. 123456 in Class 12) and the trade name "
             "“CEAT”, of which the Company is the registered proprietor"),
        Q("acts", "What is the other side actually doing, and since when?", ["cnd_acts",
                                                                            "cnd_first_noticed"],
          attach=True, rows=4,
          hint="Particulars, not the abstract complaint. What, where, since when, and how it came "
               "to CEAT's notice — an investigator's report, a test purchase, a listing, a "
               "photograph of the signage.",
          ph="e.g. continuing to display CEAT fascia and signage at Shop 7, MG Road, Nashik after "
             "termination of the dealership on 12.08.2026, and holding out as an authorised CEAT "
             "dealer. Noticed on 02.09.2026 during a field visit."),
        Q("stop", "What exactly must stop?", ["cnd_stop"], rows=4,
          hint="One act per line. Compliance has to be measurable — the other side should be able "
               "to read this and know precisely what to take down.",
          ph="displaying any CEAT fascia, signage or display material\n"
             "using the CEAT trade marks and trade name in any manner\n"
             "holding out as an authorised CEAT dealer"),
        Q("ceaseby", "How quickly must they stop?", ["cnd_cease_by"], kind="chips",
          hint="Counterfeit goods usually call for 48 hours; leave blank for “immediately”.",
          options=[("48 (FORTY-EIGHT) hours", "48 hours"), ("7 (SEVEN) days", "7 days")]),
        Q("undertaking", "By when must they complete the rest (recall, deliver up, account) and "
                         "send a written undertaking?",
          ["cnd_undertaking"], kind="chips",
          options=[("7 (SEVEN) days", "7 days"), ("15 (FIFTEEN) days", "15 days"),
                   ("30 (THIRTY) days", "30 days")]),
        Q("conseq", "What will CEAT do if they don't?", ["consequences"],
          ph="e.g. initiate civil and criminal proceedings including for a permanent injunction, "
             "delivery-up and destruction of infringing material, and damages"),
        _JUR, _PRIOR, _PRIOR_DET] + _SEND,

    "generic": [
        Q("title", "What is this notice called?", ["gen_title"], kind="text",
          hint="Used in the subject line. This tab has no approved wording, so the draft is "
               "always marked for full legal review.",
          ph="e.g. Notice of Set-off / Notice invoking Arbitration / Notice of Appropriation"),
    ] + _PARTY + [
        Q("subject", "What should the subject line say?", ["gen_subject"], kind="text",
          hint="Leave blank and it is built from the title above.",
          ph="e.g. Notice of set-off of INR 4,20,000 against your dues under the Dealership "
             "Agreement dated 04.03.2025"),
        Q("facts", "What are the facts?", ["gen_facts"], attach=True, rows=8,
          hint="Paste as much as you have — correspondence, the clause relied on, the figures. "
               "Long text is laid out as numbered paragraphs, and lines carrying amounts as a "
               "table with a total.",
          ph="Paste or type the facts. One point per line or per paragraph."),
        Q("demand", "What does the Company require them to do?", ["gen_demand"], rows=4,
          hint="One requirement per line.",
          ph="e.g. pay INR 4,20,000\nreturn the Company's display material\nconfirm in writing"),
        Q("deadline", "Within how long of receiving the notice?", ["gen_deadline"], kind="period",
          hint="A number and a unit only. The notice says “within … from the date of receipt of this "
               "notice” itself."),
        Q("conseq", "And if they don't?", ["gen_consequences"], rows=3,
          ph="e.g. initiate appropriate legal proceedings for recovery of the said sum"),
        Q("stock", "Is any of CEAT's stock or equipment with them that remains CEAT's property? Quantity and value.",
          ["stock_held"],
          hint="Consignment stock, equipment on loan, display units. The notice says they are the Company's "
               "property, gives the quantity and value, and records that the holder has no lien over them.",
          ph="e.g. 86 tyres of consignment stock valued at INR 4,12,000; 2 tyre changers valued at INR 1,10,000"),
        Q("cap", "The papers limit, cap, exclude or time-bar the claim — why does that not limit this "
          "demand?", ["cap_answer"], when=lambda c: bool(str(c.get("cap_clause") or "").strip()),
          hint="A money demand that ignores a cap in the agreement hands the other side its defence. "
               "The provision found is shown below; the notice states it and says why it does not apply. "
               "If it does apply, reduce the demand to the cap and say so here.",
          ph="e.g. Clause 16.2 caps damages for delay; this is a demand for the price of goods "
             "delivered, which the clause does not reach"),
        _JUR, _PRIOR, _PRIOR_DET] + _SEND,
}


def label(key: str) -> str:
    return LABELS.get(key, key.replace("_", " ").capitalize())


def questions(kind: str) -> list[Q]:
    return QUESTIONS.get(kind, [])


def critical(kind: str) -> list[str]:
    return CRITICAL.get(kind, [])


def is_filled(case: dict, key: str) -> bool:
    v = case.get(key)
    if isinstance(v, list):
        return len(v) > 0
    return v is not None and str(v).strip() != ""


def rows(case: dict, key: str) -> list[dict]:
    """Table rows for `key`, whatever junk is actually in the slot.

    A table field can briefly hold a raw string (typed into a free-text box
    before analysis turns it into rows), and nothing downstream should crash
    on that — it just means no rows yet.
    """
    v = case.get(key)
    return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []


# "N/A", "TBC", "not known", a dash: an answer that says there is no answer yet.
# "Nil", "None" and "No" can be real answers and are left to the paragraph that
# reads them (draft.answered).
_PLACEHOLDER = re.compile(r"(?i)^\W*(?:n\s*[/.]\s*a\.?|tb[cdan]|not\s+(?:known|available|applicable|provided|given)|unknown|"
                          r"to\s+be\s+(?:confirmed|decided|advised|provided|checked)|x{3,})?\W*$")


def placeholders(case: dict) -> list[str]:
    """The fields answered with a placeholder, or an amount of nought."""
    out = []
    for k, v in (case or {}).items():
        if str(k).startswith("_") or not isinstance(v, str) or not v.strip():
            continue
        if _PLACEHOLDER.match(v):
            out.append(k)
        elif k == "amount" and to_float(v) is not None and to_float(v) <= 0:
            out.append(k)
    return out


def without_placeholders(case: dict) -> dict:
    """The case with those answers blank. Printed as given they read "the
    courts at N/A" and "due to expire on N/A", with nothing to stop the notice,
    and an amount of 0 stopped the draft with an error (edge cases, 24.12.2026)."""
    ph = placeholders(case)
    return dict(case, **{k: "" for k in ph}) if ph else case


def effective(kind: str, case: dict) -> dict:
    """A read-only view of the case in which a dishonour fact recorded against
    every cheque counts as known, even if the single free-text answer is empty.

    Without this, three cheques each carrying their own return date would still
    read as “bank memo date missing” and block the draft.
    """
    case = without_placeholders(case)
    if kind == "termination":
        # For convenience with a notice period, the notice says termination takes
        # effect when that period expires from receipt — no date to invent.
        if (not str(case.get("effective_date") or "").strip()
                and str(case.get("ground") or "").lower().startswith("convenience")
                and str(case.get("notice_period") or "").strip()):
            out = dict(case)
            out["effective_date"] = "on expiry of the notice period"
            return out
        # Termination on receipt needs no separate effective date: the notice
        # itself fixes the moment. Blocking on a date here forced people to
        # invent one, which then contradicted "with immediate effect".
        if (not str(case.get("effective_date") or "").strip()
                and str(case.get("effect_on_receipt") or "").strip().lower().startswith("y")):
            out = dict(case)
            out["effective_date"] = case.get("notice_date") or "on receipt"
            return out
        return case
    if kind != "s138":
        return case
    chq = rows(case, "cheques")
    if not chq:
        return case
    out = dict(case)
    for col, key in CHQ_ROLLUP.items():
        vals = [str(r.get(col, "")).strip() for r in chq]
        if not all(vals):
            continue
        uniq = list(dict.fromkeys(vals))
        out[f"_{key}_perrow"] = True
        out[f"_{key}_uniform"] = len(uniq) == 1
        if not str(out.get(key, "")).strip():
            out[key] = uniq[0] if len(uniq) == 1 else "; ".join(uniq)
    return out


def drop_late_cheques(case: dict) -> tuple[dict, list[str]]:
    """Section 138: a cheque whose bank memo is more than 30 days before the
    notice date can no longer be demanded under proviso (b). When another
    cheque in the same notice is still in time, leave the late one out and
    draft on the rest — holding up good cheques for one dead one helps nobody.
    The date the memo was received is what proviso (b) runs from, so it is
    used where the row gives it; otherwise the memo's own date. A return date
    standing in for either would overstate the gap.

    Returns the case with the late cheques removed (and the demand reduced by
    their amounts) and a line for each cheque left out."""
    from .words import fmt_date, loose_date, parse_date
    chq = rows(case, "cheques")
    nd = parse_date(case.get("notice_date"))
    if len(chq) < 2 or not nd:
        return case, []
    keep, gone = [], []
    for c in chq:
        recd = loose_date(c.get("memo_recd"))[0]
        m = recd or parse_date(str(c.get("memo") or "").strip())
        (gone if m and (nd - m).days > 30 else keep).append((c, m, bool(recd)))
    if not gone or not keep:
        return case, []
    out = dict(case)
    out["cheques"] = [c for c, *_ in keep]
    cut = sum(to_float(c.get("amt")) or 0 for c, *_ in gone)
    amt = to_float(case.get("amount"))
    if amt is not None and amt - cut > 0:
        out["amount"] = f"{amt - cut:.2f}".rstrip("0").rstrip(".")
    elif amt is None or amt - cut <= 0:
        tot = sum(to_float(c.get("amt")) or 0 for c, *_ in keep)
        if tot:
            out["amount"] = f"{tot:.2f}".rstrip("0").rstrip(".")
    out["_late_cheques"] = [str(c.get("no") or "").strip() for c, *_ in gone]
    out["_late_rows"] = [dict(c, _memo=m.isoformat(), _recd=r) for c, m, r in gone]
    lines = [f"cheque {str(c.get('no') or '').strip() or '(no number)'} — bank memo {'received on' if r else 'dated'} "
             f"{fmt_date(m)}, {(nd - m).days} days before the notice date" for c, m, r in gone]
    return out, lines


_NO_PART = re.compile(r"\b(?:no|none|nil|not|without any)\b[^.]{0,30}(?:part[- ]?pay|payment)", re.I)


def discount(case: dict, demanded) -> dict | None:
    """The early payment discount, worked out rather than typed.

    Returns the discount, the figure after it and the date it lapses, or None
    when no discount was offered. The figure is always computed from the sum
    demanded, so the two can never disagree on the page — which is the whole
    reason this is not a free-text answer.
    """
    base = to_float(demanded)
    if base is None or base <= 0:
        return None
    pct = to_float(case.get("discount_pct"))
    amt = to_float(case.get("discount_amt"))
    by = str(case.get("discount_by") or "").strip()
    if pct is None and amt is None:
        return None
    if pct is not None and not (0 < pct < 100):
        pct = None                     # 0% and 120% are not discounts
    if amt is not None and amt <= 0:
        amt = None
    if pct is None and amt is None:
        return None
    off = round(base * pct / 100.0, 2) if pct is not None else amt
    if off is None or off >= base:
        # A discount at or above the sum demanded is an error, not an offer.
        return dict(pct=pct, off=off, net=None, by=by, bad=True)
    return dict(pct=pct, off=round(off, 2), net=round(base - off, 2), by=by, bad=False)


def discount_days(case: dict) -> int | None:
    """The settlement offer's period from receipt: the days between the notice
    date and the date entered for the offer (freetext turns "within 7 days"
    into that date)."""
    from .words import parse_date
    by, nd = parse_date(case.get("discount_by")), parse_date(case.get("notice_date"))
    if not (by and nd) or by <= nd:
        return None
    return (by - nd).days


def part_paid(case: dict):
    """Money received against the dishonoured cheque(s) after dishonour.

    0.0 when none was received (or the answer says so), the amount when it is
    stated, and None when a part-payment is described but no figure is given —
    which the validator treats as a gap, never as zero.
    """
    v = case.get("part_paid")
    if str(v if v is not None else "").strip() != "":
        f = to_float(v)
        if f is not None:
            return f
    t = str(case.get("part_payment") or "").strip()
    if not t or _NO_PART.search(t):
        return 0.0
    m = re.search(r"(?:INR|Rs\.?|₹)\s*([\d,]+(?:\.\d{1,2})?)[^.;\n]{0,40}?\b(?:received|paid)", t, re.I) \
        or re.search(r"\b(?:received|paid|part[- ]?payment of)\b[^\d.;\n]{0,20}(?:INR|Rs\.?|₹)\s*"
                     r"([\d,]+(?:\.\d{1,2})?)", t, re.I)
    return to_float(m.group(1)) if m else None
