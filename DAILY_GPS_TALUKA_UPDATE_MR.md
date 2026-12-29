# PMAY NMRDA – रोजची GPS Excel वरून Taluka / Village अद्ययावत प्रक्रिया

## कुठे अपलोड करायचे

1. `run_windows.bat` सुरू करून PMAY dashboard उघडा.
2. डाव्या मेनूमधील **Taluka-wise Progress** उघडा.
3. पानाच्या सर्वात वर असलेल्या **Taluka & Village Data Update** पॅनलमधील **Daily GPS Village Excel Upload** मध्ये त्या दिवसाची `.xlsx` फाइल अपलोड करा. स्वतंत्र Upload GPS menu/page नाही.
4. फाइलमध्ये `Latitude`, `Longitude`, `Village`, `Taluka` आणि `District` columns असणे आवश्यक आहे. `Mapped Points` worksheet असल्यास ती वापरली जाते; अन्यथा पहिली worksheet वापरली जाते.
5. Preview मधील metrics, safe updates आणि conflict queue तपासा. Conflict CSV download करून नोंदी तपासता येतात.
6. Conflict नसलेल्या safe updates लागू करण्यासाठी **Update Verified Taluka & Village in Original PMAY App** दाबा.
7. Existing location conflicts बदलायचे असल्यास, GPS Excel हे अधिकृत/नवीनतम mapping source असल्याची खात्री करूनच conflict expander मधील पुष्टी checkbox tick करा. त्यानंतर Apply करा.
8. Taluka-wise Progress dashboard आपोआप refresh होईल. पुढील दिवशी नवीन Excel याच पॅनलमध्ये अपलोड करा.

## कोणते अर्ज विचारात घेतले जातात

फक्त current resolved status `Verified` असलेले अर्ज GPS mapping candidates मध्ये समाविष्ट होतात. `Rejected`, `Withdrawn`, `Pending`, `Not Verified`, `Received` आणि इतर status वगळले जातात. Preview नंतर अर्जाची स्थिती Verified राहिली आहे का हे Apply वेळी पुन्हा तपासले जाते.

## Coordinate स्रोत प्राधान्य

1. Application Geo-tag (`application_geo_tags`).
2. DPR-linked Beneficiary GPS.
3. इतर Beneficiary GPS.

Construction-stage GPS हा बांधकामाच्या विशिष्ट टप्प्याचा event coordinate असतो; त्यामुळे तो application-site Taluka/Village साठी fallback म्हणून वापरला जात नाही. एका application साठी application-site register मध्ये conflicting GPS coordinates असल्यास manual review आवश्यक आहे.

## मॅपिंग व सुरक्षा नियम

- Uploaded Excel शी 7 decimal places पर्यंत exact Latitude/Longitude match आवश्यक.
- एका coordinate साठी एकच Village/Taluka/District जोडी असावी; duplicate coordinate वर वेगवेगळे labels आढळल्यास नोंद `AMBIGUOUS_COORDINATE` म्हणून वगळली जाते.
- District `Nagpur` आणि normalized Taluka + Village जोडी NMRDA 691-village master मध्ये असणे आवश्यक आहे.
- Existing `Applications` किंवा `Beneficiary Master` location मधील non-empty Taluka/Village पैकी कोणतेही भाग नवीन mapping शी जुळत नसल्यास `LOCATION_CONFLICT_REQUIRES_APPROVAL` status दिला जातो. Conflict default ने overwrite होत नाही.
- Explicit override केल्यास audit मध्ये जुनी Applications location, जुनी Beneficiary Master location, नवीन Taluka/Village, source coordinate, upload file आणि action नोंदवली जाते.
- Apply करताना preview पासून Application किंवा Beneficiary Master value बदलली असल्यास update skip होतो. Status बदलून application आता Verified नसल्यास update skip होतो.
- फक्त `applications.taluka/village` आणि आधीपासून अस्तित्वात असलेल्या APP Beneficiary Master row मधील Taluka/Village update होतात. Applicant details, Application Number, status, payment, DPR आणि GPS source registers बदलत नाहीत.

## One-time DPR initial baseline

याच Taluka-wise Progress पॅनलमध्ये **One-time Initial Taluka/Village Data — DPR 1 to DPR 6** विभाग आहे. तो supplied DPR workbook data exact Application Number वरून एकदाच import करण्यासाठी आहे. फक्त Verified अर्ज, conflict नसलेले Taluka/Village recordsच लागू होतात. Application किंवा Beneficiary Master मध्ये दुसरी location आधीपासून असल्यास import रोखला जातो. नंतरचे दैनंदिन अपडेट फक्त GPS Excel मधून याच पॅनलमध्ये करायचे.

## Audit आणि पुन्हा अपलोड

प्रत्येक upload साठी batch history नोंदवली जाते. आधीच योग्य location असल्यास `ALREADY_CURRENT` म्हणून दाखवले जाते; अनावश्यक update/audit entry होत नाही. Dashboard cache clear होऊन upload नंतर Taluka-wise Progress पुन्हा तयार होते.
