# NOC पॅनेल कॉम्पॅक्ट अपडेट — स्थापना सूचना

1. Dashboard बंद करा (`Ctrl + C`).
2. सध्याच्या प्रकल्पाचा backup घ्या. विशेषतः `data/pmay_integrated.db`, `data/taluka_village_beneficiary_register.db` आणि `data/security/pmay_pii.key` सुरक्षित ठेवा.
3. Patch ZIP extract करा.
4. ZIP मधील `app.py` विद्यमान PMAY v9.5.3 project root मध्ये copy करून replace करा.
5. ZIP मधील `tests/test_noc_ui_compact.py` फाइल विद्यमान `tests` folder मध्ये copy करा.
6. `run_all_tests.bat` चालवा. सर्व चाचण्या पास झाल्यावर `run_windows.bat` ने Dashboard सुरू करा.

## बदल
- अर्ज यादीचा उंची भाग 220 px केला आहे.
- अर्ज निवडल्यानंतर NOC तपशील पॅनेल बंद स्थितीत दिसेल.
- पॅनेलच्या heading वर क्लिक केल्यावर तो उघडेल / बंद होईल.
- Status, तारीख, ग्रामपंचायत, संदर्भ क्रमांक, शेरा आणि अधिकारी ही जुनी fields कायम आहेत; form दोन columns मध्ये मांडला आहे.
- Save केल्यावर पूर्वीची NOC audit history प्रक्रिया तशीच वापरली जाते.

ही फक्त UI patch आहे. Database किंवा Aadhaar encryption key replace करू नका.
