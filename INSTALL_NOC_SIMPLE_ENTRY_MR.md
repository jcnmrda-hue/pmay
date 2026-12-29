# PMAY NMRDA v9.5.3 — सोपी NOC नोंदणी

## बदल

- मोठा editable application table काढून टाकला आहे.
- Application Number किंवा अर्जदाराच्या नावाने शोधता येते.
- सामान्य वापरासाठी फक्त Pending नोंदी दिसतात; Received किंवा All Statuses निवडून इतर नोंदीही शोधता येतात.
- एक अर्ज निवडल्यानंतर PMAY Status, सध्याची NOC Status, Taluka/Village आणि DPR एकाच ठिकाणी दिसतात.
- NOC Status साठी फक्त Pending / Received हे दोन पर्याय आहेत.
- Received निवडल्यावर दिनांक आजचा आपोआप येतो. गरज असल्यास अधिकारी दिनांक बदलू शकतो.
- Gram Panchayat नोंदवहीतून भरलेली असते. Reference Number, Gram Panchayat correction आणि Remarks हे Optional details मध्ये आहेत.
- Save NOC Entry केल्यानंतर नोंद SQLite मधून पुन्हा वाचून पडताळली जाते. त्यानंतर NOC व संबंधित operational reports चे cache clear करून पृष्ठ refresh होते.
- प्रत्येक बदलाची पूर्वीप्रमाणे audit history राखली जाते.
- Rejected / Withdrawn अर्ज NOC नोंदीत येत नाहीत.

## Existing installation वर Patch कसा बसवायचा

1. Dashboard बंद करा.
2. `backup_database.bat` चालवा. किमान `data/pmay_integrated.db`, `data/security/pmay_pii.key` आणि `data/taluka_village_beneficiary_register.db` चा backup ठेवा.
3. Patch ZIP extract करा.
4. ZIP मधील `app.py` तुमच्या सध्याच्या `PMAY_NMRDA_v9_5_3` project root मध्ये replace करा.
5. ZIP मधील `tests` folder तुमच्या सध्याच्या `tests` folder मध्ये merge करा.
6. `run_all_tests.bat` चालवा.
7. सर्व चाचण्या पास झाल्यावर `run_windows.bat` ने Dashboard सुरू करा.

**महत्त्वाचे:** Patch मध्ये database किंवा Aadhaar encryption key नाही. तुमच्या विद्यमान live database आणि त्याची matching key replace करू नका.

## वापर

1. Sidebar मधून **NOC Tracking** उघडा.
2. **Mark Individual NOC** निवडा.
3. Application Number किंवा नाव शोधा. Default filter Pending आहे.
4. अर्ज निवडा.
5. **Received** किंवा **Pending** निवडा.
6. Received असल्यास दिनांक आपोआप येईल. Reference / Remarks आवश्यक असल्यास Optional details उघडा.
7. **Save NOC Entry** क्लिक करा.

Taluka / Village / GP / DPR reports आणि NOC audit history स्वतंत्रपणे उपलब्ध राहतात. NOC बदल फक्त Mark Individual NOC मधूनच करता येतात.
