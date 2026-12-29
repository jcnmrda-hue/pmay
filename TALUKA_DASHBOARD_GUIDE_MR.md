# PMAY NMRDA v9.5 – Taluka-wise Progress Guide

## पॅनल कुठे आहे आणि कोणत्या क्रमाने वापरायचे

1. मुख्य डाव्या मेनूमधून **Taluka-wise Progress** उघडा. या पानाच्या सर्वात वर **Taluka & Village Data Update** हे एकमेव mapping पॅनल आहे; स्वतंत्र Upload GPS पान/मेनू नाही.
2. पहिल्या setup वेळी **1. One-time Initial Taluka/Village Data — DPR 1 to DPR 6** विभाग उघडून Preview तपासा आणि conflict नसलेले सुरक्षित records एकदाच लागू करा. आधीची वेगळी location आपोआप overwrite होत नाही.
3. त्यानंतर दैनंदिन वापरासाठी **2. Daily GPS Village Excel Upload** विभागात त्या दिवसाची GPS Village `.xlsx` फाइल अपलोड करा. दररोज हाच GPS upload वापरायचा; DPR baseline पुन्हा upload करण्याची गरज नाही.
4. Preview मधील safe updates, existing-location conflicts आणि no-match कारणे तपासा. Explicit approval शिवाय वेगळी location overwrite होत नाही. GPS व DPR location बदलांची audit history जतन केली जाते.

## फक्त Verified अर्ज

Taluka-wise Progress मधील सर्व अर्ज संख्या, Taluka/Village mapped संख्या, unmapped संख्या, Village-wise tables, comparison आणि coverage टक्केवारी यामध्ये current resolved status `Verified` असलेले अर्जच समाविष्ट होतात. `Rejected`, `Withdrawn`, `Pending`, `Not Verified`, `Received` आणि इतर status या dashboard च्या application totals मधून वगळले जातात. Status precedence ही PMAY च्या status resolver प्रमाणेच आहे; अनेक status flags असतील तर Rejected/Withdrawn/Pending यांना Verified पेक्षा प्राधान्य मिळते.

CPSMS `Rejected/Returned/Pending` या स्वतंत्र payment-source स्थिती आहेत; त्या PMAY application status नाहीत. त्या फक्त पेमेंट विभागात दाखवल्या जातात आणि अर्जांची Verified संख्या बदलत नाहीत.

## Location data कसा लागू होतो

- PMAY application-site GPS साठी प्रथम `application_geo_tags`; उपलब्ध नसल्यास DPR-linked Beneficiary GPS; नंतर इतर Beneficiary GPS वापरला जातो. Construction-stage GPS हा वेगळ्या कामाच्या टप्प्याचा event असल्याने application-site Taluka/Village ठरवण्यासाठी fallback म्हणून वापरला जात नाही.
- Uploaded Excel मधील Latitude/Longitude शी 7 decimal places पर्यंत exact match आवश्यक आहे. एका coordinate साठी एकच Village/Taluka/District जोडी असावी.
- District `Nagpur` असणे आणि normalized Village + Taluka जोडी NMRDA 691-village master मध्ये असणे आवश्यक आहे.
- Existing `Applications` किंवा `Beneficiary Master` location वेगळी असल्यास ती conflict म्हणून दाखवली जाते. ती आपोआप overwrite होत नाही. अधिकृत GPS Excel असल्याची स्पष्ट पुष्टी दिल्यावरच override होतो; जुनी दोन्ही ठिकाणची मूल्ये audit मध्ये जतन होतात.
- DPR baseline exact Application Number ने जोडतो. Existing Applications/Beneficiary Master पैकी कुठेही वेगळी Taluka/Village नोंद असल्यास baseline update रोखतो. Non-Verified अर्जांना update करत नाही.

## Dashboard indicators

- **Verified Applications** – dashboard मधील एकूण पात्र अर्ज.
- **Taluka Mapped** – Taluka value असलेले Verified अर्ज.
- **Village Mapped** – Village value असलेले Verified अर्ज.
- **Complete Taluka + Village** – दोन्ही fields असलेले Verified अर्ज.
- **Location Coverage %** – Complete Taluka + Village / Verified Applications.

`Not Mapped` हा गट Verified अर्जांमधील location अपूर्ण असलेले अर्ज दाखवतो. Non-Verified अर्ज या गटातही दाखवले जात नाहीत.

## महत्त्वाचे संरक्षण

Application number, applicant profile, status, DPR, payment आणि मूळ GPS source records बदलले जात नाहीत. Location update करताना फक्त `applications.taluka/village` आणि अस्तित्वात असल्यास जोडलेल्या `beneficiary_master` row मधील `taluka/village` बदलतात. Conflict override, source file hash, GPS coordinates, जुनी व नवीन values आणि batch id audit मध्ये नोंदवले जातात. Production database आणि encryption key वेगळे backup करूनच release install करावा.


## Taluka-wise / Village-wise Beneficiary Source Register

The Taluka-wise Progress page also contains **Add Taluka-wise / Village-wise Beneficiary Source Files**. It is a separate aggregate register for beneficiary lists received from Taluka offices. It does not modify the authoritative GPS Taluka/Village fields in the Applications table.

- Select one or more `.xlsx`, `.xlsm`, `.xls` or `.csv` files. The importer looks for Application No, Taluka and Village columns, and optionally Gram Panchayat / duplicate flag.
- When a consolidated `Sheet1`, `Master` or `Consolidated` worksheet exists, it is preferred over repeated village tabs. If none exists, all valid data tabs are read and duplicate Application Numbers are reconciled once.
- The importer stores only Application Number, Taluka, Village, Gram Panchayat, duplicate flag and source trace fields. Names, mobile numbers, addresses and other personal columns are not stored in this sidecar.
- Files append to `data/taluka_village_beneficiary_register.db`. Identical file contents are skipped by SHA-256 hash. You can add more files later; uploading a revised file adds its source evidence without silently replacing previous values.
- Every report rechecks the current status in the PMAY Applications register. Only currently **Verified** applications are counted. Rejected, Withdrawn, Pending, Not Verified, Received, and other non-Verified statuses are excluded.
- An Application Number repeated across multiple sources is counted once when its normalised Taluka/Village pair agrees. Conflicting Taluka/Village pairs and missing locations go to Review and are not counted. Gram Panchayat-only disagreements are shown as `Multiple / Review` but do not inflate the Taluka/Village beneficiary count.
- The page provides separate Taluka-wise and Village-wise reports, filters, CSV downloads, a combined Excel download, conflict review and upload history.
- The sidecar is included in `backup_database.bat` backups. Do not delete it if you want to retain the uploaded beneficiary source files.

The initial 15 uploaded files contain 1,737 source rows and 1,186 unique Application Numbers. In the bundled PMAY status snapshot, 1,182 have a single usable Taluka/Village pair and appear in the aggregate reports; 2 have conflicting Taluka/Village pairs and 2 have missing locations. This seeded snapshot is extended as further files are uploaded.
