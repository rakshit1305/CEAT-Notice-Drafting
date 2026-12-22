"""The testers' run of 21.12.2026 ("CEAT Notice Console Final Fix List"),
rebuilt from the hosted drafts' own wording.

Each case reproduces the inputs behind one of the eleven notices the final fix
list was written against. BAD lists the defects the testers quoted, which must
not come back; KEEP lists wording from CEAT's approved sample notices that the
testers asked to change but that stays as the approved samples have it."""
SIG = dict(prior="No", authority_confirmed=True, notice_date="2026-12-16")

fm = dict(SIG,
    noticee_type="Company + directors", noticee_name="M/s MALABAR COACH WORKS LIMITED",
    noticee_cin="U34103KL2015PLC041207", email="purchase@malabarcoach.example",
    noticee_address="Survey No. 118/2, Kinaloor Industrial Area, Balussery Road, Kozhikode – 673586, Kerala",
    agreement_name="Supply Agreement", agreement_date="2025-04-01", clause_no="14", direction="CEAT is invoking it",
    fm_def_clause="14.1", fm_notice_clause="14.2", fm_notice_days="5", fm_mitigate_clause="14.3",
    fm_relief_clause="14.4", fm_payment_clause="14.5", fm_continue_clause="14.6", fm_end_clause="14.7",
    fm_end_days="3",
    fm_event=("Inundation at CEAT Limited's Ambernath Plant following landfall of Cyclone Mithra on 12.12.2026, "
              "together with District Collector, Thane Order No. DC/TNE/DM/2026/1194 dated 13.12.2026 requiring "
              "units in the affected zone, including MIDC Additional Ambernath, to remain closed and restricting "
              "movement of goods vehicles in the zone"),
    fm_date="2026-12-12",
    affected=("Only 900 tyres of size 11R22.5 16PR TBR scheduled from Ambernath are prevented. The Company is not "
              "claiming relief for 600 tyres of size 295/80 R22.5 because they can be supplied from Nashik, nor for "
              "520 tyres of size 10.00-20 16PR and 380 tyres of size 9.00-20 16PR scheduled from Nashik."),
    impact=("Approximately 21 days from the date of the event, i.e. on or about 02.01.2027; estimate subject to the "
            "Collector's order being lifted"),
    quantities=[dict(period="December 2026 - 11R22.5 16PR TBR bus application", sched="900", done="0", pend="900",
                     due="24.12.2026")],
    mitigation=("insurer surveyor appointed on 13.12.2026; salvage and de-watering being carried out under survey; "
                "600 tyres of size 295/80 R22.5 can be supplied from Nashik because the mould set was transferred to "
                "Nashik in October 2026; the Nashik scheduled quantities of 10.00-20 16PR and 9.00-20 16PR are not "
                "affected"),
    fm_continue=("If a Force Majeure event continues for more than 30 (thirty) days from the date on which it "
                 "commenced, the Buyer may, by 7 (seven) days' written notice, cancel the quantities affected by the "
                 "event, without liability on either side in respect of the quantities so cancelled"),
    relief=("suspension of delivery timelines only for the 900 prevented 11R22.5 16PR tyres during the force majeure "
            "event, and non-application of Clause 9.4 to any delay attributable to the event"),
    mode="BY REGISTERED POST A.D.", signatory_name="Ramesh Iyer", signatory_desig="General Manager – Legal",
)

breach = dict(SIG,
    noticee_type="Company + directors", noticee_name="M/s KONARK ROADLINES PRIVATE LIMITED",
    noticee_cin="U60232OR2018PTC029914",
    noticee_address="Plot N1/142, IRC Village, Nayapalli, Bhubaneswar 751015, Odisha",
    directors=[dict(name="Mr. Bikram Keshari Nayak"), dict(name="Ms. Sunita Mohanty")],
    agreement_name="Transport Services Agreement", agreement_date="2025-04-15", clause_no="12.1",
    obligation=("The Transporter shall collect CEAT Limited's goods from CEAT Limited's plants and depots and deliver "
                "them to the consignees named in the consignment note, and shall hold the goods in safe custody at "
                "all times while in its possession, including at any transit godown. The Transporter shall take out "
                "and maintain at all times during the term, at its own cost, a goods-in-transit and storage insurance "
                "policy for a sum insured of not less than INR 5,00,00,000/- covering CEAT Limited's goods in its "
                "custody, whether in transit or at any transit godown, and shall furnish a copy of the policy and of "
                "every renewal to CEAT Limited within 7 (seven) days of issue. The Transporter shall not sub-contract "
                "the whole or any part of the services without the prior written consent of CEAT Limited."),
    breach_facts=("The goods-in-transit and storage insurance policy No. GIT/OR/2025/44187 lapsed on expiry on "
                  "31.10.2026 for non-payment of renewal premium and no cover was in force from 01.11.2026. On "
                  "21.11.2026, at approximately 23:15 hrs, a fire occurred at the Transporter's Khurda transit godown "
                  "at Plot 9, Khurda Industrial Estate, District Khordha, Odisha. Six consignments of CEAT Limited, "
                  "consignment notes KRL/2026/4411, KRL/2026/4428, KRL/2026/4440, KRL/2026/4455, KRL/2026/4462 and "
                  "KRL/2026/4470, were lying at the Transporter's Khurda transit godown on 21.11.2026 and were "
                  "destroyed in the fire. The declared value of the said six consignments is INR 41,20,000/-. The "
                  "surveyor recorded total loss with no salvage of commercial value, no fire detection or suppression "
                  "system at the premises, and goods stacked against the distribution board wall. The premises were "
                  "not those notified to CEAT Limited as the Transporter's Bhubaneswar transit point. The Transporter "
                  "has also been running the Raipur lanes through M/s Satpura Carriers, Nagpur since 05.10.2026 "
                  "without CEAT Limited's consent, noticed when a Satpura lorry turned up at Halol on 07.12.2026."),
    cure_period="30 (THIRTY) days",
    cure_steps=("remedy the breach by maintaining the insurance required under Clause 9.1, furnishing the policy or "
                "renewal, ceasing sub-contracting without CEAT Limited's prior written consent, and addressing the "
                "loss of INR 41,20,000/- for the six consignments destroyed in the fire"),
    dues="4120000",
    cap_clause="9.3",
    cap_answer=("the Transporter's liability to CEAT Limited for loss of or damage to the goods shall not exceed "
                "INR 25,00,000/- in the aggregate in any contract year, provided that the said limit shall NOT apply "
                "and the Transporter shall be liable for the whole of the loss where the loss arises in "
                "circumstances in which the Transporter was in breach of Clause 9.1, or where the loss arises from "
                "the wilful default of the Transporter or of any person to whom it has entrusted the goods"),
    consequences=("If the breach is not remedied within the cure period, CEAT Limited may terminate the Agreement "
                  "forthwith by further written notice and may take further action for recovery of loss, without "
                  "prejudice to and reserving all rights"),
    mode="BY REGISTERED POST A.D. AND EMAIL", signatory_name="Ramesh Iyer",
    signatory_desig="General Manager – Legal", jurisdiction="Mumbai",
    schedule=[dict(ref=r, date=d, amt=a, finding=f + "; LOST IN GODOWN FIRE 21.11.2026") for r, d, a, f in [
        ("KRL/2026/4411", "2026-11-08", "962000", "Nashik – Raipur"),
        ("KRL/2026/4428", "2026-11-11", "1184000", "Halol – Bhubaneswar"),
        ("KRL/2026/4440", "2026-11-14", "736000", "Nashik – Cuttack"),
        ("KRL/2026/4455", "2026-11-17", "648000", "Halol – Raipur"),
        ("KRL/2026/4462", "2026-11-19", "402000", "Nashik – Rourkela"),
        ("KRL/2026/4470", "2026-11-20", "188000", "Halol – Khurda")]],
)

termination = dict(SIG,
    noticee_type="Company + directors", noticee_name="M/s SAHYADRI WHEELS PRIVATE LIMITED",
    noticee_cin="U50102KL2017PTC049882", dealer_code="CEAT/S/EKM/0561",
    noticee_address="42/1180, Banerji Road, Ernakulam, Kochi – 682018, Kerala",
    directors=[dict(name="Mr. Joseph Mathew"), dict(name="Mrs. Annie Joseph")],
    agreement_name="Dealership Agreement", agreement_date="2024-07-01", clause_no="16.2",
    subject_of=("your appointment as the Company's non-exclusive dealer for the sale of tyres, tubes and flaps in "
                "Ernakulam District, Kerala, under Dealer Code CEAT/S/EKM/0561"),
    ground="Convenience", notice_period="90 (ninety) days written notice", effective_date="2027-03-16",
    deposit_held="250000", dues="318000",
    wind_down=("pay all amounts then due to the Company (Clause 17.1(a)); current outstanding invoices are INR "
               "3,18,000 as on 30.11.2026 and are all within the 30-day credit period or marginally beyond; submit a "
               "statement of unsold Company stock within 15 (fifteen) days of this notice (Clause 17.1(b)); remove "
               "all signage, fascia and display material bearing the Company's marks within 15 (fifteen) days of the "
               "effective date (Clause 17.1(c)); cease to describe yourself as an authorised dealer of the Company "
               "on and from the effective date of termination (Clause 17.1(d))"),
    stock_held="approx. 240 units of unsold CEAT stock; statement to be called for",
    jurisdiction="Ernakulam", mode="BY SPEED POST", signatory_name="Ramesh Iyer",
    signatory_desig="General Manager – Legal",
)

renewal = dict(SIG,
    noticee_type="Partnership + partners", noticee_name="M/s TAPTI WAREHOUSING LLP", noticee_cin="AAF-4419",
    noticee_address="Plot 22, MIDC Area, Jalgaon 425003, Maharashtra",
    directors=[dict(name="Mr. Jignesh Patel"), dict(name="Mrs. Hetal Patel")],
    agreement_name="Carrying and Forwarding Agent Agreement", agreement_date="2022-04-01", expiry_date="2027-03-31",
    clause_no="3.2", intent="Do not renew", notice_period="60 (sixty) days",
    stock_held=("8420 tyres of consignment stock with book value INR 4,86,00,000 lying at the warehouse as on "
                "30.11.2026, held by the Agent on CEAT Limited's account"),
    stock_clause="1.1",
    wind_down=("Clause 18.1(a): Hand over to the Company or its nominee all goods of the Company then lying with the "
               "Agent, together with a reconciled stock statement, within 30 (thirty) days;\nClause 18.1(b): Hand "
               "over all records, registers, statutory filings and system access relating to CEAT Limited's goods;\n"
               "Clause 18.1(e): Remove all signage bearing CEAT Limited's marks and shall cease to describe itself "
               "as CEAT Limited's agent."),
    mode="BY SPEED POST", signatory_name="Ramesh Iyer", signatory_desig="General Manager – Legal",
)

_bank = "Axis Bank Limited, Bhangagarh Branch, G. S. Road, Guwahati – 781005"
s138 = dict(SIG,
    noticee_type="Partnership + partners", noticee_name="M/s Brahmaputra Auto LLP", noticee_cin="AAH-7721",
    noticee_address="Ganeshguri Complex, G. S. Road, Bhangagarh, Guwahati – 781005",
    dealer_code="CEAT/E/GHY/0318",
    directors=[dict(name="Mr. Pranab Jyoti Das"), dict(name="Ms. Rituparna Baruah")],
    background="Dealer with credit terms of 30 days from invoice date",
    invoices=[dict(no="CEAT/GH/2026/1144", date="2026-10-02", amt="275000"),
              dict(no="CEAT/GH/2026/1189", date="2026-10-22", amt="260000"),
              dict(no="CEAT/GH/2026/1203", date="2026-11-04", amt="150000")],
    cheques=[dict(no="772118", date="2026-11-12", amt="275000", bank=_bank, pres="2026-11-16", dis="2026-11-20",
                  reason="Funds Insufficient", memo="2026-11-20", memo_recd="2026-11-21"),
             dict(no="772131", date="2026-11-24", amt="410000", bank=_bank, pres="2026-11-26", dis="2026-11-30",
                  reason="Payment stopped by drawer", memo="2026-11-30", memo_recd="2026-12-01")],
    amount="685000", part_paid="0", mode="BY SPEED POST", signatory_name="Sameer Khan",
    signatory_desig="Senior Manager – Legal",
)

recovery = dict(SIG,
    noticee_type="Partnership + partners", noticee_name="M/s Annapoorna Tyre Traders",
    noticee_address="184, Trichy Road, Ramanathapuram, Coimbatore – 641045, Tamil Nadu",
    dealer_code="CEAT/S/CBE/0774", email="annapoorna.tyres.cbe@gmail.example",
    directors=[dict(name="Mr. R. Senthilkumar"), dict(name="Mr. K. Devaraj"), dict(name="Mrs. A. Lakshmi")],
    relationship=("Non-exclusive dealership for sale of tyres, tubes and flaps in Coimbatore District, Tamil Nadu "
                  "under Dealer Code CEAT/S/CBE/0774"),
    soa=[dict(ref="CEAT/CB/2026/0188", date="2026-03-09", amt="262000"),
         dict(ref="CEAT/CB/2026/0233", date="2026-03-28", amt="300000"),
         dict(ref="CEAT/CB/2026/0377", date="2026-05-16", amt="284000")],
    amount="846000", as_on_date="2026-11-30", interest="12", demand_days="15",
    interest_from="from the due date of each invoice", credit_days="30", jurisdiction="Chennai",
    mode="BY SPEED POST", signatory_name="Meena Marar", signatory_desig="General Manager – Legal",
)
recovery_offer = dict(recovery, discount_pct="10", discount_by="2026-12-20")

consumer = dict(
    advocate_name="A. K. Pathak, Advocate",
    advocate_address="318, Shaniwar Peth, Near District Court, Pune – 411030",
    email="akpathak.adv@example.com", notice_date="2026-12-02", notice_ref="AKP/LN/2026/0884",
    client_name="M/s Shivneri Logistics", client_address="Plot 14, Transport Nagar, Hadapsar, Pune – 411028",
    dealer="M/s Sahyadri Tyre House, Pune", dealer_authorised="Yes", claim_date="2026-10-18",
    inspection=("Our Inspection Report No. TS/PN/2026/118 dated 08.11.2026 records 12 tyres of size 295/80 R22.5 "
                "inspected on 06.11.2026 by S. Deshpande in the presence of the dealer; 3 tyres accepted as "
                "manufacturing defect for invoice value 165000 and 9 tyres rejected with recorded reasons of "
                "sustained under-inflation, overloading beyond rated load index, and impact damage / road hazard; "
                "copy furnished to your client through the dealer on 09.11.2026"),
    warranty_note=("Goods once sold will be taken back only in accordance with the manufacturer's warranty policy. "
                   "Warranty claims are processed by the manufacturer. The dealer invoice was issued by M/s Sahyadri "
                   "Tyre House on its own account."),
    paras=[dict(n=n, stance=s, text=t) for n, s, t in [
        ("1", "Deny", "M/s Sahyadri Tyre House is described in the dealer invoice as an authorised dealer of CEAT "
                      "Limited. The Said Notice describes your client as operating a fleet of goods carriages. No "
                      "CEAT record provided confirms the allegation of purchases for several years."),
        ("2", "Deny", "Dealer invoice STH/2026/0914 dated 14.03.2026 records sale to M/s Shivneri Logistics of 12 CEAT "
                      "TBR tyres of size 295/80 R22.5. The invoice total is INR 6,60,000/-, which includes fitting, "
                      "valves and wheel balancing service of INR 9,600/- and CGST + SGST of INR 56,400/-."),
        ("3", "Deny", "The dealer invoice records vehicle numbers advised by the buyer as MH-12-QR-4471, MH-12-QR-4478 "
                      "and MH-14-BT-9903. No further CEAT record provided verifies fitment or use."),
        ("4", "Deny", "CEAT's inspection found 3 tyres with manufacturing defects and accepted them. CEAT's inspection "
                      "rejected the remaining 9 tyres for sustained under-inflation, overloading beyond rated load "
                      "index, and impact damage / road hazard."),
        ("5", "Admit partially", "Our records show that claim no. WC/PN/2026/3341 lodged through M/s Sahyadri Tyre House "
                                 "on 18.10.2026. All 12 tyres were received and examined."),
        ("6", "Deny", "The claim was not rejected outright. CEAT accepted 3 tyres as manufacturing defects and issued "
                      "credit note CN/PN/2026/0612 dated 20.11.2026 for INR 1,65,000/-."),
        ("7", "Deny", "No CEAT record provided verifies that three vehicles remained off road for about 28 days. "
                      "CEAT's internal note records that the tyres were bought for commercial use."),
        ("8", "Deny", "CEAT's records do not support the claimed loss of business or notice costs."),
        ("9", "Deny", "CEAT disputes the allegations and monetary claims."),
    ]],
    demands=[dict(d="replace all 12 tyres free of cost or refund INR 6,60,000/- being the price thereof", resp="Denied",
                  note="3 Tyres were accepted as manufacturing defects and credit note CN/PN/2026/0612 dated "
                       "20.11.2026 for INR 1,65,000/- was issued through the dealer."),
             dict(d="pay INR 2,00,000/- towards loss of business and hire charges", resp="Denied",
                  note="No CEAT record provided verifies 28 days of idling or the alleged loss."),
             dict(d="pay INR 50,000/- towards the cost of this notice", resp="Denied",
                  note="CEAT's records do not support liability for notice costs.")],
    goodwill="the 9 rejected tyres are retained at the dealer's premises and are available for collection or re-examination",
    reply_date="2026-12-16", mode="BY SPEED POST AND EMAIL", signatory_name="Meena Marar",
    signatory_desig="General Manager – Legal", authority_confirmed=True,
)

price = dict(SIG,
    noticee_type="Company + directors", noticee_name="M/s Vindhya Commercial Vehicles Limited",
    noticee_address="Plot 7, Sector 3, Pithampur Industrial Area, Dhar – 454775, Madhya Pradesh",
    agreement_name="Supply Agreement", agreement_date="2025-10-01", clause_no="7.3",
    reason="composite Raw Material Index / raw-material movement", effective_date="2027-04-01",
    price_working="\n".join([
        "Supply Agreement dated 01.10.2025, Clause 7.2: the base CRMI as at 01.10.2025 is 100.00",
        "Latest published CRMI relied upon: 111.40 for month ended 30.11.2026",
        "Movement against base shown in the Raw Material Index Sheet: +11.40%",
        "Clause 7.3 threshold: CRMI movement by more than 5% above or below the base",
        "Clause 7.3 cap: no single revision shall exceed 8%, whether upward or downward, however much the CRMI may have moved",
        "Percentage applied for this revision: 8% upward",
        "Excess movement over the single-revision cap: 3.40%, to be carried forward to the next review under Clause 7.3",
        "Clause 7.4 effective-date rule: revision can take effect only from the first day of a calendar quarter and only "
        "where not less than 30 days' prior written notice has been given before that first day",
        "Notice date: 16.12.2026; the first available calendar-quarter day satisfying the 30-day prior written notice "
        "requirement is 01.04.2027"]),
    prices=[dict(sku="11R22.5 16PR CEAT Winmile / CT-1122-16", old="24800", nw="26784", pct="8%"),
            dict(sku="295/80 R22.5 CEAT Milaze XL / CT-2958-22", old="31200", nw="33696", pct="8%"),
            dict(sku="10.00-20 16PR CEAT Mile XL / CT-1000-20", old="19600", nw="21168", pct="8%")],
    mode="BY SPEED POST", signatory_name="Ramesh Iyer", signatory_desig="General Manager – Legal",
)

cnd = dict(SIG,
    noticee_type="Individual / sole proprietor", noticee_name="Mr. Harpreet Singh Sandhu",
    firm_name="M/s Trident Tyre Mart",
    noticee_address="Shop No. 7-8, Gill Road, Near Bhattian Chowk, Ludhiana 141003, Punjab",
    cnd_right=("The Company relies on the following registered trade marks: CEAT (word), Reg. No. 302411, Class 12, "
               "tyres, tubes and flaps, applied 14.02.1975, renewed up to 13.02.2032, status Registered; CEAT "
               "(device / logo), Reg. No. 302412, Class 12, tyres, tubes and flaps, applied 14.02.1975, renewed up "
               "to 13.02.2032, status Registered; CEAT (word), Reg. No. 1876540, Class 35, retail, dealership and "
               "distribution services relating to tyres, applied 22.09.2009, renewed up to 21.09.2029, status "
               "Registered. The Company also owns original product descriptions, specification tables and product "
               "photographs on www.ceat.com, commissioned by and belonging to the Company."),
    cnd_acts=("At M/s Trident Tyre Mart, Shop No. 7-8, Gill Road, Near Bhattian Chowk, Ludhiana 141003, on "
              "28.11.2026, the fascia board above the shop read \"CEAT AUTHORISED DEALER\" with the CEAT logo and a "
              "second board inside the shop above the billing counter carried the CEAT logo alone. At the same "
              "premises on 28.11.2026, a rear room held approximately 60 worn casings and a buffing machine, and the "
              "counter staff stated that casings are \"re-treaded here itself\" and then \"CEAT marking is done on "
              "the side\" before sale. On 28.11.2026, the investigator purchased one retreaded tyre, size 215/75 "
              "R17.5, bearing CEAT markings on the sidewall, for INR 8,400/- against cash memo No. 2211 dated "
              "28.11.2026; the tyre showed a fresh tread over an old casing and a visible buffing line. With the "
              "test purchase of 28.11.2026, the staff issued a printed card headed \"CEAT WARRANTY CARD\", carrying "
              "the CEAT logo and the words \"3 year warranty as per CEAT policy\"; the Company has not issued, "
              "authorised or approved this card or any card in this form. On ceat-ludhiana.example, captured on "
              "29.11.2026, the website described the shop as \"the authorised CEAT dealer for Ludhiana\", carried "
              "the CEAT word mark and logo on every page, reproduced product descriptions and specification tables "
              "for 7 CEAT products identical word for word to www.ceat.com, reproduced 14 product photographs "
              "identical to the photographs on www.ceat.com, and stated \"CEAT warranty honoured here. 3 year "
              "warranty on all tyres including re-treads\" although the Company offers no warranty on any retreaded "
              "tyre."),
    cnd_stop=("holding out M/s Trident Tyre Mart or Mr. Harpreet Singh Sandhu as an authorised CEAT dealer, including "
              "on the shop fascia, shop boards, website ceat-ludhiana.example and any other physical or digital "
              "material\napplying CEAT markings to retreaded tyres or any non-CEAT goods\nselling, offering for sale "
              "or dealing in retreaded tyres bearing CEAT markings as CEAT goods\nissuing warranty cards headed "
              "\"CEAT WARRANTY CARD\" or otherwise carrying CEAT marks or representing CEAT warranty"),
    cnd_cease_by="7 (SEVEN) days", cnd_undertaking="15 (FIFTEEN) days",
    mode="BY SPEED POST", signatory_name="Meena Marar", signatory_desig="General Manager - Legal",
)

generic = dict(SIG,
    noticee_type="Individual / sole proprietor", noticee_name="Mr. R. Selvakumar", firm_name="M/s NILGIRI TYRE CENTRE",
    noticee_address="No. 214, Trichy Road, Singanallur, Coimbatore – 641005, Tamil Nadu", dealer_code="CEAT/S/CBE/0733",
    email="selvakumar@nilgirityre.example",
    gen_title="Notice for return of equipment and consignment stock",
    gen_subject=("Return of CEAT equipment and unsold consignment stock held by M/s NILGIRI TYRE CENTRE under "
                 "Equipment Loan Agreement dated 12.08.2023"),
    gen_facts="\n".join("(%s) %s" % (chr(97 + i), f) for i, f in enumerate([
        "CEAT LIMITED and M/s NILGIRI TYRE CENTRE, a proprietary concern of Mr. R. Selvakumar, executed the Equipment "
        "Loan Agreement at Coimbatore on 12.08.2023",
        "Under Clause 1.1, CEAT lent the equipment listed in the Schedule for use at the Dealer's premises solely in "
        "connection with the sale and servicing of the Company's products. Under Clause 1.2, the equipment is and "
        "shall at all times remain the sole and absolute property of CEAT and the Dealer holds the equipment as a "
        "bailee of CEAT. Under Clause 1.3, the Dealer shall not sell, pledge, hypothecate, let on hire, part with "
        "possession of, or create any encumbrance over the equipment, and shall not remove it from the premises "
        "without the Company's prior written consent",
        "Under Clause 4.1, goods supplied on consignment basis remain the Company's property until sold by the Dealer "
        "to a customer in the ordinary course, and the Dealer is required to render a monthly account of consignment "
        "stock sold and unsold",
        "The dealership ended on 30.09.2026 after the Dealer gave 90 days' notice on 02.07.2026 citing retirement. "
        "The Equipment Loan Agreement came to an end automatically with the dealership under Clause 6.1",
        "Under Clause 6.2, on the Agreement coming to an end, the Dealer was required, at its own cost, to return the "
        "equipment to CEAT at such place as the Company may direct, in good working order and condition, fair wear "
        "and tear excepted, within 30 days, together with all unsold consignment stock and a reconciled account "
        "thereof. Computed from the dealership end date of 30.09.2026, the return was due by 30.10.2026. As on the "
        "notice date 16.12.2026, the return is overdue by 47 days",
        "the Company's records state that no money is outstanding from the Dealer, the final invoice was settled on "
        "18.09.2026, and the security deposit was refunded in full on 12.10.2026. This notice is for return of the "
        "Company's property and is not a money recovery notice",
        "On physical verification by the Area Sales Manager on 27.11.2026, the following CEAT equipment was still "
        "lying at the premises: Wheel aligner, 3D camera type, asset code CL/EQ/2023/0447, serial no. WA-3307-K, "
        "book value 385000, in place and appears working; Wheel balancer, automatic, asset code CL/EQ/2023/0448, "
        "serial no. WB-1142-K, book value 120000, in place and appears working; Nitrogen tyre inflator, asset code "
        "CL/EQ/2023/0449, serial no. NI-0918-K, book value 46000, in place; Illuminated signage boards (2 nos.), "
        "asset code CL/EQ/2023/0450, serial no. SB-2231/2232, book value 29000, still mounted outside the shop. "
        "Total book value is 580000",
        "The unsold consignment stock of CEAT lying at the premises as on 30.11.2026 is: Passenger radial 28 nos, "
        "invoice value 294000; SUV radial 11 nos, invoice value 154000; Two wheeler 7 nos, invoice value 64000. "
        "Total quantity is 46 nos. and total invoice value is 512000. No sales have been reported since 30.09.2026 "
        "and no consignment account has been rendered since August 2026",
        "the Company's Area Sales Manager requested return of CEAT equipment and consignment stock by emails dated "
        "14.10.2026, 05.11.2026 and 27.11.2026. By email dated 27.11.2026, Mr. R. Selvakumar responded that he would "
        "attend to this after the season and that there was no manpower to move the machines"])),
    gen_demand="\n".join("(%s) %s" % (chr(97 + i), f) for i, f in enumerate([
        "hand over to CEAT the Wheel aligner, 3D camera type, asset code CL/EQ/2023/0447, serial no. WA-3307-K, book value 385000",
        "hand over to CEAT the Wheel balancer, automatic, asset code CL/EQ/2023/0448, serial no. WB-1142-K, book value 120000",
        "hand over to CEAT the Nitrogen tyre inflator, asset code CL/EQ/2023/0449, serial no. NI-0918-K, book value 46000",
        "hand over to CEAT the Illuminated signage boards (2 nos.), asset code CL/EQ/2023/0450, serial no. SB-2231/2232, book value 29000",
        "hand over to CEAT all unsold consignment stock lying at the premises: Passenger radial 28 nos, invoice value "
        "294000; SUV radial 11 nos, invoice value 154000; Two wheeler 7 nos, invoice value 64000; total 46 nos, "
        "invoice value 512000",
        "render a reconciled account of consignment stock sold and unsold from September 2026 up to the date of handover",
        "if any equipment is found damaged or missing at the time of handover, pay CEAT the written down book value of "
        "such damaged or missing equipment as recorded in the Company's books, without prejudice to the Company's right "
        "to recover possession of the equipment itself"])),
    gen_deadline="15 (FIFTEEN) days",
    gen_consequences=("If the above is not complied with within 15 days of receipt of this notice, CEAT will initiate "
                      "appropriate legal proceedings for recovery of possession of the equipment and consignment stock, "
                      "claim for the period during which the equipment and stock have continued to be retained after "
                      "the due date for return, claim the written down book value for any equipment found damaged or "
                      "missing, and initiate appropriate proceedings before the competent courts at Coimbatore"),
    stock_held=("Equipment on loan still lying at the premises: Wheel aligner, 3D camera type, asset code "
                "CL/EQ/2023/0447, serial no. WA-3307-K, book value 385000; Wheel balancer, automatic, asset code "
                "CL/EQ/2023/0448, serial no. WB-1142-K, book value 120000; Nitrogen tyre inflator, asset code "
                "CL/EQ/2023/0449, serial no. NI-0918-K, book value 46000; Illuminated signage boards (2 nos.), asset "
                "code CL/EQ/2023/0450, serial no. SB-2231/2232, book value 29000; total book value 580000. Unsold "
                "consignment stock lying at the premises: Passenger radial 28 nos., invoice value 294000; SUV radial "
                "11 nos., invoice value 154000; Two wheeler 7 nos., invoice value 64000; total 46 nos., invoice value "
                "512000."),
    stock_clause="1.2", jurisdiction="Coimbatore", mode="BY REGISTERED POST A.D. AND EMAIL",
    signatory_name="Meena Marar", signatory_desig="General Manager – Legal",
)

CASES = {
    "fm": ("fm", fm), "breach": ("breach", breach), "termination": ("termination", termination),
    "renewal": ("renewal", renewal), "s138": ("s138", s138), "recovery": ("recovery", recovery),
    "recovery_offer": ("recovery", recovery_offer), "consumer": ("consumer", consumer), "price": ("price", price),
    "cnd": ("cnd", cnd), "generic": ("generic", generic),
}

# The testers' quoted defects: none of these may appear once fixed.
BAD = {
    "fm": ["Order No has occurred", "on 12.12.2026, together", "the Buyer may", "CEAT Limited's", "Noticee No. 1",
           "(a) suspension of delivery timelines", "can be supplied from Nashik because the mould"],
    "breach": ["your obligations were as follows", "while in its possession", "lapsed on expiry",
               "That provision does not limit the present claim, because the Transporter",
               "and for that purpose to remedy the breach", "without prejudice to and reserving all rights",
               "CEAT Limited's", "jurisdiction of the courts at Mumbai"],
    "termination": ["or marginally beyond", "statement to be called for", "approx.", "days written notice",
                    "within the period stated above", "days of this notice (Clause", "with effect from 16.03.2027",
                    "jurisdiction of the courts at"],
    "renewal": ["does NOT", "the last date for it", "8420", "held by the Agent", "CEAT Limited's",
                "and shall cease", "more than 60 days"],
    "s138": ["has been a dealer with credit terms of 30 days from invoice date", "jurisdiction of the courts at"],
    "recovery": ["Non-exclusive dealership for sale", "1932 engaged", "12% per annum"],
    "recovery_offer": ["on or before 20.12.2026", "in full and final settlement of the aforesaid sum"],
    "consumer": ["No CEAT record provided", "internal note", "3341 lodged through", "165000", "3 Tyres",
                 "Goods once sold", "CEAT's inspection", "CEAT accepted", "CEAT disputes"],
    "price": ["however much", "can take effect", "composite Raw Material Index / raw-material", "Noticee No. 1",
              "(a) the base CRMI"],
    "cnd": ["entitled to the Company relies on", "learnt the following: At", "the investigator purchased",
            "General Manager - Legal", "\"CEAT AUTHORISED DEALER\""],
    "generic": ["recover possession of the equipment yourself", "Mr. R. Selvakumar responded that he would",
                "claim for the period", "appears working", "28 nos,", "CEAT LIMITED and"],
}

# Approved-template wording that must survive (the D list).
KEEP = {
    "s138": ["to our shock", "demonstrating your disregard for the consequences of non-payment", "15 (FIFTEEN) days",
             "quality and/or quantity"],
    "recovery": ["deals in the business of", "vigorous follow-ups", "@ 12% p.a.", "SR No.", "Said Materials",
                 "jurisdiction of the courts at Chennai", "Yours faithfully"],
    "consumer": ["Date: 16.12.2026", "Re: Your Notice", "Sub: Reply", "A) We are engaged", "authorized dealers",
                 "Notwithstanding and without prejudice", "Under such circumstances, notwithstanding the above",
                 "Yours faithfully"],
    "breach": ["remedy/cure", "Please note that a copy of this notice has been retained by us"],
    "cnd": ["Yours faithfully", "jurisdiction of the courts at Mumbai", "Section 29(1)", "Section 27(2)"],
    "termination": ["Yours faithfully"],
}
