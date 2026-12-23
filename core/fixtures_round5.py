"""The testers' run of 22.12.2026 ("CEAT Legal Open Gaps To Fix"), rebuilt
from the hosted drafts' own wording.

The 22.12 drafts were made on the round-four code with the live model, so the
inputs differ from round four where the model read the testers' papers
differently: the force majeure quantities came as four rows, the termination
deposit is refunded, the breach obligation came as one "you were required
to …" sentence. `_clauses` stands in for the numbered clauses read from the
attached agreement (clauses.clause_index). BAD lists the defects the testers
quoted, which must not come back; KEEP lists wording from CEAT's approved
samples that stays."""
from . import fixtures_round4 as R4

_TSA = [  # Transport Services Agreement dated 15.04.2025 (breach)
    ["2.1", "The Transporter shall collect the goods from the Company's plants and depots and deliver them to the "
            "consignees named in the consignment note within the transit times in Schedule 2."],
    ["3.1", "The Transporter shall hold the goods in safe custody at all times while in its possession, including "
            "at any transit godown, and shall store them only at premises notified to the Company."],
    ["9.1", "The Transporter shall take out and maintain at all times during the term, at its own cost, a "
            "goods-in-transit and storage insurance policy for a sum insured of not less than INR 5,00,00,000 "
            "covering the Company's goods in its custody, and shall furnish a copy of the policy and every renewal "
            "to the Company within 7 days of issue."],
    ["9.3", "The Transporter's liability for loss of or damage to the goods shall not exceed INR 25,00,000 in any "
            "contract year, provided that the said limit shall not apply where the Transporter was in breach of "
            "Clause 9.1."],
    ["11.1", "The Transporter shall not sub-contract the whole or any part of the services without the prior "
             "written consent of the Company."],
    ["12.1", "If either party commits a breach of this Agreement, the other party may by written notice require "
             "the breach to be remedied within 30 days of receipt of the notice."],
    ["21.1", "The courts at Mumbai shall have exclusive jurisdiction over all disputes arising out of this "
             "Agreement."],
]

_DA = [  # Dealership Agreement dated 01.07.2024 (termination)
    ["10.3", "Title to the goods supplied on consignment shall not pass to the Dealer, and such goods shall remain "
             "the property of the Company until sold to a customer in the ordinary course."],
    ["16.2", "Either party may terminate this Agreement for convenience by giving 90 days' written notice to the "
             "other."],
    ["17.1", "Upon termination the Dealer shall (a) pay all amounts then due to the Company; (b) submit a statement "
             "of unsold Company stock within 15 days; (c) remove all signage bearing the Company's marks; and (d) "
             "cease to describe itself as an authorised dealer."],
    ["21.1", "This Agreement shall be governed by the laws of India and the courts at Ernakulam shall have "
             "exclusive jurisdiction over all disputes arising out of or in connection with it."],
]

_ELA = [  # Equipment Loan Agreement dated 12.08.2023 (generic)
    ["1.1", "The Company lends the equipment listed in the Schedule for use at the Dealer's premises solely in "
            "connection with the sale and servicing of the Company's products."],
    ["1.2", "The equipment is and shall at all times remain the sole and absolute property of the Company and the "
            "Dealer holds the equipment as a bailee of the Company."],
    ["4.1", "Goods supplied on consignment basis remain the Company's property until sold by the Dealer to a "
            "customer in the ordinary course, and the Dealer shall render a monthly account of consignment stock "
            "sold and unsold."],
    ["6.2", "On this Agreement coming to an end, the Dealer shall at its own cost return the equipment, together "
            "with all unsold consignment stock and a reconciled account, within 30 days."],
]

breach = dict(R4.breach,
    obligation=("you were required to hold the Company's goods in safe custody at all times while in your "
                "possession, including at any transit godown; to take out and maintain at all times during the "
                "term, at its own cost, a goods-in-transit and storage insurance policy for a sum insured of not "
                "less than INR 5,00,00,000/- covering the Company's goods in your custody, whether in transit or "
                "at any transit godown, and to furnish a copy of the policy and every renewal to the Company "
                "within 7 (seven) days of issue; and not to sub-contract the whole or any part of the services "
                "without the prior written consent of the Company"),
    breach_facts=("The goods-in-transit and storage insurance policy No. GIT/OR/2025/44187 for M/s Konark Roadlines "
                  "Private Limited lapsed on expiry on 31.10.2026 for non-payment of renewal premium, with no cover "
                  "in force from 01.11.2026. The fire at your Khurda transit godown occurred on 21.11.2026, when six "
                  "consignments of the Company bearing consignment notes KRL/2026/4411, KRL/2026/4428, "
                  "KRL/2026/4440, KRL/2026/4455, KRL/2026/4462 and KRL/2026/4470 were present and suffered total "
                  "loss with no salvage of commercial value. The declared value of the said six consignments is "
                  "4120000. You did not produce any policy covering the date of loss and stated that renewal was "
                  "under process. Separately, you have been running the Raipur lanes through M/s Satpura Carriers, "
                  "Nagpur since 05.10.2026 without the Company's consent, noticed when a Satpura lorry turned up at "
                  "Halol on 07.12.2026."),
    cure_steps=("maintaining the insurance required under Clause 9.1 and furnishing the policy and renewal documents "
                "to the Company; ceasing unauthorised sub-contracting and confirming that no services are being "
                "sub-contracted without the Company's prior written consent; making good the loss of INR "
                "41,20,000/- suffered in respect of the six consignments destroyed in the Khurda godown fire"),
    jurisdiction="",
    _clauses=_TSA,
)

termination = dict(R4.termination,
    wind_down=("pay all amounts then due to the Company (Clause 17.1(a))\n"
               "submit a statement of unsold Company stock within 15 (fifteen) days of receipt of this notice "
               "(Clause 17.1(b))\n"
               "remove all signage, fascia and display material bearing the Company's marks within 15 (fifteen) "
               "days of the Effective Date (Clause 17.1(c))\n"
               "cease to describe yourself as an authorised dealer of the Company (Clause 17.1(d))"),
    stock_held="approximately 240 units of unsold CEAT stock at dealer — statement to be called for",
    stock_clause="17.1(b)",
    jurisdiction="Ernakulam", jurisdiction_clause="21.1 (exclusive)",
    _clauses=_DA,
)

_FM_Q = [
    ("December 2026 - 11R22.5 16PR, Ambernath, prevented", "900", "900", "14.12.2026 – 24.12.2026"),
    ("December 2026 - 295/80 R22.5, Ambernath nominated, divertible to Nashik", "600", "600",
     "16.12.2026 – 28.12.2026"),
    ("December 2026 - 10.00-20 16PR, Nashik, unaffected", "520", "520", "10.12.2026 – 22.12.2026"),
    ("December 2026 - 9.00-20 16PR, Nashik, unaffected", "380", "380", "12.12.2026 – 26.12.2026"),
]
fm = dict(R4.fm,
    noticee_cin="", attn_name="",
    affected=("Delivery of 900 tyres of size 11R22.5 16PR scheduled from Ambernath under December 2026 Delivery "
              "Schedule No. MCW/DS/2026/12 is prevented. The Company is not claiming relief for the whole December "
              "schedule: 600 tyres of size 295/80 R22.5 can be supplied from Nashik, and the 520 tyres of size "
              "10.00-20 16PR and 380 tyres of size 9.00-20 16PR scheduled from Nashik are not affected."),
    impact=("Approximately 21 days from the date of the event, i.e. on or about 02.01.2027. Estimate subject to the "
            "Collector's order being lifted."),
    quantities=[dict(period=p, sched=s, done="0", pend=d, due=w) for p, s, d, w in _FM_Q],
    mitigation=("Surveyor appointed 13.12.2026.\nSalvage and de-watering being carried out under survey.\n"
                "600 tyres of size 295/80 R22.5 can be supplied from Nashik."),
)

price = dict(R4.price,
    reason="Increase in Composite Raw Material Index / raw material movement",
    pre_orders=("Orders accepted by CEAT Limited before the effective date of the revision shall be supplied at the "
                "price prevailing when the order was accepted, notwithstanding that delivery falls after the "
                "effective date. This includes the open orders accepted and not yet delivered as on 15.12.2026."),
    open_orders="3,180 tyres as on 15.12.2026",
)

cnd = dict(R4.cnd,
    cnd_right=("CEAT (word), Reg. No. 302411, Class 12, Tyres, tubes and flaps, applied 14.02.1975, renewed up to "
               "13.02.2032, status Registered; CEAT (device / logo), Reg. No. 302412, Class 12, Tyres, tubes and "
               "flaps, applied 14.02.1975, renewed up to 13.02.2032, status Registered. The Company's registered "
               "trademarks are valid and subsisting."),
    cnd_acts=("At M/s Trident Tyre Mart, Shop No. 7-8, Gill Road, Near Bhattian Chowk, Ludhiana - 141003, Punjab, "
              "observed during the field visit on 28.11.2026: the fascia board above the shop reads \"CEAT AUTHORISED "
              "DEALER\" with the CEAT logo; a second board inside the shop above the billing counter carries the "
              "CEAT logo alone. On the website ceat-ludhiana.example, captured on 29.11.2026, product descriptions "
              "and specification tables for 7 CEAT products are reproduced word for word from www.ceat.com, and 14 "
              "product photographs identical to those on www.ceat.com are used."),
    cnd_stop=R4.cnd["cnd_stop"] + "\nprovide a written undertaking confirming compliance",
)

generic = dict(R4.generic,
    gen_consequences=("If the demanded return, handover and account are not completed within the stated period, "
                      "the Company will take steps to take back possession of its equipment and unsold consignment "
                      "stock, claim compensation for the period during which the Dealer has retained the Company's "
                      "property after the due date for return, and require payment of the written down book value "
                      "of any equipment that is damaged or missing, without prejudice to the Company's rights under "
                      "the Equipment Loan Agreement"),
    _clauses=_ELA,
)

s138 = dict(R4.s138,
    background="M/s Brahmaputra Auto LLP, Guwahati, Dealer Code CEAT/E/GHY/0318; credit terms are 30 days from invoice date",
    cheques=[dict(c, memo_recd="") for c in R4.s138["cheques"]],
)

consumer = R4.consumer

CASES = {
    "breach": ("breach", breach), "termination": ("termination", termination), "fm": ("fm", fm),
    "price": ("price", price), "cnd": ("cnd", cnd), "generic": ("generic", generic), "s138": ("s138", s138),
    "consumer": ("consumer", consumer),
}

# The testers' quoted defects (22.12.2026): none of these may appear.
BAD = {
    "breach": ["for that purpose to:\n   (a) maintaining", "making good the loss",
               "In terms of Clause 12.1 of the Agreement, your obligations", "at its own cost",
               "is 4120000", "Nagpur since 05.10.2026 without the Company's consent, noticed when a Satpura lorry "
               "turned up at Halol on 07.12.2026. The breach subsists."],
    "termination": ["(Rupees Three Lakh Eighteen Thousand Only) (Clause", "under Clause 17.1(b) of the Agreement:",
                    "statement to be called for", "at dealer"],
    "generic": ["take steps to take back possession", "the Dealer has retained",
                "without prejudice to the Company's rights under the Equipment Loan Agreement",
                "under Clause 1.2 of the Agreement, namely", "Without prejudice to the Company's other rights, any"],
    "price": ["the movement in the Increase in"],
    "fm": ["divertible to Nashik", "unaffected |", "| 2400 |", "surveyor appointed 13.12.2026",
           "de-watering being carried out", "Estimate subject to", "4 days later", "— Clause 14.\n"],
    "cnd": ["observed during the field visit on", "trademarks", "Ludhiana 141003", "Ludhiana - 141003",
            "provide a written undertaking confirming compliance", "for 7 CEAT products", "Sir/Madam,"],
    "s138": ["Dealer Code CEAT/E/GHY/0318; credit terms are", "That this notice is issued within 30 (thirty) days of "
             "receipt of the information from the bank"],
    "consumer": ["and 9 tyres", " 3 tyres", "3 accepted tyres"],
}

# Approved-template wording that must survive.
KEEP = {
    "s138": ["to our shock", "demonstrating your disregard for the consequences of non-payment", "15 (FIFTEEN) days"],
    "breach": ["remedy/cure", "Please note that a copy of this notice has been retained by us"],
    "consumer": ["Dear Sir/Madam,", "authorized dealers", "Notwithstanding and without prejudice"],
    "cnd": ["Dear Sir,", "jurisdiction of the courts at Mumbai", "Without prejudice to the Company's other rights"],
    "termination": ["jurisdiction of the courts at Ernakulam", "Clause 21.1",
                    "(Clause 17.1(a)), being INR 3,18,000/-", "the property of the Company under Clause 10.3"],
    "generic": ["Dear Sir,", "jurisdiction of the courts at Coimbatore"],
    "price": ["the increase in the Composite Raw Material Index", "the open orders for 3,180 tyres"],
    "fm": ["Ref: Supply Agreement dated 01.04.2025 — Clause 14.2.", "four days later",
           "a surveyor was appointed on 13.12.2026", "This estimate is subject to"],
}
