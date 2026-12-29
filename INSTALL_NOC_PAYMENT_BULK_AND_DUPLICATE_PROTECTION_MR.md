# PMAY NMRDA v9.5.3 — NOC Save, Bulk Verification आणि Payment Excel Update

## 1. कोणत्या फाइल्स अपडेट करायच्या

Patch ZIP मधील फाइल्स विद्यमान `PMAY_NMRDA_v9_5_3` project मध्ये त्याच folder structure ने copy करा:

- `app.py`
- `payment_installment_workflow.py`
- `payment_generation_export.py`
- `data/reference/payment_generation_template.xlsx`
- `tests/test_payment_installment_workflow.py`
- `tests/test_noc_payment_latest_ui.py`

`tests` folder merge करा. इतर विद्यमान test files delete करू नका.

## 2. अत्यावश्यक Backup

Dashboard बंद करा. पुढील फाइल्सचा सुरक्षित backup घ्या:

- `data/pmay_integrated.db`
- `data/security/pmay_pii.key`
- `data/taluka_village_beneficiary_register.db`

**Patch ZIP मधील कोणतीही database किंवा encryption key फाइल तुमच्या live project वर copy करू नका.** Patch हा code/template update आहे. तुमचा मूळ database आणि त्याची matching key एकत्र ठेवा.

## 3. NOC save दुरुस्ती

`NOC Tracking → Mark Individual NOC` मध्ये:

1. संबंधित Application Number शोधा.
2. `NOC Status` मध्ये `Received` किंवा `Pending` निवडा.
3. Received असल्यास तारीख, ग्रामपंचायत, संदर्भ क्रमांक आणि शेरा आवश्यकतेनुसार भरा.
4. `Save NOC Status Changes` क्लिक करा.

Software फक्त बदललेल्या rows save करेल. त्यानंतर SQLite मधून values पुन्हा वाचून save झाल्याची खात्री करेल, संबंधित cache साफ करेल आणि editor पुन्हा render करेल. Save पडताळणी अयशस्वी झाल्यास success दाखवण्याऐवजी error दाखवला जाईल.

NOC KPI खाली स्वतंत्र कायमस्वरूपी `Opened application list` दाखवला जात नाही. Reports मधील क्लिकद्वारे list उघडता येते. NOC बदल करण्याचे एकमेव ठिकाण `Mark Individual NOC` आहे.

## 4. एक-क्लिक Installment Verification + Excel

`Payment & Fund Monitoring → Installment-wise Payment Follow-up` मध्ये First, Second किंवा Final Installment समोरील संबंधित button वापरा:

- `Verify All Eligible + Create First Excel`
- `Verify All Eligible + Create Second Excel`
- `Verify All Eligible + Create Final Excel`

ही कृती निवडलेल्या हप्त्यातील सध्याच्या `Pending Verification` queue मधील सर्व पात्र, Verified PMAY, DPR-linked आणि mapped लाभार्थी पडताळते आणि त्यानंतर Payment Generation Excel तयार करते.

अपात्र/अपूर्ण नोंदी आपोआप मंजूर होत नाहीत:

- Taluka/Village mapping अपूर्ण किंवा परस्परविरोधी असल्यास Mapping / Identity Review.
- Reused CPSMS code किंवा एकाच code ला अनेक Application Numbers जोडलेले असल्यास Identity Review.
- CPSMS code नसल्यास किंवा ambiguous असल्यास Preflight Review.
- Bank Name, Account Number किंवा IFSC अपूर्ण असल्यास Preflight Review.
- Final installment ची individual approved sanction amount नसल्यास bulk verification मधून वगळले जाईल.
- ₹2.5 लाख cumulative assistance ceiling ओलांडल्यास verification/payment export रोखले जाईल.

## 5. ₹2.5 लाख मर्यादा आणि duplicate payment control

- Beneficiary च्या सर्व नोंदवलेल्या paid amounts आणि आधी verify केलेल्या outstanding installments यांची एकत्रित तपासणी होते.
- मर्यादा `fund_settings.assistance_per_beneficiary` मधून घेतली जाते. Setting नसल्यास default ₹2,50,000 लागू होतो.
- Ceiling तपासणी verification आणि payment record करताना SQLite write transaction मध्ये पुन्हा केली जाते.
- प्रत्येक `Application Number + Installment` साठी एकच active payment-file reservation राहू शकते.
- CPSMS Beneficiary Code अनेक Application Numbers शी जोडलेला असल्यास सर्व संबंधित applications Identity Review मध्ये जातात; त्यांना payment Excel मध्ये टाकले जात नाही.
- त्याच Application Number/installment साठी duplicate active Excel export रोखला जातो.
- त्याच beneficiary/installment साठी तोच UTR/reference पुन्हा नोंदवता येत नाही.
- अंशतः payment नंतर उर्वरित balance साठी reservation release होते; पूर्ण payment झाल्यावर installment Paid होते.

## 6. Centre Share आणि State Share

Excel मध्ये पुढील रक्कम स्वतंत्रपणे लिहिली जाते:

- Centre Share Payment Amount
- State Share Payment Amount
- Total Amount

Centre Share टक्केवारी Dashboard मध्ये निवडता येते. Default 60% Centre / 40% State हा uploaded sample template मधील नमुना आहे; तो शासनाचा मंजूर हिस्सा समजू नये. वापरण्यापूर्वी Accounts शाखेकडून मंजूर share split निश्चित करा.

## 7. Excel तयार झाल्यानंतर

Workbook मधील `Preflight Review` आणि `Generation Notes` तपासा. Preflight Review मधील नोंदी दुरुस्त केल्याशिवाय payment file थेट submit करू नका. Software Excel तयार करते; प्रत्यक्ष DBT/bank transfer करत नाही. `Paid` स्थिती फक्त payment date आणि UTR/reference नोंदवल्यानंतरच होते.

## 8. Test आणि Start

Project root मधून चालवा:

```bat
run_all_tests.bat
```

सर्व tests आणि `verify_installation.py` पास झाल्यानंतर:

```bat
run_windows.bat
```

Streamlit browser मधील live save, one-click payment generation आणि Excel download तुमच्या Windows workstation वर प्रत्यक्ष तपासा.
