"""The testers' run of 29.12.2026 ("CEAT_Console_Gaps_29122026"), rebuilt from
the answers the hosted matters held.

Only what the live reading worded differently from the earlier rounds is given;
the rest of each matter is the same."""
import copy

from . import fixtures_round4 as R4
from . import fixtures_round5 as R5
from . import fixtures_round6 as R6

fm = dict(
    R6.fm,
    fm_mitigate_clause="14.2, 14.3",
    fm_event=("Inundation following landfall of Cyclone Mithra at CEAT Limited, Ambernath Plant, MIDC Addl. Ambernath, "
              "District Thane, Maharashtra – 421506, followed by closure and goods-vehicle movement restrictions in the "
              "affected zone under Order No. DC/TNE/DM/2026/1194 dated 13.12.2026"),
    affected=("CEAT's performance is prevented only for 900 tyres of size 11R22.5 16PR TBR – bus application, nominated "
              "from Ambernath for delivery during 14.12.2026 to 24.12.2026. CEAT is not claiming relief for the whole "
              "December schedule: 600 tyres of size 295/80 R22.5 can be supplied from Nashik, and the 520 tyres of size "
              "10.00-20 16PR and 380 tyres of size 9.00-20 16PR scheduled from Nashik are not affected."),
    impact=("The estimated restoration period is approximately 21 days from 12.12.2026, i.e. on or about 02.01.2027, "
            "comprising de-watering for 5 days, electrical inspection for 6 days. This estimate is subject to the "
            "Collector's order being lifted."),
    quantities=[dict(period="December 2026 - 11R22.5 16PR", sched="900", done="0", pend="900", due="14.12.2026 – 24.12.2026"),
                dict(period="December 2026 - 295/80 R22.5", sched="600", done="0", pend="600", due="16.12.2026 – 28.12.2026"),
                dict(period="December 2026 - 10.00-20 16PR", sched="520", done="0", pend="520", due="10.12.2026 – 22.12.2026"),
                dict(period="December 2026 - 9.00-20 16PR", sched="380", done="0", pend="380", due="12.12.2026 – 26.12.2026")],
    mitigation=("A surveyor was appointed on 13.12.2026. Salvage and de-watering are being carried out under survey. CEAT "
                "can supply 600 tyres of size 295/80 R22.5 from Nashik. Applications for movement passes for finished "
                "goods lying outside flood affected bays may be made to the Tahsildar, Ambernath."),
    relief=("On valid notice under Clause 14.2, the affected obligations are suspended for the duration of the event, "
            "and Clause 9.4 shall not apply to any delay attributable to the event. Relief is claimed only for the 900"
            " tyres of size 11R22.5 16PR whose delivery is actually prevented by the event."),
    fm_schedule="MCW/DS/2026/12",
)
s138 = dict(
    R6.s138,
    background="dealership; dealer code CEAT/E/GHY/0318; credit terms are 30 days from invoice date",
)
consumer = copy.deepcopy(R6.consumer)
consumer["paras"][0]["text"] = ("The Said Notice states that your client operates a fleet of goods carriages and purchases CEAT tyres "
                             "through M/s Sahyadri Tyre House, Pune. CEAT records identify M/s Sahyadri Tyre House, Pune as an "
                             "authorised dealer.")
consumer["paras"][5]["text"] = ("The claim was not rejected arbitrarily or in full. CEAT allowed the claim for three tyres at full invoice"
                             " value of INR 1,65,000/- and rejected the remaining nine tyres with recorded technical reasons.")
consumer["paras"][6]["text"] = ("The Said Notice claims loss of business and hire charges due to three vehicles allegedly remaining off "
                             "the road for about 28 days. CEAT's records provided for this draft do not contain proof of such loss.")
breach = dict(
    R6.breach,
    clause_no="3.1, 9.1, 11.1",
    breach_facts=("The goods-in-transit and storage insurance policy bearing Policy No. GIT/OR/2025/44187 lapsed on expiry "
                  "on 31.10.2026 for non-payment of renewal premium, with no cover in force from 01.11.2026 to date. A fire "
                  "occurred on 21.11.2026 at approximately 23:15 hrs at the transit godown of M/s Konark Roadlines Private "
                  "Limited at Plot 9, Khurda Industrial Estate, District Khordha, Odisha. Six consignments of CEAT Limited "
                  "bearing consignment notes KRL/2026/4411 and KRL/2026/4428 were present at the godown and suffered total "
                  "loss with no salvage of commercial value. The Transporter did not produce any policy covering the date of"
                  " loss and stated that renewal was under process."),
    cap_answer=("The aggregate cap of INR 25,00,000/- does not apply where the loss arises in circumstances in which the "
                "Transporter was in breach of Clause 9.1, or where the loss arises from the wilful default of the "
                "Transporter or of any person to whom it has entrusted the goods. The loss occurred on 21.11.2026 after "
                "the insurance policy had lapsed on 31.10.2026 and no cover was in force from 01.11.2026."),
)
cnd = dict(
    R6.cnd,
    cnd_right=("CEAT (word), Reg. No. 302411, Class 12, goods: tyres, tubes and flaps, applied 1975-02-14, renewed up to "
               "2032-02-13, status: Registered\nCEAT (device / logo), Reg. No. 302412, Class 12, goods: tyres, tubes and "
               "flaps, applied 1975-02-14, renewed up to 2032-02-13, status: Registered\nCEAT (word), Reg. No. 1876540, "
               "Class 35, services: retail, dealership and distribution services relating to tyres, applied 2009-09-22, "
               "renewed up to 2029-09-21, status: Registered\nCEAT Limited's website www.ceat.com carries original product"
               " descriptions, specification tables and product photographs commissioned by and belonging to CEAT "
               "Limited."),
)
price = dict(
    R5.price,
    reason=("composite Raw Material Index (\"CRMI\") movement from the base value of 100.00 as at 01.10.2025 to 111.40 "
            "as at 30.11.2026"),
)
renewal = dict(
    R4.renewal,
    directors=[dict(name="Mr. Jignesh Patel, Designated Partner"),
               dict(name="Mrs. Hetal Patel, Designated Partner")],
    stock_held="8420 tyres of consignment stock/property of CEAT Limited valued at 48600000 as on 2026-11-30",
)
generic = dict(
    R5.generic,
    gen_consequences=("If the demands are not complied with within 15 days from receipt of the notice, CEAT will take steps to "
                      "take back possession of its equipment and unsold consignment stock, claim for the period during which the"
                      " equipment and stock have been retained after the return period expired, and require payment of the book "
                      "value or recorded value for any item that is damaged or missing, without prejudice to CEAT's rights and "
                      "remedies. Proceedings, if required, are contemplated before the courts at Coimbatore."),
)

CASES = {n: (n, c) for n, c in (("fm", fm), ("s138", s138), ("consumer", consumer), ("breach", breach), ("cnd", cnd),
                                ("price", price), ("renewal", renewal), ("generic", generic))}
