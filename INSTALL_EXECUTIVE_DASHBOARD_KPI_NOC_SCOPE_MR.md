# PMAY NMRDA v9.5.3 — Executive Dashboard KPI / NOC Scope Separation (मराठी)

## काय बदलले आहे

1. मुख्य **Executive Dashboard** मध्ये सहा KPI कार्ड दिसतील: Total Unique Applications, Received, Verified, Pending, Rejected आणि Withdrawn.
2. Rejected आणि Withdrawn ची एकत्रित संख्या तसेच Application Status मधील progress rows मुख्य Dashboard मध्ये दिसतील. त्यांची वैयक्तिक नावे/ऑपरेशनल यादी येथे उघडली जाणार नाही.
3. मुख्य Dashboard मधून NOC चे KPI आकडे आणि `Open NOC Tracking` shortcut काढले आहेत.
4. NOC Received / NOC Pending संख्या, यादी आणि बदल करण्याची सुविधा फक्त स्वतंत्र **NOC Tracking** sidebar पॅनलमध्ये राहते.
5. Executive Dashboard चा Print / Save as PDF अहवाल हाच सहा KPI आणि NOC-विरहित scope वापरतो.
6. DPR-wise, Geo-tagging आणि इतर operational reports मध्ये Rejected / Withdrawn KPI समाविष्ट केलेले नाहीत.

## Existing installation मध्ये Patch कसा लावायचा

1. Dashboard बंद करा (`Ctrl + C`).
2. `backup_database.bat` चालवा किंवा किमान खालील फाइल्सचा backup घ्या:
   - `data/pmay_integrated.db`
   - `data/security/pmay_pii.key`
   - `data/taluka_village_beneficiary_register.db` (असल्यास)
3. Patch ZIP extract करून त्यातील `PMAY_NMRDA_v9_5_3` folder मधील फाइल्स तुमच्या विद्यमान project folder मध्ये copy/replace करा.
4. Patch मधील `app.py`, `report_builder.py` आणि नमूद test files replace/merge करा.
5. Dependencies बदललेल्या नाहीत; `requirements.txt` पुन्हा install करण्याची गरज नाही.
6. `run_all_tests.bat` चालवा. सर्व चाचण्या पास झाल्यावर `run_windows.bat` वापरून Dashboard सुरू करा.

## सुरक्षितता

- Existing database किंवा Aadhaar encryption key delete / overwrite करू नका.
- Database आणि त्याची मूळ encryption key ही जोडी कायम एकत्र ठेवा.
- पूर्ण Snapshot ZIP मध्ये असलेला database/key हा bundled snapshot आहे. Live installation साठी लहान Patch ZIP वापरणे अधिक सुरक्षित आहे.

## चाचणी

- `python -m unittest discover -s tests -v`
- `python verify_installation.py`
- Executive Dashboard Print / Save as PDF हा एकाच A4 Landscape पानात तयार होतो याची चाचणी घ्या.
