"""The testers' run of 24.12.2026 ("CEAT Console Open Item Decisions"),
rebuilt from the answers the hosted matters held.

The 24.12 drafts were fresh matters on the round-five code: the live model
read the same papers and worded them differently, so fixes tied to the 22.12
wording did not apply. VARIANTS says the same facts in other ways again.
`_clauses` stands in for the attached agreements' numbered clauses."""
from . import fixtures_round4 as R4
from . import fixtures_round5 as R5

_TSA = [c if c[0] != "21.1" else
        ["16.1", "Disputes arising out of this Agreement shall be referred to arbitration by a sole arbitrator seated at "
                 "Mumbai and, subject thereto, the courts at Mumbai shall have jurisdiction."] for c in R5._TSA]
_DA = [["10.3", "The Dealer shall store the goods at the premises notified to the Company."],
       ["16.2", "Either party may terminate this Agreement for convenience by giving 90 days' written notice."],
       ["16.3", "Until the effective date of termination the parties shall continue to perform their obligations."],
       ["17.1", "Upon termination the Dealer shall: (a) pay all amounts then due to the Company; (b) submit a statement of "
                "unsold stock within 15 days, and the Company may at its option repurchase such stock at invoice price less "
                "5%; (c) remove all signage bearing the Company's marks; and (d) cease to describe itself as an authorised "
                "dealer."],
       ["21.1", "The courts at Ernakulam shall have jurisdiction."]]

breach = dict(R5.breach,
    clause_no="9.1, 11.1", cure_steps="", jurisdiction="Mumbai", jurisdiction_clause="16.1",
    dispute_clause="16.1", arbitration_seat="Mumbai",
    obligation=("take out and maintain at all times during the term, at its own cost, a goods-in-transit and storage "
                "insurance policy for a sum insured of not less than 50000000 covering the Company's goods in the "
                "Transporter's custody, whether in transit or at any transit godown, and furnish a copy of the policy and "
                "every renewal to the Company within 7 days of issue (Clause 9.1); not sub-contract the whole or any part "
                "of the services without the prior written consent of the Company (Clause 11.1)"),
    breach_facts=("Bharat General Insurance Company Limited confirmed on 2026-12-09 that policy no. GIT/OR/2025/44187 "
                  "lapsed on expiry on 2026-10-31 for non-payment of renewal premium and that no cover was in force from "
                  "2026-11-01 to date. The fire at the Transporter's Khurda transit godown occurred on 2026-11-21 at "
                  "approximately 23:15 hrs. Six CEAT consignments, KRL/2026/4411, KRL/2026/4428, KRL/2026/4440, "
                  "KRL/2026/4455, KRL/2026/4462 and KRL/2026/4470, were lying at that godown and were destroyed, with "
                  "total declared value 4120000 and no salvage of commercial value. The surveyor recorded that the "
                  "Transporter did not produce any policy covering the date of loss and stated that renewal was under "
                  "process. CEAT's internal email dated 2026-12-14 also records that the Transporter had been running the "
                  "Raipur lanes through M/s Satpura Carriers, Nagpur since 2026-10-05 without CEAT's consent, noticed when "
                  "a Satpura lorry turned up at Halol on 2026-12-07."),
    consequences=("If the breaches are not remedied within 30 (THIRTY) days of receipt, CEAT may terminate the Transport "
                  "Services Agreement by further written notice under Clause 12.1 and pursue recovery and other remedies, "
                  "while reserving rights under Clauses 12.2 and 12.3."),
    cap_clause="9.3",
    cap_answer=("Clause 9.3 caps liability at 2500000 in the aggregate in any contract year, but states that the limit "
                "shall NOT apply and the Transporter shall be liable for the whole of the loss where the loss arises in "
                "circumstances in which the Transporter was in breach of Clause 9.1. The insurance confirmation states "
                "that no cover was in force from 2026-11-01, and the loss occurred on 2026-11-21."),
    schedule=[dict(r, finding=str(r["finding"]).rstrip(". ")
                   + "; lying at the Transporter's Khurda transit godown on 21.11.2026") for r in R5.breach["schedule"]],
    _from_docs=["obligation", "breach_facts", "clause_no", "schedule"], _clauses=_TSA)

cnd = dict(R5.cnd,
    cnd_right=("CEAT Limited relies on the CEAT word mark, Reg. No. 302411, Class 12, for tyres, tubes and flaps, applied on "
               "14.02.1975, renewed up to 13.02.2032, status Registered; CEAT device / logo, Reg. No. 302412, Class 12, for "
               "tyres, tubes and flaps, applied on 14.02.1975, renewed up to 13.02.2032, status Registered; CEAT word mark, "
               "Reg. No. 1876540, Class 35, for retail, dealership and distribution services relating to tyres, applied on "
               "22.09.2009, renewed up to 21.09.2029, status Registered. CEAT Limited's website www.ceat.com carries "
               "original product descriptions, specification tables and product photographs commissioned by and belonging "
               "to CEAT Limited."),
    jurisdiction="Ludhiana", _from_docs=["jurisdiction", "cnd_right"])

_SCH = "December 2026 Schedule No. MCW/DS/2026/12 - "
fm = dict(R5.fm,
    noticee_cin="U34103KL2015PLC041207",
    fm_event=("Inundation at CEAT Limited's Ambernath Plant following landfall of Cyclone Mithra, and District Collector, "
              "Thane Order No. DC/TNE/DM/2026/1194 dated 13.12.2026 requiring affected-zone industrial units to remain "
              "closed and restricting goods-vehicle movement"),
    affected=("Delivery of 900 tyres of 11R22.5 16PR TBR – bus application from Ambernath under December 2026 Schedule No. "
              "MCW/DS/2026/12 is prevented. CEAT can supply 600 tyres of 295/80 R22.5 from Nashik, and the Nashik "
              "quantities of 520 tyres of 10.00-20 16PR and 380 tyres of 9.00-20 16PR are not affected."),
    impact=("Approximately 21 days from 12.12.2026, i.e. on or about 02.01.2027. Estimate subject to the Collector's "
            "order being lifted."),
    mitigation=("A surveyor was appointed on 13.12.2026. Salvage and de-watering are being carried out under survey. CEAT "
                "can supply 600 tyres of 295/80 R22.5 from Nashik. The restoration estimate includes de-watering for 5 "
                "days, electrical inspection and certification for 6 days, mould and press inspection for 6 days, and "
                "trial runs for 4 days."),
    relief=("Suspension under Clause 14.4 of only the affected obligations actually prevented by the event, and "
            "non-application of Clause 9.4 to delay attributable to the event, limited to 900 tyres of 11R22.5 16PR TBR – "
            "bus application under December 2026 Schedule No. MCW/DS/2026/12."),
    quantities=[dict(period=_SCH + "11R22.5 16PR TBR – bus application", sched="900", done="0", pend="900",
                     due="14.12.2026 – 24.12.2026"),
                dict(period=_SCH + "295/80 R22.5 TBR – bus application", sched="600", done="0", pend="600",
                     due="16.12.2026 – 28.12.2026"),
                dict(period=_SCH + "10.00-20 16PR Bias – truck application", sched="520", done="0", pend="520",
                     due="10.12.2026 – 22.12.2026"),
                dict(period=_SCH + "9.00-20 16PR Bias – truck application", sched="380", done="0", pend="380",
                     due="12.12.2026 – 26.12.2026")])

termination = dict(R5.termination,
    wind_down=("Until the effective date, the Dealer shall continue to perform its obligations under the Agreement (Clause "
               "16.3)\n" + R5.termination["wind_down"]),
    stock_held="", stock_clause="", _clauses=_DA)

s138 = dict(R5.s138, background="dealer of CEAT; credit terms are 30 days from invoice date")

recovery = dict(R4.recovery,
    relationship=("Dealership under the Dealership Agreement executed at Coimbatore on 2019-07-01; CEAT Limited appointed M/s "
                  "Annapoorna Tyre Traders as a non-exclusive dealer for the sale of tyres, tubes and flaps in Coimbatore "
                  "District, Tamil Nadu under Dealer Code CEAT/S/CBE/0774."),
    jurisdiction="Chennai", dispute_clause="20.1", arbitration_seat="Chennai")
recovery_offer = dict(recovery, discount_pct="10", discount_by="2026-12-20")

consumer = dict(R5.consumer, paras=[dict(p) for p in R5.consumer["paras"]],
                demands=[dict(d) for d in R5.consumer["demands"]])
consumer["paras"][6]["text"] = ("CEAT records do not support the alleged 28 days vehicle idling or alleged loss of business or "
                                "hire charges. CEAT records show that your client is a goods transport business and the tyres "
                                "were bought for commercial use.")
consumer["paras"][7]["text"] = ("CEAT records show that three tyres were accepted and 165000 was already credited through the "
                                "dealer on 23.11.2026.")
consumer["demands"][0]["note"] = ("3 tyres were accepted as manufacturing defects and 165000 was credited through the dealer on "
                                  "23.11.2026.")

CASES = {"breach": ("breach", breach), "cnd": ("cnd", cnd), "fm": ("fm", fm), "termination": ("termination", termination),
         "s138": ("s138", s138), "recovery": ("recovery", recovery), "recovery_offer": ("recovery", recovery_offer),
         "consumer": ("consumer", consumer)}

# (case, answers put another way, what the notice must say, what it must not)
VARIANTS = [
    ("s138", dict(cheques=[dict(c, memo_recd=r) for c, r in zip(R4.s138["cheques"], ("about 22.11.2026", "2026-12-01"))]),
     ["received by the Company on or about 22.11.2026 and on 01.12.2026 respectively"], ["[●", "on or after those dates"]),
    ("s138", dict(cheques=[dict(c, memo_recd="on or about 2 December 2026") for c in R4.s138["cheques"]]),
     ["received by the Company on or about 02.12.2026, and this notice"], ["[●", "respectively, and"]),
    ("fm", dict(mitigation="1. Surveyor appointed 13.12.2026\n2. Salvage and de-watering underway under survey\n"
                           "3. 600 tyres of 295/80 R22.5 are being supplied from the Nashik plant since the moulds are there\n"
                           "4. De-watering 5 days; electrical certification 6 days; trial runs 4 days"),
     ["the supply of 600 tyres of 295/80 R22.5 from the Nashik plant"], ["since the moulds", "trial runs", "5 days; "]),
    ("fm", dict(mitigation="CEAT applied on 14.12.2026 to the Tahsildar, Dombivli, for a movement pass in terms of the "
                           "Collector's order. Available stock will be allocated on a priority basis to the affected schedule."),
     ["applied on 14.12.2026 to the Tahsildar, Dombivli, for a movement pass", "on a priority basis",
      "the supply of 600 tyres"], ["restoration estimate"]),
    ("cnd", dict(cnd_right="1. CEAT (word) - Registration No. 302411 in Class 12\n2. CEAT (device) - Registration No. 302412 in "
                           "Class 12", jurisdiction="The courts at Ludhiana"),
     ["1 | CEAT (word) | 302411 | 12", "2 | CEAT (device) | 302412 | 12", "the courts at Mumbai, the Company actually"],
     ["courts at Ludhiana", "relies on"]),
    ("termination", dict(_clauses=[c if c[0] != "17.1" else
                                   ["17.1", "On termination the Dealer shall (a) pay all sums due; (b) furnish a statement of "
                                            "unsold stock, which the Company shall have the option to buy back at invoice value "
                                            "less 10%."] for c in _DA]),
     ["reserves its option under Clause 17.1(b)", "less 10%"], ["remain the property of the Company", "perform its obligations "
                                                                "under the Agreement (Clause 16.3)"]),
    ("breach", dict(clause_no="Clause 9.1 and Clause 11.1; 9.1"),
     ["Clauses 3.1, 9.1 and 11.1", "INR 5,00,00,000/-"], ["9.1, 11.1, 9.1", "internal email", "50000000", "shall NOT"]),
    ("breach", dict(breach_facts=breach["breach_facts"].replace(
        "CEAT's internal email dated 2026-12-14 also records that the", "As per an internal mail of 14.12.2026 from logistics, the")),
     ["Raipur lanes through M/s Satpura Carriers"], ["internal mail", "from logistics"]),
]
