# PMAY NMRDA v9.5 Final – 14-12-2026 स्रोत पडताळणी

हे नोंदीतले निष्कर्ष अपलोड केलेल्या 14-12-2026 Excel source files वर आधारित आहेत. Beneficiary नाव, mobile, Aadhaar, bank किंवा CPSMS पूर्ण ओळख क्रमांक येथे जाणीवपूर्वक समाविष्ट केलेले नाहीत.

## 1. DPR Beneficiary exports

| DPR | Annexure ID | Export rows | Mapping result |
|---:|---|---:|---|
| 1 | `5A27770527010645` | 653 | DPR 1 |
| 2 | `5A27770527011120` | 551 | DPR 2 |
| 3 | `5A27770527012616` | 2,387 | DPR 3 |
| 4 | `5A27770527013277` | 505 | DPR 4 |
| 5 | `5A27770527013893` | 167 | DPR 5 |
| 6 | `5A27770527014293` | 203 | DPR 6 |
| 7 | `5A27770527015416` | 1,044 | DPR 7 |
| 8 | `5A27770527016633` | 383 | DPR 8 |
| **Total** | 8 annexures | **5,893** | **5,893 unique Application IDs** |

आठही exports मधील Application IDs परस्पर स्वतंत्र आहेत; source rows मधील `Is Duplicate` मूल्य `NO` आहे. Project Summary मधील structured `Total DUs` व `Total Beneficiaries Attached` या संख्यांशी 5,893 एकूण जुळतात. DPR 4, DPR 5 आणि DPR 8 project-name मजकुरात अनुक्रमे +1 असा फरक आहे; structured numeric `Total DUs` आणि actual beneficiary rows वापरणे योग्य आहे.

पूर्वी filename मधूनच `DPR n` शोधला जात असल्याने या filenames मध्ये DPR link लागू होत नव्हता. Final importer आता `Annexure ID` वरून DPR 1–8 निश्चित करतो.

## 2. Application-level Geo-tag register

`Applications_Geo_Tagged_14-12-2026.xls` मध्ये 6,295 rows आणि 6,295 distinct Application IDs आहेत. त्यापैकी:

- 6,276 rows मध्ये valid latitude / longitude आहेत.
- 19 rows मध्ये coordinates missing किंवा invalid आहेत.
- सर्व 6,295 Application IDs Received register मध्ये आढळले.

हा register construction-stage Geo report पेक्षा वेगळा आहे. Final project दोन्ही स्वतंत्र tables मध्ये साठवतो.

## 3. Construction-stage Geo reports

8 uploaded Geo workbooks मध्ये 3 pairs byte-for-byte identical होते. Exact-content duplicate files वगळल्यानंतर 5 unique source files राहतात:

| बांधकाम टप्पा | Unique event rows |
|---|---:|
| Grounding / Excavation | 378 |
| Foundation | 302 |
| Lintel | 150 |
| Roof | 104 |
| **एकूण** | **934** |

या 934 stage events मध्ये 378 distinct applications आहेत; 302 applications मध्ये एकापेक्षा अधिक stage नोंद आहे. त्या प्रगतीच्या स्वतंत्र नोंदी आहेत, beneficiary duplicates नाहीत. पाच unique workbooks मधील event natural-key duplicates आढळले नाहीत. Final DB migration जुन्या DB मधील पूर्वीचे duplicate event rows merge करते व natural-key unique index तयार करते.

## 4. Application status snapshots

| Source | Candidate rows |
|---|---:|
| Received – latest supplied copy | 8,632 |
| Verified – latest supplied copy | 6,678 |
| Rejected – latest supplied copy | 1,271 |
| Withdrawn – latest supplied copy | 274 |
| Pending – तीन भिन्न supplied versions | 525 / 495 / 479 |

Pending चे तीन snapshots पूर्णपणे जुळत नाहीत. म्हणून कोणते अधिकृत आहे हे बाह्य माहितीशिवाय ठरवलेले नाही. Final UI एकाच register चे वेगवेगळे snapshots एकत्र निवडल्यास import थांबवते. योग्य एक Pending file निवडल्यानंतरच अंतिम status totals काढावेत.

चाचणीसाठी 479-row Pending candidate वापरल्यास precedence `Rejected > Withdrawn > Pending > Verified > raw Received status` अंतर्गत exclusive totals 8,700 unique applications मध्ये बसतात: Verified 6,677; Pending 478; Rejected 1,271; Withdrawn 274. हे 479 Pending snapshot निवडल्यावरचे provisional परिणाम आहेत, अधिकृत प्रमाणित स्थिती नव्हे.

## 5. Project Summary, Annexure Generated आणि Special Focus Group

- Project Summary: 8 annexures, 5,893 Total DUs, 5,893 Beneficiaries Attached.
- Annexure Generated City BLC summary: 8 annexures, 5,893 DUs; categories General 779, SC 813, ST 512, OBC 3,789; male 4,349, female 1,544.
- नवीन Special Focus Group report: 5,893 total applications; SC 812, ST 512, OT 4,569; male 4,349, female 1,544. इथे SC मध्ये 1 कमी आणि OT मध्ये 1 जास्त अशी classification difference आहे; एकूण व gender totals जुळतात.
- जुन्या Special Focus Group report मध्ये 8,609 applications आहेत; तो वेगळ्या जुन्या snapshot scope चा अहवाल आहे. तो 5,893 scope सोबत मिसळू नये.

Final importer हे aggregate reports स्वतंत्र source-snapshot table मध्ये साठवतो; त्यांना beneficiary, application किंवा transaction rows म्हणून मिसळत नाही. एकाच अहवाल प्रकाराच्या दोन वेगळ्या snapshots एकत्र upload केल्यास preflight थांबवतो.

## 7. Final release verification

- Regression tests: **28 passed**.
- Actual import smoke test: application Geo 6,295; stage Geo events 934; DPR 8 sample 383; Payment Sheet 2,318; row errors 0.
- Actual full DPR smoke test: 5,893 beneficiary records, 5,893 DPR links; duplicate Application + DPR links 0.
- Actual status smoke test (one candidate per register, Pending 479): all five status imports completed with 0 row errors; exclusive resolved total 8,700.
- Baseline package SQLite structural verification: `PRAGMA integrity_check = ok`; existing baseline counts and protected Aadhaar schema checks passed.

**महत्त्वाची मर्यादा:** Pending चा अधिकृत source कोणता हे अपलोड केलेल्या परस्पर-विरोधी snapshots वरून ठरवता येत नाही. Dashboard ने योग्य एक snapshot निवडल्यानंतरच certified current status figures वापरावेत.
