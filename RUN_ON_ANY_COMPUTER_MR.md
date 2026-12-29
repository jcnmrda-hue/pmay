# PMAY NMRDA v9.5 – कोणत्याही संगणकावर चालवण्याची One-Time पद्धत

## पर्याय A – Windows वर सर्वात सोपा (Python auto-setup)

1. ZIP पूर्ण extract करा. उदाहरणार्थ `C:\PMAY_NMRDA`.
2. `run_windows.bat` वर double-click करा.
3. Supported Python 3.11–3.13 आधीपासून नसेल तर script अधिकृत Python 3.13.17 Windows installer डाउनलोड करतो आणि त्याचा SHA-256 checksum पडताळतो. त्यानंतर user-level install करतो.
4. प्रकल्पाचा स्वतंत्र Python environment तयार होतो. Project folder path 90 characters पेक्षा मोठा असल्यास Windows Error 206 टाळण्यासाठी environment `%LOCALAPPDATA%\PMAY\v9_5_<project-id>` येथे तयार होतो; data आणि security files project folder मध्येच राहतात. Requirements pin केलेले आहेत; pip dependency check, environment diagnostics आणि regression tests यशस्वी झाल्यावरच dashboard सुरू होतो.
5. Browser मध्ये `http://localhost:8501` उघडा. काळी Command Window बंद करू नका.
6. पुढील वेळेस पुन्हा `run_windows.bat` चालवा. Python व packages त्याच संगणकावर आधीपासून असतील.

पहिल्या setup साठी Internet आवश्यक आहे. एकदा environment तयार झाल्यावर पुढील app starts साठी package downloads लागत नाहीत, जोपर्यंत requirements बदललेले नाहीत.

## आधीच्या live PMAY install वर version update

नवीन ZIP जुन्या live folder वर extract करून overwrite करू नका. नवीन folder मध्ये extract करा; नंतर जुन्या live folder मधील `data\pmay_integrated.db`, `data\security\pmay_pii.key` आणि `data\taluka_village_beneficiary_register.db` नवीन folder मध्ये copy करा. वापरात असल्यास `media\geo_photos` आणि `.streamlit\secrets.toml` सुद्धा सुरक्षितपणे copy करा. त्यानंतर नवीन folder मधून `run_windows.bat` सुरू करा.

## पर्याय B – Windows, macOS, Linux (Docker, host Python नको)

- Docker Desktop (Windows/macOS) किंवा Docker Engine + Compose v2 (Linux) install व start करा.
- Windows: `start_docker_windows.bat`.
- macOS/Linux: `./start_docker_mac_linux.sh`.
- First run downloads the Python base image and project dependencies. Later starts reuse the local image.
- Optional Officer access: copy `.env.example` to `.env` and set `PMAY_PII_ACCESS_PASSWORD` privately; do not share `.env`.
- Browser URL: `http://localhost:8501`.
- Stop: `docker compose down`.
- Logs: `docker compose logs --tail=200`.

## पर्याय C – macOS/Linux वर आधीपासून Python असल्यास

Supported Python 3.11–3.13 उपलब्ध असल्यास `./run_local_mac_linux.sh` चालवा. Python नसल्यास Docker पर्याय वापरा.

## Troubleshooting

| समस्या | काय करायचे |
|---|---|
| Python command not found | Windows `run_windows.bat` auto-installer वापरा; macOS/Linux वर Docker वापरा किंवा Python 3.11–3.13 install करा. |
| pip / package installation failed | आधी `run_windows.bat` वापरा. Error 206 असल्यास updated launcher लहान `%LOCALAPPDATA%` environment वापरतो. Internet, Proxy आणि Antivirus restrictions तपासा; `logs/setup_*.log` पहा. |
| ModuleNotFoundError | `.venv` delete न करता आधी `run_windows.bat` पुन्हा चालवा; environment automatically repair करण्याचा प्रयत्न करेल. |
| Port 8501 busy | आधीचा PMAY dashboard बंद करा किंवा port conflict तपासा. |
| Database not found / SQLite error | `data/pmay_integrated.db` restore करा. |
| Aadhaar decrypt/access error | Matching `data/security/pmay_pii.key` restore करा. Database आणि key वेगळे करू नका. |
| Docker Engine unavailable | Docker Desktop start करा; Linux मध्ये Docker service व Compose v2 तपासा. |

## Database व PII सुरक्षा

- Database आणि Aadhaar encryption key ही matched pair आहे. दोन्हींचा एकत्र backup घ्या.
- `.env` मध्ये officer password फक्त अधिकृत secured computer वर सेट करा. `.env` share करू नका.
- Compose port `127.0.0.1:8501` वरच bind आहे. तो `0.0.0.0` किंवा public interface ला बदलू नका.
- हा package standalone local use साठी आहे. Central multi-user intranet / Internet deployment साठी proper authentication, role-based authorization, HTTPS, firewall, audit आणि IT-security review आवश्यक आहे.


### Windows SQLite test cleanup fix (15-12-2026)
The startup regression suite now uses explicitly closing SQLite connections. This fixes the Windows `PermissionError: [WinError 32]` seen when temporary test databases were still open during folder cleanup. GIS matching, report generation, diagnostics and backup operations now release database file handles explicitly. The launcher will start the dashboard only after the full regression suite passes.
