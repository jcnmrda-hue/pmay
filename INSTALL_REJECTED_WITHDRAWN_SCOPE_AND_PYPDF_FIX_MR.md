# PMAY NMRDA v9.5.3 — Rejected/Withdrawn Scope + PDF Test Dependency Fix

## काय बदलले आहे

1. **Rejected** आणि **Withdrawn** अर्ज operational tracking मधून वगळले आहेत.
2. हे अर्ज Taluka/Village/DPR mapping, Taluka Progress, NOC, Geo-tag pending, installment/payment queues, operational workflow exports आणि officer operational reports मध्ये दाखवले जात नाहीत.
3. **Executive Dashboard आणि Executive Dashboard PDF** मध्ये Rejected व Withdrawn यांची स्वतंत्र aggregate संख्या/प्रगती ओळ दाखवली जाते. अर्जदारांची वैयक्तिक नावे किंवा हे अर्ज operational Geo-tag/payment queues मध्ये दाखवले जात नाहीत.
4. **Citizen Status Lookup** मध्ये अर्ज क्रमांक/मोबाईल/नावाने शोधल्यावर अधिकृत Rejected किंवा Withdrawn status दिसतो.
5. NOC मध्ये Rejected/Withdrawn अर्जांचे status बदलण्याचा प्रयत्न blocked आहे.
6. जुन्या डेटाबेसमधील मूळ application rows व ऐतिहासिक NOC rows delete केलेले नाहीत. त्या operational views मधून hide केल्या आहेत; मूळ source/audit सुरक्षित आहे.
7. PDF regression test साठी लागणारे `pypdf==5.9.0` आता `requirements.txt` मध्ये जोडले आहे. Windows launcher प्रत्येक प्रारंभी requirements install/repair करतो; त्यामुळे `ModuleNotFoundError: No module named 'pypdf'` टाळला जातो.
8. `diagnostics.py` आता `reportlab` आणि `pypdf` देखील तपासते.

## Existing project वर patch लावण्याची पद्धत

1. PMAY Dashboard बंद करा.
2. `backup_database.bat` चालवा किंवा किमान खालील फाइल्सचा सुरक्षित backup घ्या:
   - `data/pmay_integrated.db`
   - `data/security/pmay_pii.key`
   - `data/taluka_village_beneficiary_register.db`
3. Patch ZIP extract करा.
4. ZIP मधील `PMAY_NMRDA_v9_5_3` folder मधील code/test/docs फाइल्स आपल्या चालू project च्या त्याच relative path वर copy/replace करा.
5. `run_windows.bat` चालवा. Launcher pinned `requirements.txt` पुन्हा install करेल; त्यात `pypdf` समाविष्ट आहे.
6. Regression tests पूर्ण झाल्यावरच Dashboard सुरू होईल.

## महत्त्वाचे

- Patch मध्ये database किंवा Aadhaar encryption key नाही.
- आपल्या existing database किंवा `pmay_pii.key` ला ZIP मधील कोणत्याही file ने replace करू नका.
- Rejected/Withdrawn source records delete केलेले नाहीत. ते फक्त Citizen Status Lookup मध्ये अधिकृत स्थितीसह उपलब्ध राहतात; operational reports व queues मध्ये नाहीत.
- CPSMS transfer `REJECTED/RETURNED` हे bank/payment process statuses वेगळे आहेत. ते payment reconciliation मध्ये दिसू शकतात; ते PMAY application status Rejected समजू नयेत.
