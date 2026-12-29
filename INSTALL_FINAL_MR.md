# PMAY NMRDA v9.5.3 – Installation, Excel Import, Workflow आणि Officer PII Access

## 1. Project माहिती

ही पूर्ण runnable project ZIP मंजूर **v9.5 Large Layout base** वरच आधारित आहे. Dashboard चे मुख्य layout, menu रचना आणि SQLite architecture कायम ठेवले आहेत. नवीन दुरुस्त्या Excel import, payment register, geo validation, mobile/Aadhaar officer access आणि regression tests यापुरत्या आहेत.

या package मध्ये 15-12-2026 रोजी पुन्हा import करून तपासलेला database snapshot आहे. त्यातील Aadhaar values plaintext स्वरूपात साठवलेले नाहीत; त्या encrypted स्वरूपात आहेत. Database आणि `data/security/pmay_pii.key` ही जोडी एकत्र सुरक्षित ठेवा.

## 2. कोणत्याही संगणकावर One-Time Setup

### Windows – सर्वात सोपी पद्धत

1. ZIP पूर्ण Extract करा. उदाहरण: `C:\PMAY_NMRDA`. ZIP preview मधून थेट चालवू नका.
2. `run_windows.bat` वर double-click करा.
3. Python 3.11–3.13 सापडला नाही तर script अधिकृत `python.org` installer वापरून Python 3.13.17 user-level install करतो. Installer चा SHA-256 checksum पडताळल्याशिवाय तो चालवला जात नाही.
4. Script स्वतंत्र Python environment तयार करतो, निश्चित package versions install करतो, `pip check`, environment diagnostics व regression tests चालवतो आणि त्यानंतर Dashboard सुरू करतो. System Python मध्ये packages install होत नाहीत. Project folder path 90 characters पेक्षा मोठा असल्यास Windows Error 206 टाळण्यासाठी environment `%LOCALAPPDATA%\PMAY\v9_5_<project-id>` येथे तयार होतो; database, encryption key आणि बाकीचे project files त्याच project folder मध्ये राहतात.
5. Browser मध्ये `http://localhost:8501` उघडा. Dashboard वापरताना Command Window चालू ठेवा.
6. पुढील वेळेस त्याच `run_windows.bat` वर double-click करा. Python व packages पुन्हा install करावे लागत नाहीत; environment आणि tests पुन्हा तपासले जातात.
7. `logs` folder मधील सर्वात नवीन `setup_*.log` फाइलमध्ये startup त्रुटींची माहिती मिळेल. `doctor_windows.bat` environment, database आणि encryption key तपासतो.

### Existing live installation – database सुरक्षित ठेवून update करा

नवीन release ZIP जुना project folder overwrite करून extract करू नका. त्यामुळे ZIP मधील database snapshot live database वर लिहिला जाऊ शकतो.

1. नवीन ZIP वेगळ्या folder मध्ये extract करा (उदा. `D:\PMAY_v9_5_3`).
2. जुन्या live folder मधील `data\pmay_integrated.db`, `data\security\pmay_pii.key` आणि `data\taluka_village_beneficiary_register.db` या तीन files नवीन folder मधील त्याच ठिकाणी copy करा आणि overwrite करा. ही database + matching encryption key + beneficiary sidecar जोडी/समूह कायम एकत्र ठेवा.
3. `media\geo_photos` वापरत असल्यास संपूर्ण folder copy करा. `.streamlit\secrets.toml` मध्ये private officer access configuration असल्यास तीही सुरक्षितपणे copy करा.
4. नवीन folder मधून `run_windows.bat` चालवा. जुना project folder आणि backup सुरक्षित ठेवा; नवीन version verify झाल्यावरच जुनी copy archive करा.

### Windows / macOS / Linux – Docker पद्धत

1. त्या संगणकावर Docker Desktop (Windows/macOS) किंवा Docker Engine + Docker Compose v2 (Linux) install व start करा.
2. Windows मध्ये `start_docker_windows.bat` चालवा. macOS/Linux मध्ये `./start_docker_mac_linux.sh` चालवा.
3. पहिल्या वेळी Docker image आणि packages download होतात. पुढील वेळेस स्थानिक image reuse होते.
4. `http://localhost:8501` उघडा. थांबवण्यासाठी project folder मधून `docker compose down` चालवा.
5. Docker वापरून Authorized Officer full Mobile/Aadhaar view हवे असल्यास `.env.example` ची `.env` copy तयार करून त्यात `PMAY_PII_ACCESS_PASSWORD=तुमचा-खाजगी-password` सेट करा. `.env` कोणाशीही share करू नका.

Docker पद्धतीत host computer वर Python install असणे आवश्यक नाही. मात्र Docker runtime आवश्यक आहे. First run साठी Internet आवश्यक आहे; नंतर image आणि packages local cache मधून वापरले जातात.

### macOS / Linux – स्थानिक Python पर्याय

Python 3.11, 3.12 किंवा 3.13 आधीपासून असल्यास `./run_local_mac_linux.sh` चालवा. Python install नसल्यास Docker पद्धत वापरा.

### Network आणि Security मर्यादा

हा package default ने फक्त चालू संगणकावर (`localhost` / `127.0.0.1`) उघडतो. इतर संगणकांवर browser मधून एकाच central website प्रमाणे वापरायचा असल्यास अधिकृत internal server, HTTPS, स्वतंत्र user authentication, roles, backups आणि IT-security approval आवश्यक आहे. या local prototype ला थेट public Internet किंवा office network वर expose करू नका.

## 3. Excel Import – नवीन पद्धत

1. Sidebar मधून **Automatic Excel Sync / Excel Auto Import** उघडा.
2. आवश्यक सर्व PMAY source files एकत्र निवडा. `.xls` (HTML export किंवा tab-delimited), native `.xls`, `.xlsx` आणि `.csv` समर्थित आहेत.
3. प्रणाली फाइल वाचून source type, duplicate payload आणि वेगवेगळे snapshots तपासते.
4. एका register साठी अनेक वेगवेगळ्या files असतील (उदा. Pending 479 / 495 / 525), तर प्रत्येक register साठी अधिकृत file निवडा. **त्या conflict मुळे इतर valid files थांबत नाहीत**; फक्त conflicting register मधील एक file निवडावी लागते.
5. नंतर **Import selected files** दाबा. फक्त file निवडल्याने import होत नाही.
6. Import result table मध्ये प्रत्येक file चे inserted / updated / unchanged / skipped / errors पाहा. Errors असल्यास `Notes` मध्ये file आणि row संदर्भ दिलेला असतो.

### Import चे नियम

- समान content असलेल्या duplicate files एकदाच आयात होतात, नाव वेगळे असले तरी.
- Status exports (`Received`, `Verified`, `Pending`, `Rejected`, `Withdrawn`) पूर्ण snapshots आहेत. एखाद्या status snapshot मध्ये Application Number नसलेली किंवा failed row असल्यास त्या snapshot चे जुने membership कायम ठेवले जाते; अर्धवट snapshot apply होत नाही.
- एकाच batch मधील सर्व फाइल्स आधी import होतात; त्यानंतर master आणि cross-register reconciliation एकदाच होते. त्यामुळे प्रत्येक workbook नंतर 9,000+ rows पुन्हा rebuild करण्याची गरज राहत नाही.
- DPR beneficiary files मध्ये `Annexure ID` वरून DPR 1–8 निश्चित होतो.
- `Applications_Geo_Tagged_*.xls` हा application-level geo register आहे; construction-stage geo events स्वतंत्र आहेत.
- Geo coordinate `(0,0)`, zero latitude / longitude किंवा range बाहेरील values `MISSING_OR_INVALID` म्हणून दाखवले जातात.
- `Project Summary`, `Annexure Generated` आणि `Special Focus Group` हे स्वतंत्र reconciliation reports आहेत; ते beneficiary किंवा payment transaction म्हणून मोजले जात नाहीत.
- सिस्टमने तयार केलेल्या `PMAY_NMRDA_*` export files पुन्हा source म्हणून import केल्या जात नाहीत.
- `SNAP Failed Reference` सारख्या Aadhaar-bearing companion sheets import होत नाहीत. Main status/payment sheet मधील वापरण्यायोग्य fields एवढेच घेतले जातात.

### `.xls` pre-read error – lxml dependency fix

Portal मधील काही `.xls` फाइल प्रत्यक्षात HTML table export असतात. अशा फाइल pre-read करताना pandas `read_html()` ला HTML parser आवश्यक असतो. पूर्वी स्क्रीनवर `Missing optional dependency 'lxml'` असा error येत होता. या updated package मध्ये `lxml==6.2.1` आणि NIC boundary service साठी `requests==2.34.2` pinned आहेत. Windows वरील `run_windows.bat` / `setup_and_run_windows.ps1` requirements पुन्हा तपासून install करतात; त्यानंतर Dashboard restart करा. स्वतंत्रपणे update करायचे असल्यास project folder मधून `run_windows.bat` पुन्हा चालवा; तो योग्य project environment निवडतो. `.venv` वापरला असल्यासच `.venv\Scripts\python.exe -m pip install -r requirements.txt` वापरा. चालवा.

## 4. Pending snapshot निवड

14-12-2026 पर्यंतच्या उपलब्ध Pending exports मध्ये 525, 495 आणि 479 rows च्या वेगवेगळ्या files होत्या. या परस्पर पूर्णपणे जुळत नाहीत. या project मध्ये 495-row candidate database snapshot मध्ये निवडलेला आहे; तो अधिकृतरीत्या certified आहे असा दावा नाही. अधिकृत portal वरून पुष्टी केलेला snapshot असल्यास तो निवडा आणि पुन्हा import करा. एकाच वेळी एकापेक्षा जास्त Pending snapshot लागू करू नका.

## 5. Mobile आणि Aadhaar – Authorized Officer Access

**Citizen / सामान्य view default masked राहतो. अधिकृत अधिकारी पूर्ण Mobile आणि उपलब्ध Full Aadhaar पाहू शकतात.** यासाठी access password configure करणे आवश्यक आहे. कोणताही default password दिलेला नाही.

### Windows मध्ये password configure करा

Command Prompt उघडून खालील command चालवा. `<...>` मधील जागी स्वतःचा मजबूत आणि गोपनीय password द्या:

```bat
setx PMAY_PII_ACCESS_PASSWORD "<YOUR-PRIVATE-OFFICER-PASSWORD>"
setx PMAY_PII_ACCESS_USER "NMRDA-OFFICER"
```

यानंतर चालू Command Prompt आणि Dashboard बंद करा. नवीन Command Prompt उघडून `run_windows.bat` पुन्हा चालवा. `PMAY_PII_ACCESS_PASSWORD` हा environment variable process सुरू होण्यापूर्वी configure असणे आवश्यक आहे.

पर्यायी पद्धत: project root मध्ये `.streamlit\secrets.toml` तयार करून खालील key द्या:

```toml
pmay_pii_access_password = "<YOUR-PRIVATE-OFFICER-PASSWORD>"
```

### Dashboard मध्ये पूर्ण क्रमांक कसे पाहायचे

1. **Citizen Status Lookup** किंवा **Data Downloads** उघडा.
2. **Authorized Officer Access – Full Mobile & Aadhaar** विस्तार उघडा.
3. Officer password टाका आणि **Unlock full details** दाबा.
4. Citizen Status Lookup मध्ये निवडलेल्या अर्जाचा उपलब्ध Mobile आणि Full Aadhaar unmasked दिसेल.
5. Data Downloads मध्ये **Download Officer Full Mobile + Aadhaar Master** हा स्वतंत्र export उपलब्ध होईल. सामान्य Master export masked राहतो.
6. Payment & Fund Monitoring मध्येही हाच password unlock केल्यानंतर exact identity match झालेल्या Payment Sheet rows साठी पूर्ण Mobile/Aadhaar table व स्वतंत्र Officer Excel export उपलब्ध होतो. Identity mismatch / reused CPSMS code review rows साठी वैयक्तिक क्रमांक दाखवले जात नाहीत.
7. Access 15 मिनिटांनी आपोआप lock होतो. गरज संपल्यावर **Lock personal details now** दाबा.

Full PII access event log मध्ये वेळ, operator label, action आणि Application Number नोंदवले जातात; प्रत्यक्ष Mobile किंवा Aadhaar value log मध्ये नोंदवली जात नाही.

### Source data मधील मर्यादा

- पुन्हा तपासलेल्या स्रोतांमध्ये 8,699 Application records पैकी 8,664 कडे 10-digit mobile number आहे. 35 records मध्ये mobile source value उपलब्ध नाही; ती बनवून भरलेली नाही.
- 2,317 12-digit Aadhaar values encrypted स्वरूपात उपलब्ध आहेत: 1,609 Application शी link झालेले आणि 708 CPSMS-only/unmatched profiles. Unmatched profiles Application Status Lookup मध्ये application-wise दिसणार नाहीत; Officer Full Master export मध्ये वेगळ्या profile म्हणून राहतात.
- `PAYMENT SHEET-2318(3).xls` मधील Aadhaar column मध्ये shortened / malformed values आहेत. त्या valid 12-digit Aadhaar म्हणून साठवलेल्या नाहीत. वैध Aadhaar साठी CPSMS source records मधील पूर्ण 12-digit values वापरल्या आहेत. चुकीच्या / लहान digit strings पासून उरलेले अंक अंदाजाने तयार केलेले नाहीत.
- एका profile मध्ये Aadhaar mismatch आढळल्यास नंबर replace न करता conflict म्हणून review साठी ठेवला जातो.

**महत्त्वाचे:** हा स्थानिक विभागीय prototype आहे. Officer password हा अतिरिक्त UI control आहे; तो स्वतंत्र पूर्ण authentication system नाही. ZIP मध्ये database आणि encryption key दोन्ही असल्याने ZIP/backup फक्त अधिकृत, encrypted आणि restricted storage मध्ये ठेवा. Public internet / shared network वर deploy करू नका; deployment पूर्वी अधिकृत authentication, role access, HTTPS, OTP, audit आणि IT-security review आवश्यक आहे.

## 6. Payment Sheet आणि CPSMS

- `PAYMENT SHEET-2318(3).xls` ही tab-delimited `.xls` export आहे. ती आता tab-delimited text म्हणून वाचली जाते; BIFF `.xls` समजून xlrd error येत नाही.
- S.No. वर आधारित row identity मुळे corrected row जुनी row update करते. नवीन snapshot मधून हटवलेल्या rows काढल्या जातात.
- Corrected source row मध्ये amount blank असल्यास जुनी amount value clear होते. वेगवेगळ्या S.No. rows मधील reused CPSMS codes मात्र स्वतंत्र ठेवले जातात.
- CPSMS source totals आणि Payment Sheet totals स्वतंत्र दाखवले जातात. रिकामी / misaligned रकम आपोआप भरली जात नाही.

## 7. रोजचे GPS Excel Taluka / Village Update – एकमेव mapping पद्धत

1. `run_windows.bat` चालवा आणि PMAY Dashboard उघडा.
2. Sidebar मधून **Taluka-wise Progress** निवडा.
3. त्या पानाच्या सर्वात वर असलेल्या **Taluka & Village Data Update → Daily GPS Village Excel Upload** panel मध्ये आजची GPS Village `.xlsx` अपलोड करा. `Mapped Points` sheet प्राधान्याने वाचली जाते; त्यात `Latitude`, `Longitude`, `Village`, `Taluka`, `District` ही fields असावीत.
4. Preview मधील सुरक्षित matches, आधीच्या location शी मतभेद आणि वगळलेली नोंद तपासा.
5. सुरक्षित rows साठी **Update Taluka & Village in Original PMAY App** क्लिक करा. आधीची वेगळी location बदलायची असल्यास conflict report तपासूनच स्वतंत्र स्पष्ट मंजुरी द्या.
6. त्याच पानावरील Taluka-wise Progress refresh करा. पुढील दिवशी नवीन GPS Excel देऊन हाच workflow पुन्हा करा.

अचूक latitude/longitude (7 decimals पर्यंत), unique Village/Taluka/District labels, Nagpur district आणि NMRDA 691-village master मधील pair यांची पडताळणी झाल्यावरच location update होते. Ambiguous coordinates, district बाहेरील नोंदी, 691 master शी न जुळणाऱ्या जोड्या आणि GPS नसलेल्या नोंदी वगळल्या जातात. प्रत्येक daily upload ची history आणि प्रत्येक application location change चा audit ठेवला जातो.

Dashboard application assignment साठी फक्त `applications.taluka` आणि `applications.village` वापरतो. Address/PIN, historical DPR, OpenStreetMap, polygon boundary किंवा इतर manual mapping fallback वापरले जात नाहीत.

## 8. विद्यमान project update करताना

**तुमचा चालू production database आणि encryption key जतन करणे अत्यावश्यक आहे.**

1. Dashboard बंद करा आणि backup घ्या.
2. सध्याच्या live project मधील `data/pmay_integrated.db` आणि `data/security/pmay_pii.key` या दोन्ही files एकत्र नवीन project folder मध्ये कॉपी करा. ZIP मधील baseline DB/key ने तुमची live जोडी overwrite करू नका.
3. Updated project मधील code, `tests/`, `requirements.txt` आणि launch scripts वापरा. या build मध्ये स्वतंत्र `pages/` mapping route नाही; GPS upload Taluka-wise Progress पानात embedded आहे.
4. `run_windows.bat` चालवा. Launcher diagnostics आणि regression suite पूर्ण झाल्यावर dashboard सुरू करतो.
5. **Taluka-wise Progress** उघडून वरच्या Daily GPS Village Excel panel मधून daily `.xlsx` अपलोड करा आणि preview तपासूनच update लागू करा.

जुने mapping database tables/records सुरक्षिततेसाठी drop केलेले नाहीत; मात्र नवीन application Taluka/Village assignment मध्ये त्यांचा वापर होत नाही.

## 9. चाचणी व पडताळणी

Project root मधून:

```bat
py -3 -m unittest discover -s tests -v
py -3 verify_installation.py
```

`verify_installation.py` SQLite integrity, duplicate natural keys, coordinate validity, Aadhaar key matching, plaintext sensitive columns, import errors आणि payment-sheet row totals तपासते. Raw Mobile / Aadhaar values print करत नाही.

## 10. Backup / key

- Database: `data/pmay_integrated.db`
- Aadhaar encryption key: `data/security/pmay_pii.key`
- Database आणि key नेहमी एकत्र backup करा; Taluka/Village register sidecar देखील backup मध्ये ठेवा. Key हरवल्यास encrypted Aadhaar पुन्हा decrypt करता येणार नाही.
- `backup_database.bat` PMAY database, matching encryption key आणि Taluka/Village beneficiary source register यांचा consistent backup तयार करते; backup archive restricted ठेवा.

## 11. Windows SQLite test cleanup fix

SQLite test connections explicitly close केले जातात, त्यामुळे Windows वरील `PermissionError: [WinError 32]` temporary test database cleanup दरम्यान येऊ नये. Startup regression suite मधील सर्व tests pass झाल्यावरच Dashboard सुरू होतो.


## 12. Verification → Geotagging → DPR → Construction → Payment workflow (v9.5.2)

1. `Taluka-wise Progress` किंवा `Geo-tagging Monitoring` उघडा. Verified अर्जांसाठी `Pending for Geotagging` queue उपलब्ध आहे.
2. `Excel Auto Import` मध्ये Application Geotagging Excel अपलोड करा. Application Number / Application ID अचूक जुळल्यास Valid Latitude/Longitude नोंद अर्जाशी जोडली जाते. `Geotagging.xlsx` सारखे application-level geotagging workbook नावही ओळखले जाते; construction-stage फाइलसाठी `Construction` / stage fields स्वतंत्र राहतात.
3. Geo-tagged अर्जाचा Citizen Status Lookup मध्ये मूळ PMAY Citizen Status सोबत `Application Geo-tagged`, `DPR Status` आणि `Next Action` दिसतो. फक्त geo-tag import झाल्याने DPR beneficiary membership तयार होत नाही. अर्ज `Not in DPR` असल्यास अधिकृत DPR beneficiary workbook मध्ये तो Application Number जोडा आणि तो source import करा.
4. Construction-stage geotag Excel आयात झाल्यानंतर stage geotag नोंद दिसते. Application Number शी link झालेला payment/process record नसेल तर अर्ज `Pending for Payment & Process` मध्ये दिसतो. Payment Sheet amount-only record payment proof मानले जात नाही.
5. Process Completed List, Success, Pending आणि Failed/Returned वेगवेगळे दाखवले जातात. Process Completed List ही स्वतंत्र bank-credit verification नाही.
6. `Data Downloads` मधून `Application Workflow Follow-up Register` Excel डाउनलोड करा. त्यात Mobile / Aadhaar fields समाविष्ट नाहीत.

## v9.5.3 Windows SQLite cleanup fix

The workflow dashboard now explicitly closes its SQLite read connection. This fixes the Windows `WinError 32` temporary database cleanup error reported by the v9.5.2 test run. Run `run_all_tests.bat` after extracting the new release.

## 13. Individual Gram Panchayat NOC Tracking (v9.5.3 NOC Patch)

1. Sidebar मधून **NOC Tracking** उघडा. प्रत्येक distinct Application Number साठी एक NOC row दिसेल. समान Application Number असलेला Applicant आणि Beneficiary एकाच row मध्ये `Applicant + Beneficiary` म्हणून दाखवला जातो; त्यामुळे duplicate NOC count होत नाही.
2. `Mark Individual NOC` मध्ये Taluka, Village, DPR, Record Type आणि Pending/Received filter वापरा. NOC Status बदला, आवश्यक असल्यास NOC received date, Gram Panchayat, NOC reference number आणि Remarks भरा आणि **Save NOC Status Changes** क्लिक करा.
3. `Bulk Excel Update` मध्ये template download करून प्रत्येक व्यक्तीचा Application Number आणि NOC Status भरा. फक्त Application Number शी exact match झालेली नोंद update होते. Duplicate rows सारख्या असतील तर एकदाच मोजल्या जातात; एकाच Application Number साठी conflicting statuses असतील तर ते IDs update न करता error म्हणून दाखवले जातात.
4. `Taluka / Village / DPR Reports` मध्ये तालुकानिहाय, तालुका + गावनिहाय, ग्रामपंचायतनिहाय, DPR निहाय आणि Pending/Received अर्जांची यादी पाहा. प्रत्येक report Excel मध्ये download करता येतो.
5. प्रत्येक बदल `noc_status_history` मध्ये operator व date/time सह नोंदवला जातो. हा NOC Status, PMAY Application Status पासून पूर्णपणे स्वतंत्र आहे.
6. पहिल्या migration वेळी सर्व विद्यमान Application Numbers `Pending` म्हणून सुरू होतात. केवळ application-number-wise NOC प्राप्ती यादी किंवा स्पष्ट अधिकृत officer update `Received` करू शकतो. केवळ aggregate PDF संख्या वापरून individual NOC received होत नाही.
7. 22-12-2026 च्या Taluka-wise NOC Abstract मध्ये दिसणाऱ्या नऊ तालुका ओळींची बेरीज 4,461 / 2,904 / 1,557 असून छापील Grand Total 8,358 / 5,354 / 2,957 आहे; छापील Grand Total मध्ये 47 records ची Received + Pending तफावत आहे. Dashboard मधील `PDF Abstract Validation` मध्ये हा mismatch audit साठी दाखवला आहे.
8. Existing live installation upgrade करताना **विद्यमान** `data/pmay_integrated.db`, त्याची matched `data/security/pmay_pii.key` आणि `data/taluka_village_beneficiary_register.db` जतन करा. App startup वेळी NOC tables सुरक्षितपणे तयार होतील; ZIP मधील database/key ने live files overwrite करू नका.
