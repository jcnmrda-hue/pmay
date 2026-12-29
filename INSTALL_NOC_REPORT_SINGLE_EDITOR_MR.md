# NOC Report Cleanup — Installation Guide (Marathi / English)

## काय बदलले?
1. **PDF Taluka Rows (No Grand Total)** हा स्वतंत्र tab काढून टाकला आहे.
2. **Taluka / Village / GP / DPR Reports** मध्ये Received / Pending आकड्यांवर क्लिक केल्यास संबंधित Application Number यादी दिसेल. अर्ज निवडल्यास फक्त तपशील दिसतील; येथे NOC edit/save form राहणार नाही.
3. NOC ची वैयक्तिक नोंद / बदल करण्यासाठी एकमेव on-screen editor **Mark Individual NOC** tab मध्ये राहील.
4. **Bulk Excel Update** tab कायम ठेवला आहे.

## Patch installation
1. चालू PMAY Dashboard बंद करा.
2. `data/pmay_integrated.db`, `data/security/pmay_pii.key`, आणि `data/taluka_village_beneficiary_register.db` यांचा backup घ्या.
3. Patch ZIP मधील `app.py` विद्यमान project root मधील `app.py` ने replace करा.
4. Patch ZIP मधील `tests/test_noc_ui_compact.py` विद्यमान `tests` folder मध्ये copy / replace करा.
5. `run_all_tests.bat` चालवा. सर्व tests पास झाल्यावर `run_windows.bat` ने Dashboard सुरू करा.

**महत्त्वाचे:** हा UI-only बदल आहे. तुमचा live database किंवा Aadhaar encryption key ZIP मधून replace करू नका.

## Verification
Build environment मध्ये Python compilation पास झाली आणि पूर्ण unittest suite मधील 112 tests पास झाले. प्रत्यक्ष Windows browser startup वापरकर्त्याच्या संगणकावर तपासणे आवश्यक आहे.
