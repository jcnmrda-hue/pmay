# PMAY NMRDA v9.5.3 — Individual NOC Tracking Update

## काय जोडले आहे

- प्रत्येक distinct **Application Number** साठी स्वतंत्र NOC नोंद.
- `Applicant`, `Beneficiary`, किंवा `Applicant + Beneficiary` अशी नोंद प्रकार ओळख.
- NOC स्थिती `Pending` / `Received`; ही PMAY अर्जस्थितीपासून स्वतंत्र आहे.
- NOC प्राप्त दिनांक, ग्रामपंचायत, NOC पत्र क्रमांक आणि शेरा.
- बदल करणाऱ्या अधिकारी/ऑपरेटरचे नाव, बदलाची तारीख-वेळ आणि प्रत्येक बदलाचा `noc_status_history` audit trail.
- Dashboard वर NOC एकूण, प्राप्त, प्रलंबित आणि पूर्णता टक्केवारी.
- तालुका, तालुका+गाव, ग्रामपंचायत, DPR आणि अर्जदार/लाभार्थी प्रकारानुसार रिपोर्ट.
- Pending / Received / All यादीतून Application Number व नावानुसार वैयक्तिक अर्ज शोधता येतात.
- Application Number आणि NOC Status असलेली XLSX / XLS / CSV फाइल वापरून bulk update.
- पूर्ण NOC Register Excel download आणि offline update template.
- 22-12-2026 च्या Taluka-wise PDF मधील तालुका ओळींची बेरीज व छापील Grand Total यांची स्वतंत्र पडताळणी.

## वापरण्याची पद्धत

1. Dashboard सुरू करून डावीकडील **NOC Tracking** उघडा.
2. `Mark Individual NOC` मध्ये Taluka, Village, DPR, Record Type आणि NOC Status फिल्टर निवडा.
3. Application Number समोरील `NOC Status` मध्ये `Received` किंवा `Pending` निवडा. गरजेनुसार NOC दिनांक, GP, पत्र क्रमांक व शेरा भरा.
4. **Save NOC Status Changes** दाबा. प्रत्येक बदल audit history मध्ये नोंदवला जातो.
5. अनेक नोंदी एकत्र बदलण्यासाठी `Bulk Excel Update` मधील template डाउनलोड करा. Application Number व NOC Status भरून फाइल अपलोड करा आणि `Import NOC statuses` दाबा.
6. तालुका, गाव, DPR व Received/Pending अर्ज यादी `Taluka / Village / Gram Panchayat / DPR Reports` मध्ये पाहा व Excel डाउनलोड करा.

## डेटा व मोजणीचे नियम

- एकाच Application Number ला applicant आणि beneficiary दोन्ही records असतील तर एकच NOC row ठेवली जाते. त्यामुळे NOC मोजणीमध्ये दुहेरी नोंद होत नाही.
- या package मधील database snapshot मध्ये 8,699 distinct Application Numbers आहेत: 5,893 beneficiary-linked आणि 2,806 applicant-only. इतर workstation वरील live database मध्ये संख्या वेगळी असू शकते.
- पहिल्या migration वेळी सर्व existing Application Numbers ची NOC स्थिती `Pending` म्हणून सुरू होते. वैयक्तिक Application Number असलेला verified NOC received list आयात केल्यावरच `Received` स्थिती सेट करावी.
- केवळ तालुका/ग्रामपंचायतची एकत्रित संख्या किंवा PDF abstract वरून वैयक्तिक अर्जदाराला `Received` केले जात नाही; त्या PDF मध्ये Application Number-wise receipt evidence नाही.
- PMAY Application Status (`Verified`, `Pending`, `Rejected` इ.) आणि NOC Status हे वेगळे fields आहेत.
- काही records साठी Taluka/Village उपलब्ध नसल्यास ते `Not Mapped` म्हणून दिसतील. अंदाजाने गाव किंवा तालुका भरलेला नाही.

## PDF गोषवाऱ्याबाबत महत्वाची पडताळणी

दिनांक 22-12-2026 च्या Taluka-wise NOC Abstract मधील नऊ दिसणाऱ्या तालुका ओळींची बेरीज **4,461 Total / 2,904 Received / 1,557 Pending** आहे. मात्र त्याच PDF मधील छापील Grand Total **8,358 / 5,354 / 2,957** आहे. छापील Grand Total मधेच `8,358 - 5,354 - 2,957 = 47` इतकी तफावत आहे. त्यामुळे PDF मधील aggregate आकडे audit/reference म्हणूनच दाखवले जातात; application-level NOC status म्हणून import केलेले नाहीत. कृपया मूळ तालुकानिहाय abstract ची दुरुस्ती करून घ्यावी.

## Upgrade / सुरक्षित Install

1. Dashboard बंद करा.
2. विद्यमान `data/pmay_integrated.db` आणि त्याच project मधील `data/security/pmay_pii.key` या matched pair चा एकत्र backup घ्या. `data/taluka_village_beneficiary_register.db` चाही backup घ्या.
3. ZIP मधील code files (`app.py`, `noc_tracking.py`, `verify_installation.py`, `tests` आणि release/guide files) विद्यमान v9.5.3 project root मध्ये copy/replace करा.
4. **विद्यमान `data` folder, `pmay_integrated.db`, `pmay_pii.key` किंवा beneficiary register DB या ZIP मधून overwrite करू नका.** तुमच्या workstation वरील existing database वापरा.
5. `run_windows.bat` ने Dashboard सुरू करा. Startup migration NOC tables तयार करेल आणि प्रत्येक नवीन Application Number साठी Pending row add करेल. कोणतीही जुनी PMAY application, beneficiary, payment, DPR किंवा Aadhaar data row delete/replace होत नाही.
6. Dashboard उघडल्यानंतर `run_all_tests.bat` चालवा. Regression test आणि `verify_installation.py` मध्ये NOC coverage सुद्धा तपासली जाते.

## NOC database fields

`noc_tracking`: Application Number, NOC Status, Received Date, Gram Panchayat, Reference Number, Remarks, Updated By, Created At, Updated At.

`noc_status_history`: प्रत्येक status/metadata बदलाची before/after status नोंद व operator/time metadata.
