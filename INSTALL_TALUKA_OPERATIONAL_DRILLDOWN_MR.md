# PMAY NMRDA v9.5.3 – Taluka Operational Drill-down Update (मराठी)

## या अपडेटमध्ये काय आहे?

Taluka-wise NOC panel मधील green Received / red Pending count-click पद्धत आता इतर महत्त्वाच्या कामकाजाच्या विभागांतही वापरली आहे.

- **Taluka-wise Progress:** Taluka/Village/DPR mapping, Application Geo-tag, Construction Stage आणि Installment Payment यांसाठी क्लिक करण्यायोग्य संख्या.
- **Geo-tagging:** तालुकानिहाय Application Geo-tagged, Pending Geo-tag, Coordinate Review आणि Grounding/Excavation, Foundation, Lintel, Roof पूर्ण/प्रलंबित यादी.
- **Payment & Fund Monitoring:** First, Second आणि Final installment साठी Pending Verification, Payment to Make आणि Paid याद्या; CPSMS / transfer process status च्या स्वतंत्र याद्या.
- प्रत्येक संख्या क्लिक केल्यावर नेमकी, unique Application Number यादी उघडते. यादीतील Application Number निवडल्यावर अर्जाचे संबंधित तपशील दिसतात.
- Report/drill-down विभाग **view-only** आहेत. NOC बदल फक्त **Mark Individual NOC** मध्ये; Geo-tag स्रोत बदल मंजूर Geo-tag upload मधून; payment verification आणि payment entry Financial Monitoring workflow मधून करायची.

## मोजणीचे नियम

1. Operational matrix मध्ये सध्या PMAY application status **Verified** असलेले अर्ज घेतले जातात.
2. अर्ज, DPR beneficiary, application-level Geo-tag, construction-stage event आणि installment payment या वेगळ्या गोष्टी आहेत; एका प्रकाराची नोंद दुसऱ्या प्रकाराचा पुरावा मानली जात नाही.
3. प्रत्येक अर्जाचा count Application Number नुसार unique आहे. Installment count साठी Application Number + Installment Code ही जोडी वापरली जाते.
4. एका अर्जाला एकापेक्षा अधिक mapping बाबी प्रलंबित असू शकतात. त्यामुळे Taluka Mapping Pending, Village Mapping Pending आणि DPR Inclusion Pending यांची बेरीज एकूण Verified Applications बरोबर जुळेलच असे नाही.
5. Construction Stage पूर्ण आहे म्हणजे payment झाले आहे असे नाही. प्रत्येक हप्त्याची Pending Verification, Payment to Make आणि Paid स्थिती स्वतंत्रपणे दाखवली आहे.
6. **Ready to pay** रक्कम केवळ `Payment to Make` स्थितीतील नोंदींच्या balance वरून मोजली जाते; Pending Verification मधील रक्कम त्यात मिसळली जात नाही.
7. CPSMS Process Completed / Payment Success source status ला बँक खात्यातील अंतिम credit चा पुरावा समजू नये. बँक जमा स्वतंत्रपणे पडताळावी.
8. जुना Taluka-wise Progress analytics panel आणि नवीन operational matrix यांचे mapping source scope वेगळे असू शकते. नवीन matrix हा NOC/application/GPS/Gram Panchayat location resolution एकत्र करून दाखवतो; इतर मूळ स्रोत नोंदी बदलत नाही.

## विद्यमान प्रकल्पात Patch बसविणे

1. Dashboard बंद करा (`Ctrl + C`).
2. संपूर्ण project चा सुरक्षित backup घ्या. विशेषतः खालील फाइल्स जतन करा:
   - `data/pmay_integrated.db`
   - `data/security/pmay_pii.key`
   - `data/taluka_village_beneficiary_register.db`
3. Patch ZIP extract करा.
4. Patch मधील `app.py` आणि `operational_drilldown.py` या फाइल्स विद्यमान project root मध्ये copy/replace करा.
5. Patch मधील दोन नवीन test files विद्यमान `tests` folder मध्ये merge करा.
6. Project root मधून चालवा:

```bat
py -3 -m unittest discover -s tests -v
```

7. सर्व tests पास झाल्यानंतर `run_windows.bat` वापरून Dashboard सुरू करा.

**महत्त्वाचे:** Patch install करताना database, Aadhaar encryption key किंवा taluka/village register database overwrite करू नका. Full ZIP हा स्वतंत्र test/restore snapshot आहे; चालू database वर थेट overwrite करू नये.

## अंतिम पडताळणी

- Python compilation: PASS
- Unit/regression tests: 119 / 119 PASS
- `verify_installation.py`: PASS
- SQLite integrity: `ok`
- Live Streamlit browser interaction: या build environment मध्ये प्रत्यक्ष चालवून तपासलेले नाही; अंतिम browser confirmation Windows मशीनवर करावी.
