# PMAY 2.0 | NMRDA Nagpur – Simplified Dashboard (Version 9.5.3 Windows SQLite Cleanup Update)

ही Windows, macOS आणि Linux संगणकांवर local website म्हणून चालवता येणारी PMAY BLC 2.0 Dashboard आवृत्ती आहे. Windows साठी one-click Python setup आणि सर्व प्रमुख desktop OS साठी Docker पर्याय दिला आहे. Interface मधील अनावश्यक मेन्यू काढून मुख्य कामासाठी आवश्यक विभागच ठेवले आहेत. English / मराठी भाषा निवड उपलब्ध आहे. Theme NMRDA Nagpur साठी navy, saffron आणि civic green रंगसंगतीवर आधारित आहे. तुम्ही दिलेले NMRDA आणि PMAY 2.0 लोगो वेबसाइट Dashboard व Officer PDF मध्ये स्थानिक image assets म्हणून समाविष्ट आहेत.

## 0. Version 9.5 Final – अंतिम दुरुस्त्या

ही आवृत्ती approved v9.5 large-layout base कायम ठेवते. Dashboard चे मुख्य layout / navigation बदललेले नाहीत. Import आणि data reconciliation मधील खालील दुरुस्त्या समाविष्ट आहेत:

- एकाच payload च्या वेगवेगळ्या नावांतील Excel प्रती एकदाच आयात होतात.
- एकाच source register च्या अनेक वेगवेगळ्या snapshots एकत्र निवडल्यास आयात थांबते; विशेषतः Pending च्या परस्पर-विरोधी आवृत्त्यांमुळे चुकीचे status overwrite होणार नाही.
- प्रत्येक Status register यशस्वीपणे आयात झाल्यावर त्याच register चे जुने membership flags नवीन snapshot ने replace होतात. त्रुटी / unkeyed rows असल्यास संपूर्ण snapshot rollback होतो.
- Annexure ID वरून DPR 1–8 mapping होते.
- Application-level Geo-tagged list आणि construction-stage Geo-tag events स्वतंत्र ठेवले आहेत.
- जुने duplicate Geo-stage events migration वेळी merge होतात आणि natural-key uniqueness लागू होते.
- Payment Sheet मधील बदललेली S.No. row जुन्या row ला update करते; blank झालेली amount values clear होतात; पूर्ण snapshot मधून काढलेल्या rows काढल्या जातात. पुनर्वापरलेला CPSMS code वेगळ्या S.No. rows म्हणून सुरक्षित राहतो.
- Project Summary, Annexure Generated आणि Special Focus Group हे स्वतंत्र aggregate source snapshots म्हणून जतन होतात; ते beneficiary किंवा payment transactions मध्ये मिसळत नाहीत.
- XLSX export `openpyxl` वापरते; `xlsxwriter` आवश्यक नाही.
- Database backup मध्ये SQLite backup API आणि `pmay_pii.key` दोन्ही समाविष्ट आहेत.

v9.5.1 Windows Error 206 path fix व release notes: `RELEASE_NOTES_v9_5_1.md`. सविस्तर install सूचना: `INSTALL_FINAL_MR.md`. 14-12-2026 स्रोत-पडताळणी: `FINAL_DATA_RECONCILIATION_14_12_2026.md`.

## 1. मुख्य मेन्यू

1. **Dashboard** – अर्जस्थिती, लाभार्थी संख्या, Geo-tagging आणि एकत्रित निधी स्थिती.
2. **Automatic Excel Sync** – PMAY अधिकृत पोर्टलवरून डाउनलोड केलेल्या Excel फाइल्स अपलोड करून Duplicate-safe Insert / Update.
3. **Geo-tagging** – बांधकाम टप्पा आणि जिओ-टॅग प्रगती.
4. **Payment & Fund Monitoring** – CPSMS Payment reports, Process Completed / Rejected / Returned / No Status, DPR निहाय अंदाजित निधी आवश्यकता, शासनाकडून प्राप्त निधी, खर्च, सूचक शिल्लक, manual receipt व daily ledger.
5. **Data Downloads** – मोठे Master / Application / DPR-Village / Geo-tagging Excel फक्त संबंधित Download बटण दाबल्यावर तयार होतात. मोठा Master table स्क्रीनवर उघडत नाही.
6. **Officer PDF Reports** – अधिकारी सादरीकरणासाठी A4 Landscape PDF / Print.
7. **Citizen Status Lookup** – Application Number किंवा Registered Mobile Number किंवा Applicant Name यापैकी कोणत्याही एका पर्यायाने अर्ज शोध.

## 2. काढलेले / लपवलेले विभाग

- Photo Gallery & Upload विभाग UI मधून काढला आहे.
- Payment Monitoring आणि BLC Fund & DPR Finance हे एकत्र करून एकच **Payment & Fund Monitoring** विभाग केला आहे.
- DPR Monitoring, Beneficiary Search, Single Beneficiary Master आणि Reports & Audit यांची स्वतंत्र स्क्रीन काढली आहे.
- DPR / Beneficiary / Master माहितीची गरज असल्यास ती **Data Downloads** मधील बटणावर क्लिक केल्यावरच डेटाबेसमधून गोळा करून Excel तयार होते.
- Header मधील जुने chip links आणि “Integrated Monitoring Portal” शीर्षक काढले आहे. Header वर आता PMAY 2.0 आणि NMRDA • NAGPUR दिसते.

## 3. Data Downloads – On-demand Generation आणि Officer Full PII

`Data Downloads` उघडल्यावर मोठ्या Master किंवा Application याद्या वाचल्या जात नाहीत. डाउनलोड बटण क्लिक झाल्यावरच डेटा क्वेरी करून फाइल तयार होते.

- **Single Beneficiary Master Excel** – Application, DPR, Category, Mobile (masked), Aadhaar last-four (masked), location, status, geo/payment summary, CPSMS linkage व source-file माहिती.
- **Application Status Register** – Received / Verified / Pending / Rejected / Withdrawn स्थिती.
- **DPR & Village Consolidated Excel** – DPR, Taluka, Village आणि लाभार्थी स्थिती सारांश.
- **Geo-tagging Register** – अर्ज, DPR, बांधकाम टप्पा, flag, दिनांक व उपलब्ध coordinates.

**अधिकृत अधिकारी Full Mobile + Aadhaar पाहू / डाउनलोड करू शकतात.** `Authorized Officer Access – Full Mobile & Aadhaar` expander मध्ये configured password ने unlock केल्यानंतर Citizen Status Lookup वर निवडलेल्या अर्जाचा उपलब्ध पूर्ण Mobile/Aadhaar दिसतो; Data Downloads मध्ये स्वतंत्र Full Mobile + Aadhaar Master export आणि Payment & Fund Monitoring मध्ये exact identity match झालेल्या Payment Sheet rows साठी पूर्ण Mobile/Aadhaar view व export उपलब्ध होतो. हा access 15 मिनिटांनी lock होतो. Payment Sheet मध्ये identity mismatch असलेल्या rows साठी PII जोडले जात नाही. Password setup, स्रोत मर्यादा आणि सुरक्षित वापरासाठी `INSTALL_FINAL_MR.md` पहा.

Citizen / सामान्य view तसेच सामान्य Master export default masked राहतात. Financial Monitoring मधील payment upload देखील मुख्य Excel Auto Import प्रमाणे multi-file preflight, duplicate-content detection आणि snapshot selection वापरतो; import निकाल screen वर दिसत राहतो. Full PII log मध्ये access event नोंदवला जातो; प्रत्यक्ष Mobile / Aadhaar value log मध्ये जात नाही. हा local prototype public/shared network वर deploy करू नये.

## 4. Payment & Fund Monitoring

- तीन category-wise PAY फाइल्स अधिकाऱ्यांच्या पुष्टीवरून Process Completed list म्हणून दाखवतात.
- Explicit REJECTED / RETURNED व blank-status नोंदी स्वतंत्र राहतात.
- DPR मंजूर लाभार्थी संख्या × configurable ₹2,50,000 प्रति लाभार्थी या नियोजन गृहीतकानुसार अंदाजित निधी आवश्यकता.
- तुमच्या पुष्टीवरून ₹35.91 कोटींची cumulative opening receipt `MANUAL-CUMULATIVE-RECEIPT` या एकाच नोंदीत आहे. एकत्रित प्राप्त निधी वाढल्यास तीच नोंद Update करावी; cumulative total पुन्हा नव्या receipt म्हणून जोडू नये.
- त्यानंतरची incremental receipt किंवा beneficiary disbursement वेगळ्या transaction म्हणून नोंदवता येते.
- CPSMS PAY याद्यांमध्ये Application Number / DPR / Payment Date / UTR नसल्यास त्यांचे DPR-wise / day-wise वाटप गृहीत धरले जात नाही.
- ₹3.20 कोटी Process Completed list ही bank-credit / UTR-confirmed payment असल्याचा स्वतंत्र पुरावा नाही. Dashboard मध्ये ती यादीची प्रक्रिया-पूर्ण रक्कम म्हणून दाखवली जाते.
- उपलब्ध शिल्लक ही सूचक गणना आहे; अधिकृत bank statement reconciliation नंतरच प्रमाणित शिल्लक निश्चित करावी.

## 5. Automatic Excel Sync

1. Sidebar मधून **Automatic Excel Sync** निवडा.
2. PMAY source `.xls`, `.xlsx` किंवा `.csv` files निवडा. HTML-exported `.xls`, tab-delimited `.xls` आणि native Excel `.xls` समर्थित आहेत.
3. समान content ची file duplicate म्हणून skip होते. एकाच register च्या अनेक snapshots आढळल्यास त्या register साठी एकच official file निवडा; इतर valid files import होतात.
4. **Import selected files** दाबा. प्रत्येक file चा inserted / updated / skipped / error result आणि Notes तपासा.
5. Batch संपल्यावर cross-register reconciliation एकदाच होते. Error किंवा Application Number नसलेल्या row मुळे status snapshot अपूर्ण apply होत नाही; जुना snapshot सुरक्षित राहतो.
6. DPR mapping `Annexure ID` वरून होते. Application-level Geo-tag list आणि Construction-stage Geo events स्वतंत्र राहतात.
7. Payment Sheet पूर्ण S.No. snapshot म्हणून update होते; blank amount जुन्या amount ला clear करते.
8. Aadhaar / Mobile profile Excel साठी common `Application Number` असणे आवश्यक. चुकीच्या / अपूर्ण personal ID वरून beneficiary link गृहीत धरला जात नाही.

## 6. Officer PDF Reports

1. **Officer PDF Reports** निवडा.
2. Executive Dashboard, DPR-wise Progress, Geo-tagging Progress, Payment & Fund Status किंवा Fund Requirement & Expenditure निवडा.
3. आवश्यक असल्यास DPR filter निवडा आणि Generate / Refresh Report Preview क्लिक करा.
4. Preview मधील Print / Save as PDF वापरा.

Chrome / Edge Print Settings:
- Destination: Save as PDF
- Paper: A4
- Layout: Landscape
- Scale: Default / 100%
- Margins: Default
- Background graphics: ON
- Headers and footers: OFF

Executive Dashboard एकाच A4 Landscape पानासाठी तयार आहे. इतर तपशीलवार अहवालांमध्ये डेटाच्या प्रमाणानुसार एकापेक्षा अधिक पाने लागू शकतात.

## 7. Citizen Status Lookup

नागरिक खालीलपैकी कोणत्याही एका पर्यायाने शोध घेऊ शकतात:
- Application Number – exact match.
- Registered Mobile Number – 10 digit match.
- Applicant Name – किमान 3 अक्षरांचा partial match.

एकापेक्षा जास्त अर्ज जुळल्यास योग्य अर्ज निवडता येतो. सामान्य Citizen mode मध्ये Mobile / Aadhaar masked असतात. अधिकृत अधिकारी password unlock केल्यावर 15 मिनिटांसाठी full Mobile आणि उपलब्ध Full Aadhaar पाहू शकतात. `INSTALL_FINAL_MR.md` मध्ये password configure करण्याची पद्धत आहे. Internet/public deployment पूर्वी OTP / approved authentication, role access, CAPTCHA, rate limiting, HTTPS, privacy policy आणि अधिकृत IT/security approval आवश्यक आहे.

## 8. Windows / macOS / Linux Installation

सर्वात सोपी पद्धत व Docker पद्धत यांचे step-by-step मार्गदर्शन `RUN_ON_ANY_COMPUTER_MR.md` आणि `INSTALL_FINAL_MR.md` मध्ये आहे.

- Windows: `run_windows.bat` – Python auto-setup, venv, pinned packages, diagnostics, tests आणि dashboard एका click मध्ये.
- Windows/macOS/Linux: Docker installed असल्यास `start_docker_windows.bat` किंवा `./start_docker_mac_linux.sh` – host Python नको.
- macOS/Linux local Python: `./run_local_mac_linux.sh`.

सध्याच्या Mobile / Aadhaar आणि import तपासणीसाठी `OFFICER_PII_IMPORT_VERIFICATION_15_12_2026.md` पहा.

## 9. Database, Backup व Security

- SQLite Database: `data/pmay_integrated.db`
- Aadhaar encryption key: `data/security/pmay_pii.key`
- Database आणि key यांचा सुरक्षित backup एकत्र ठेवा. Key हरवल्यास encrypted Aadhaar पुन्हा उघडता येणार नाही.
- `backup_database.bat` चालवल्यास PMAY SQLite database, `pmay_pii.key`, Taluka/Village beneficiary source sidecar आणि उपलब्ध Geo photographs एकाच consistent ZIP मध्ये येतात. ही ZIP मर्यादित अधिकृत प्रवेशात ठेवा.
- `run_all_tests.bat` संपूर्ण unit tests व structural installation verification चालवते.
- v9.0 ZIP मध्ये v8.1 मधील database snapshot कायम ठेवले आहे. आधीच्या संगणकावर नवीन local entries असतील तर जुन्या database ची backup घेऊन योग्य ती data migration / replacement करा; database overwrite करण्यापूर्वी backup अनिवार्य.
- हा local prototype आहे; NMRDA च्या अधिकृत वेबसाइटवर live / deployed नाही.

## 10. Current preloaded data snapshot

| Data | Rows |
|---|---:|
| Unique Application records | 8,699 |
| Beneficiary / DPR records | 5,893 |
| Application-level Geo-tag records | 6,295 |
| Geo-tag construction-stage events | 934 |
| CPSMS Payment-source rows | 2,318 |
| Single Master profiles (background database) | 9,407 |
| Manual cumulative receipt | ₹35.91 Cr |

Master count is not the number of unique applications: CPSMS profiles that cannot yet be safely mapped remain separate review profiles. The Master Excel is generated only when the download is requested.

---

**Version 9.0 – Simplified Interface & On-demand Downloads**
- Reduced navigation to Dashboard, Automatic Excel Sync, Geo-tagging, Payment & Fund Monitoring, Data Downloads, Officer PDF Reports and Citizen Status Lookup.
- Combined Payment Monitoring and BLC Fund / DPR Finance into one page.
- Removed Photo Gallery, standalone DPR Monitoring, Beneficiary Search, Single Beneficiary Master display page and Reports & Audit page.
- Removed old header chips and the phrase “Integrated Monitoring Portal”.
- Added on-demand, deferred Excel generation for Single Master, Application Status, DPR & Village and Geo-tagging downloads.
- सामान्य download मध्ये Aadhaar / mobile masked; officer password unlock केल्यावर स्वतंत्र Full Mobile + Aadhaar Master export उपलब्ध.


## 11. वेबसाइट Dashboard आणि Officer PDF चे समान Layout (v9.1)

- मुख्य Dashboard आता `report_builder.py` मधील त्याच Executive Dashboard template वर आधारित आहे जो Officer PDF तयार करतो.
- त्यामुळे Website आणि A4 Landscape PDF मध्ये एकसारखे शीर्षक, NMRDA व PMAY लोगो, KPI कार्ड्स, अर्ज स्थिती progress bars, Geo-tagging टप्पे, Financial/Fund स्थिती आणि प्रवर्गनिहाय Payment सारांश दिसतात. Executive Dashboard मध्ये DPR निहाय लाभार्थी प्रगती तक्ता दाखवलेला नाही.
- Website Dashboard वर PDF preview toolbar दाखवला जात नाही; स्क्रीनवर थेट स्वच्छ Dashboard दिसतो. Print / Save PDF पर्याय `Officer PDF Reports` विभागात कायम आहे.
- `Operational Notes` आणि `Latest Excel Imports` विभाग मुख्य Dashboard वरून काढले आहेत.
- Single Beneficiary Master मोठ्या स्वरूपात स्क्रीनवर आपोआप लोड होत नाही; फक्त Data Downloads मधील बटण क्लिक केल्यावरच तयार होतो.
- Website dashboard HTML frame साठी 960px प्रारंभिक उंची व scrolling enabled आहे; लहान स्क्रीनवर संपूर्ण अहवाल पाहता येतो.

## 12. Version 9.2 – NMRDA आणि PMAY लोगो / Dashboard Layout

- NMRDA आणि PMAY 2.0 चे user-supplied logos `assets/` मध्ये समाविष्ट आहेत.
- Report builder logos base64 data URI म्हणून embed करतो; त्यामुळे Streamlit iframe, offline HTML आणि Print/PDF मध्ये images तुटत नाहीत.
- Executive Dashboard मधून “DPR निहाय लाभार्थी प्रगती” compact table काढला आहे. DPR-wise Progress हा स्वतंत्र Officer PDF report कायम आहे.
- Screen layout अधिक रुंद, मोठे KPI cards, वाचनीय section bars, progress bars आणि Nagpur navy / saffron theme मध्ये सुधारित.
- Executive Dashboard Chromium screen render आणि A4 Landscape PDF render तपासले; PDF एकाच पानात आहे.

## 13. Website Preview आणि PDF Sample

`sample_reports/PMAY_NMRDA_Website_Dashboard_Preview.html` हा मुख्य Dashboard चा offline preview आहे. `sample_reports/PMAY_NMRDA_Website_Dashboard_Preview.png` हा screenshot आहे. `sample_reports/PMAY_NMRDA_Website_Dashboard_OnePage.pdf` हे त्याच data/layout वरील एक-पान A4 Landscape PDF आहे.


## 14. Version 9.3 – Stacked Dashboard Layout आणि अनावश्यक मजकूर काढला

मुख्य Website Dashboard आणि Officer PDF दोन्ही `report_builder.py` मधील एकाच template वर आधारित आहेत. आता दोन्ही ठिकाणी विभागांचा क्रम पुढीलप्रमाणे आहे:

1. **अर्ज स्थिती** – प्राप्त, पडताळणी पूर्ण, प्रलंबित, नामंजूर आणि मागे घेतलेले अर्ज.
2. **जिओ-टॅगिंग व बांधकाम टप्पा** – एकूण Geo-tag नोंदी आणि प्रत्येक बांधकाम टप्प्याची रंगीत प्रगती. स्वतंत्र अर्जांची 298 ही संख्या या विभागातून काढली आहे.
3. **आर्थिक / हप्ता स्थिती** – DPR निधी आवश्यकता, शासन निधी प्राप्त, प्रक्रिया पूर्ण पेमेंट यादी, सूचक शिल्लक, नामंजूर/परत आणि स्थिती नसलेल्या नोंदी; त्याखाली प्रवर्गनिहाय सारांश.

मुख्य Executive Dashboard व त्याच्याशी जुळणाऱ्या Officer PDF मधून पुढील मजकूर / घटक काढले आहेत:
- Geo-tagging मधील “स्वतंत्र अर्ज: 298”
- “अधिकाऱ्यांच्या पुष्टीवरून प्रवर्गनिहाय PAY फाइल्स...” हा दीर्घ स्पष्टीकरण मजकूर
- “स्थानिकरीत्या आयात केलेल्या PMAY Excel नोंदींवर आधारित...” हा footer disclaimer
- “तयार करणारे”, “तपासणी करणारे”, “मान्यता देणारे” ही signature placeholders

A4 Landscape PDF साठी प्रिंट CSS मध्येही तोच vertical sequence आणि compact status/stage cards वापरले आहेत.


## 15. Version 9.4 – Large Desktop Dashboard / Reference Layout

- मुख्य Dashboard आता 1600px desktop viewport साठी अधिक रुंद आणि मोठ्या प्रमाणात मांडलेला आहे; content container ची कमाल रुंदी 1880px आहे.
- वर NMRDA व PMAY 2.0 लोगो असलेला मोठा Navy header आणि त्याखाली 5 मोठे KPI cards आहेत.
- KPI cards खाली दोन-column layout: डावीकडे अर्ज स्थिती आणि त्याखाली Geo-tagging / बांधकाम टप्पे; उजवीकडे आर्थिक / हप्ता स्थिती, सहा financial cards आणि category-wise payment table.
- Status आणि Geo-tag progress bars एका ओळीत label, progress bar, count आणि percentage दाखवतात.
- 1600×830 Chromium screen render मध्ये पूर्ण Dashboard सुमारे 816px उंचीत बसतो; अतिरिक्‍त काळे blocks किंवा clipped finance panels नाहीत.
- त्याच Executive Dashboard template मधून A4 Landscape PDF तयार होतो; Chromium print render एकाच पानात तपासला आहे.
- लहान स्क्रीनवर columns आपोआप एकाखाली एक येतात.
- Database आणि preloaded application / beneficiary / payment / fund records बदललेले नाहीत.


## तालुकानिहाय प्रगती डॅशबोर्ड

डाव्या मेनूमधील **Taluka-wise Progress** उघडा. प्रत्येक तालुका कार्डवरील **Open full details** क्लिक केल्यावर अर्ज स्थिती, DPR लाभार्थी, प्रवर्ग/लिंग, गाव, जिओ-टॅग, बांधकामाचे चार टप्पे आणि Payment Sheet/CPSMS स्रोत स्थितीचे तपशील popup मध्ये दिसतील. **Compare Talukas** मधून निवडलेल्या सर्व तालुक्यांची बाजूबाजूने तुलना व Excel डाउनलोड करता येईल. पूर्ण पद्धत व डेटा मर्यादा `TALUKA_DASHBOARD_GUIDE_MR.md` मध्ये दिल्या आहेत.


## रोजचे GPS Excel Taluka / Village Update

Taluka/Village साठी एकच नियंत्रण पॅनल **Taluka-wise Progress** पानाच्या सर्वात वर आहे. येथे रोजची GPS Village `.xlsx` फाइल अपलोड करा; एकदाचा DPR 1–6 baseline याच पॅनलमध्ये उपलब्ध आहे. Progress, Taluka/Village count व coverage मध्ये फक्त current status `Verified` असलेले अर्ज समाविष्ट होतात. Rejected, Withdrawn, Pending आणि Not Verified अर्ज वगळले जातात. Existing Application/Beneficiary Master location conflict असल्यास explicit approval शिवाय overwrite होत नाही; सर्व बदल audit होतात. मार्गदर्शक: `TALUKA_DASHBOARD_GUIDE_MR.md` आणि `DAILY_GPS_TALUKA_UPDATE_MR.md`.


## Taluka-wise / Village-wise Beneficiary Count

**Taluka-wise Progress** पानावर GPS Taluka mapping पासून स्वतंत्र असा **Taluka-wise / Village-wise Beneficiary Register** उपलब्ध आहे. सध्या 15 supplied Excel files मधील 1,737 source rows, 1,186 unique Application Numbers आणि 1,182 usable Taluka/Village pairs या sidecar register मध्ये seed केले आहेत. पुढील Taluka files त्याच पानावरील uploader मधून एकत्र अपलोड करून जोडता येतात. समान Application Number एकदाच मोजला जातो; Taluka/Village conflict Review मध्ये जातो. प्रत्येक refresh वेळी सध्याचा PMAY status पुन्हा तपासला जातो व फक्त Verified अर्ज मोजले जातात. या register मुळे Applications मधील GPS Taluka/Village assignment बदलत नाही. तपशीलासाठी `TALUKA_DASHBOARD_GUIDE_MR.md` आणि `TALUKA_VILLAGE_BENEFICIARY_REGISTER_SUMMARY.md` पहा.


## Version 9.5.2 – Verification, DPR, Geo-tagging & Payment Workflow

- `Taluka-wise Progress` आणि `Geo-tagging Monitoring` मध्ये आता Verified अर्जांसाठी स्वतंत्र follow-up queues आहेत: Pending for Geotagging, Verified but Not in DPR, Geo-tagged but Not in DPR, Pending Construction Stage Geo-tagging आणि Pending Payment & Process.
- Application Geo-tag Excel अचूक Application Number वर जुळवला जातो. Valid Latitude/Longitude व `coordinate_status=VALID` असल्यास Citizen Status मध्ये geo-tag नोंद दिसते. फक्त geo-tag upload झाल्याने application `beneficiary_dpr` मध्ये आपोआप जोडला जात नाही.
- Citizen Status Lookup मध्ये PMAY Citizen Status सोबत DPR Status, Application Geo-tagging, Construction Stage Geo-tagging, Payment & Process आणि Next Action दिसते. मूळ Citizen Status बदलत नाही.
- Construction-stage geo-tag event मिळाल्यानंतर payment row / CPSMS application mapping उपलब्ध नसेल तर अर्ज `Pending for Payment & Process` मध्ये दिसतो. पेमेंट-शीटमधील रक्कम एकटी payment proof मानली जात नाही; Process Completed List ला bank-credit confirmation समजले जात नाही.
- Application workflow register Excel Download Centre मधून डाउनलोड करता येतो. त्यात Mobile / Aadhaar columns नाहीत.
- `workflow_status.py` read-only derived status तयार करतो; DB schema किंवा existing production rows बदलत नाही.

## v9.5.3 Windows SQLite cleanup fix

The workflow dashboard now explicitly closes its SQLite read connection. This fixes the Windows `WinError 32` temporary database cleanup error reported by the v9.5.2 test run. Run `run_all_tests.bat` after extracting the new release.


## वैयक्तिक NOC Tracking (v9.5.3 Update)

डाव्या मेनूमधील **NOC Tracking** मध्ये प्रत्येक Application Number साठी NOC `Received` / `Pending` स्थिती नोंदवता येते. Applicant आणि Beneficiary यांचा Application Number समान असल्यास एकच NOC row राहते. Taluka, Taluka + Village, DPR, Record Type आणि Pending/Received यादीचे Excel reports उपलब्ध आहेत. NOC दिनांक, Gram Panchayat, पत्र क्रमांक, Remarks आणि status change audit history ठेवली जाते. Bulk Excel import साठी Application Number आणि NOC Status आवश्यक आहेत.

सर्व NOC नोंदी migration वेळी Pending राहतात. Aggregate PDF मधील संख्या वैयक्तिक अर्ज क्रमांक देत नसल्यामुळे त्या आधारे Received स्थिती सेट होत नाही. दिनांक 22-12-2026 च्या Taluka-wise Abstract मधील visible taluka rows आणि printed grand total मध्ये तफावत आहे; तपशील NOC Tracking → PDF Abstract Validation मध्ये आहे. अधिक माहितीसाठी `NOC_TRACKING_GUIDE_MR.md` वाचा.
