# UI Changelog – Version 9.0

## Simplified Navigation
- मुख्य मेन्यू आता Dashboard, Automatic Excel Sync, Geo-tagging, Payment & Fund Monitoring, Data Downloads, Officer PDF Reports आणि Citizen Status Lookup इतकाच आहे.
- Photo Gallery & Upload UI काढला.
- Payment Monitoring आणि BLC Fund & DPR Finance एकाच Financial Monitoring page वर एकत्र केले.
- DPR Monitoring, Beneficiary Search, Single Beneficiary Master व Reports & Audit या स्वतंत्र स्क्रीन काढल्या.
- जुने header chip links काढले.
- “Integrated Monitoring Portal” शीर्षक काढून साधे “PMAY 2.0 / NMRDA • NAGPUR” header ठेवले.

## On-demand Downloads
- मोठ्या Master / Application / DPR-Village / Geo-tagging tables चे screen rendering बंद.
- Streamlit deferred `download_button` callable वापरून डेटा फक्त download क्लिक केल्यावर query व Excel generation.
- Default downloads मध्ये Aadhaar आणि Mobile masked.
- Deferred download support साठी `streamlit>=1.57,<2` आवश्यक.

## Financial Workspace
- CPSMS payment details आणि DPR fund requirement / receipt / expenditure एकाच मेन्यूत उपलब्ध.
- Manual cumulative fund receipt ₹35.91 Cr आणि daily ledger सुविधा कायम.

## Preserved Features
- English / मराठी language switch.
- Automatic Excel import आणि Duplicate-safe update.
- Geo-tagging progress.
- A4 Landscape Officer PDF Reports.
- Citizen Status Lookup.
- विद्यमान SQLite database व encryption key जसाच्या तसा ठेवले.


## Version 9.1 – Website dashboard PDF layout alignment

- Main website Dashboard now renders the same Executive Dashboard HTML template as Officer PDF Reports.
- Matching layout: navy title banner, five KPI cards, two-column Application Status / Geo-tagging sections, DPR beneficiary progress table, combined financial/fund cards and category payment table.
- Removed the preview toolbar from the website overview so the report content itself is the page; print controls remain in Officer PDF Reports.
- Removed Operational Notes and Latest Excel Imports from the main Dashboard.
- Kept all other simplified navigation and on-demand data download behavior intact.


## Version 9.2 – Officially supplied logos and dashboard refinements
- Added user-supplied NMRDA logo and PMAY 2.0 logo to the Executive Dashboard and Officer PDF header. Both images are embedded in the HTML as data URIs for reliable offline and print rendering.
- Removed the compact “DPR निहाय लाभार्थी प्रगती” table from the main Executive Dashboard. Detailed DPR data remains in the separate DPR-wise Progress report.
- Improved screen dashboard width, logo alignment, KPI card size, section title bars, spacing, progress bar thickness and financial cards.
- Adopted a stronger NMRDA Nagpur civic theme: navy blue, saffron/orange accents, clean white surfaces and green progress indicators.
- Updated visible footer version to 9.2.


## Version 9.3 – Section ordering and content cleanup
- Executive dashboard sections are stacked vertically in the requested order: Application Status, Geo-tagging & Construction Stage, Financial / Installment Status.
- Application status indicators use five equal-width responsive cards; Geo-tagging stages use four progress cards.
- Removed the “Unique applications / स्वतंत्र अर्ज” Geo-tagging mini-KPI (298). The total Geo-tag record count remains.
- Removed the category-wise PAY confirmation disclaimer from the executive report.
- Removed the imported-Excel footer disclaimer.
- Removed Prepared by / Reviewed by / Approved by signature placeholders.
- Website Overview and Officer PDF continue to use the same report-builder template.


## Version 9.4 – मोठा Dashboard Layout
- स्क्रीनशॉट संदर्भानुसार 2-column desktop layout.
- शीर्षस्थानी 5 मोठे KPI cards.
- डावीकडे अर्ज स्थिती व खाली Geo-tagging / बांधकाम टप्पे.
- उजवीकडे आर्थिक / हप्ता स्थिती आणि प्रवर्गनिहाय Payment table.
- लोगो, मोठे section headers आणि अधिक वाचनीय प्रगती पट्टे.
- 1600×830 screen आणि एक-पान A4 Landscape PDF render तपासले.


## Version 9.5 Final – Import integrity and source reconciliation
- Duplicate identical payloads are skipped even when filenames differ.
- Conflicting snapshots of the same status / source register are blocked before import.
- Status membership is replaced only after a complete, error-free snapshot; failed snapshots roll back.
- Beneficiary DPR mapping is resolved from Annexure ID.
- Application-level geo-tag register is displayed separately from construction-stage geo events.
- Legacy stage-event duplicates are merged, then natural-key uniqueness is enforced.
- Payment Sheet row corrections use stable source-row identity; missing rows are pruned only after a clean full snapshot.
- Project Summary, Annexure Generated and Special Focus Group files are retained as separate reconciliation-source snapshots.
- XLSX export uses OpenPyXL; the backup script now includes the PII key.


## Taluka-wise Progress dashboard (15-12-2026)

- Added a dedicated **Taluka-wise Progress** menu option and quick actions on the overview dashboard.
- Added individual taluka cards; selecting a card opens a detailed popup with application status, category/gender, DPR, village, geo-tag, construction-stage and payment-register summaries.
- Added a comparison popup with selectable talukas, tabs for Applications/DPR, Demographics, Geo-tagging and Payments/Finance, progress charts and Excel export.
- Added taluka spelling normalization for known variants while keeping the source database unchanged.
- Added an explicit Not Mapped section; no automatic taluka guesses are made from free-text addresses.
- Taluka payment comparison separates Payment Sheet listed amounts, CPSMS status-source amounts and application-linked ledger transactions.
- Added `taluka_analytics.py`, unit tests and taluka-to-source reconciliation checks in `verify_installation.py`.

## Taluka-wise progress dashboard

- Added a dedicated Taluka-wise Progress option in the sidebar and quick access from the overview.
- Each taluka card opens a detailed popup with application status, category, gender, special-focus group, DPR, village, application geo-tag, construction-stage, Payment Sheet, CPSMS and linked-ledger views.
- Added a taluka comparison popup with selectable talukas, four comparison tabs and a full Excel comparison export.
- Taluka spellings are normalized for reporting only. Not Mapped remains a separate group; the system does not guess taluka from free-text addresses.
- Application-level Payment Sheet fallback is allowed only for an exact `MATCHED_TO_MASTER` identity link and one unambiguous source taluka.
- Added reconciliation checks against application, DPR, application geo-tag, construction-stage, Payment Sheet and CPSMS source tables.


## 15 December 2026 – Simplified to daily GPS Excel update

मागील optional GIS boundary, Address/PIN आणि OpenStreetMap user workflows काढले आहेत. स्वतंत्र GPS mapping page देखील काढून daily GPS Excel uploader हा **Taluka-wise Progress** पानाच्या सर्वात वरच्या **Taluka & Village Data Update** panel मध्ये embedded केला आहे. त्याच panel मध्ये one-time DPR 1–6 baseline आहे. Dashboard counts फक्त current resolved `Verified` अर्जांचे आहेत; Rejected, Withdrawn, Pending व Not Verified अर्ज वगळले आहेत. Daily GPS coordinate ला NMRDA 691 master match आवश्यक आहे; Applications किंवा Beneficiary Master मधील वेगळी जुनी location explicit approval शिवाय overwrite होत नाही. जुनी values audit मध्ये जतन होतात.
