# House Style, Letterhead, Signatory & Trusted Sources

## Letterhead (taken from CEAT's own sample notices — use exactly)
```
CEAT Limited
RPG House, 463 Dr. Annie Besant Road,
Worli, Mumbai – 400030, India
Tel: +91 22 24930621   |   CIN: L25100MH1958PLC011041
www.ceat.com
```
This letterhead is read from CEAT's own sample notices (the CIN L25100MH1958PLC011041
appears on them and matches CEAT Limited's public record). Use it exactly. Do NOT add
any tagline unless it appears on CEAT's official letterhead.

**When CEAT supplies their artwork**, it replaces the text block above with no code
change: drop `letterhead.docx` (their Word template — preferred) or `letterhead.png`
(the header strip) into `skill/assets/`. See `skill/assets/README.md`. The letterhead is
placed at the top of page 1. `www.ceat.com` sits on a line of its own, and directly
under it runs a solid black rule across the full text width — as in the approved
notice, a bottom paragraph border on the `www.ceat.com` line: single, colour 000000,
1.5 pt, 6 pt between the text and the line. There is no running title in the footer;
every page is numbered `Page n of m`. With CEAT's own Word template in place, its
letterhead, text style and page layout are used exactly.

**Font:** Times New Roman, 11 pt, set in the document defaults as well as the Normal
style, so the notice never opens in the reader's own default font.

**Sign-off:** as each type's approved template has it. "Yours faithfully," stands before
"For CEAT Limited" only where the type's template (below `## Template` in its reference
file) has it — today the recovery, consumer-reply, termination and cease-and-desist
notices. The cheque-bounce, breach, force majeure, price, renewal and generic notices go
straight to "For CEAT Limited".

Letterhead-width: 16 cm

A line at the foot of every page is optional. To add one, put a `## Page footer` heading
below with CEAT's standard foot-of-page line inside a fenced block — registered office,
CIN, contact. With no such heading there is no footer text, only the page number.

## Standard mode-of-sending line
`BY SPEED POST` or `THROUGH SPEED POST / EMAIL / WHATSAPP` (as instructed for the case).
Always capture this from the user rather than defaulting silently — many statutory
timelines run from the date of *service*, not the date of drafting, so the mode matters
beyond just the wording of this line.

## File naming
Name every delivered .docx `CEAT_<NoticeType>_<CounterpartyName>_<YYYYMMDD>.docx` (e.g.
`CEAT_Section138_Notice_Ramesh_Kumar_20260906.docx`). For a fill-in/specimen document
produced under the narrow exception in `SKILL.md` Step 5a, append `_FILL-IN` or
`_SPECIMEN` so it's never mistaken for a ready-to-send draft by filename alone.

## Signatory authority
Before inserting the signatory block below, confirm with the user that the named person
is currently authorised to sign a notice of this type — don't assume the default
signatory shown here is always the right one, particularly for higher-stakes notices
(Termination, Breach) where signing authority may sit with a specific role rather than
whoever is named in an old sample.

## "WITHOUT PREJUDICE"
Include immediately below the mode line on outbound demand notices, as in the samples.

## Noticee block
- **Individual/proprietor:** single addressee (name, then address).
- **Company:** number the noticees — Noticee No. 1 (the company), Noticee No. 2 & 3
  (directors) — and use joint-and-several language in the demand.

## Signatory block
```
For CEAT Limited

_________________
Meena Marar
General Manager – Legal
```
(Or the authorised signatory named for the case, e.g., "Sr. Manager". Confirm the correct
signatory and designation per notice.)

## Formatting conventions (observed in the samples)
- Amounts written in figures **and** words: `INR 74,271.88/- (Rupees Seventy Four
  Thousand Two Hundred Seventy Two Only)`.
- Dates in `DD.MM.YYYY`.
- Numbered paragraphs for the body.
- Demand period spelled out: `15 (FIFTEEN) days`, `10 days`.
- A deadline is a number and a unit only (`15 (FIFTEEN) days`, `48 (FORTY-EIGHT) hours`);
  the notice supplies "within … from the date of receipt of this notice" itself. Never
  `day(s)`: a count is known.
- One number format throughout: every sum as `INR x,xx,xxx/-`, vehicle registrations in
  capitals.
- Every paragraph a complete sentence; a summary agrees with what it summarises.
- Interest claimed is worked out: the working shown and the amount stated as at the notice date.
- An item left out of a claim (e.g. a cheque out of time) is said to be left out, with the
  reason, and the rights that survive are reserved.
- No criminal section (BNS 316(2)/318(4)) unless the pleaded facts show a dishonest
  intention from the start.
- No self-help: "take back possession" is said as "initiate appropriate legal proceedings
  for recovery of possession".
- A status is checked before it is printed: no dealer code for a dealership that has ended.
- Goods that remain the Company's (consignment stock, equipment on loan) are stated as its
  property, with the quantity and value, and the holder has no lien over them.
- Before any money demand, any provision that caps, limits, excludes or time-bars it is
  stated and dealt with.

## Trusted legal sources (whitelist — for verifying a provision when needed)
Use ONLY these to check a statute/section/notification. Never rely on open-internet
search for legal content, and never state a provision that cannot be traced to one of
these (or to an approved template). If a source is not accessible, flag `⚠` rather than
guessing.

**Official (primary):**
- India Code — indiacode.nic.in (central & state bare Acts, with amendments)
- eGazette — egazette.gov.in (official notifications)
- Ministry of Corporate Affairs — mca.gov.in
- Ministry of Consumer Affairs — consumeraffairs.nic.in; NCDRC — ncdrc.nic.in

**Case law (interpretation):**
- Supreme Court — sci.gov.in; eCourts — ecourts.gov.in
- Indian Kanoon — indiankanoon.org (reference only; verify anything critical)

**Paid databases (CEAT-subscribed / professional):**
- Manupatra (login-based — CEAT's stated source of truth), SCC Online, LexisNexis India

CEAT's legal team should confirm and finalise this list; they may standardise on specific
sources (Manupatra was named as their primary in the scope discussion).

## Accuracy note
The legal wording and statutory references in the templates were taken from CEAT's own
notices and must be validated and approved by CEAT's legal team before production use.
This skill reproduces approved wording and enforces the checklists; it does not certify
the law and does not replace lawyer review.
