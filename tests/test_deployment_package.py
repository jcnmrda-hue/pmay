from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DeploymentPackageTests(unittest.TestCase):
    def read(self, name):
        return (ROOT / name).read_text(encoding="utf-8")

    def test_windows_one_click_wrapper_invokes_bootstrapper(self):
        bat = self.read("run_windows.bat")
        ps = self.read("setup_and_run_windows.ps1")
        self.assertIn("setup_and_run_windows.ps1", bat)
        self.assertIn("python.org/ftp/python/3.13.17", ps)
        self.assertIn("Get-FileHash", ps)
        self.assertIn("requirements.txt", ps)
        self.assertIn("pip check", ps)
        self.assertIn("unittest discover", ps)

    def test_windows_long_path_uses_short_per_project_environment(self):
        ps = self.read("setup_and_run_windows.ps1")
        self.assertIn("$Root.Length -gt 90", ps)
        self.assertIn("$env:LOCALAPPDATA", ps)
        self.assertIn("v9_5_$rootHash", ps)
        self.assertIn(".pmay_venv_path.txt", ps)
        resolver = self.read("resolve_python_env.bat")
        self.assertIn(".pmay_venv_path.txt", resolver)
        self.assertIn("Scripts\\python.exe", resolver)
        for name in ("doctor_windows.bat", "backup_database.bat", "run_all_tests.bat", "run_status_resolution_tests.bat"):
            self.assertIn("resolve_python_env.bat", self.read(name), name)

    def test_runtime_dependencies_are_pinned(self):
        reqs = [line.strip() for line in self.read("requirements.txt").splitlines()
                if line.strip() and not line.lstrip().startswith("#")]
        self.assertTrue(reqs)
        self.assertTrue(all("==" in line for line in reqs), reqs)
        names = {line.split("==", 1)[0].lower() for line in reqs}
        self.assertEqual(names, {"streamlit", "pandas", "plotly", "openpyxl", "xlrd", "cryptography", "lxml", "reportlab", "pypdf"})

    def test_docker_port_is_bound_to_localhost_and_data_is_persistent(self):
        compose = self.read("docker-compose.yml")
        self.assertIn('"127.0.0.1:8501:8501"', compose)
        self.assertIn("./data:/app/data", compose)
        self.assertIn("PMAY_PII_ACCESS_PASSWORD", compose)
        self.assertIn("/ _stcore/health".replace(" ", ""), compose.replace(" ", ""))

    def test_dockerfile_runs_streamlit_and_uses_pinned_requirements(self):
        dockerfile = self.read("Dockerfile")
        self.assertRegex(dockerfile, r"FROM\s+python:3\.13-slim")
        self.assertIn("pip install -r requirements.txt", dockerfile)
        self.assertIn("streamlit", dockerfile)
        self.assertIn("0.0.0.0", dockerfile)  # internal container interface only

    def test_cross_platform_launchers_are_present(self):
        for name in ("start_docker_windows.bat", "start_docker_mac_linux.sh", "run_local_mac_linux.sh"):
            self.assertTrue((ROOT / name).is_file(), name)
        self.assertIn("docker compose up --build -d", self.read("start_docker_mac_linux.sh"))

    def test_diagnostics_does_not_select_or_print_personal_values(self):
        code = self.read("diagnostics.py")
        self.assertIn("PRAGMA integrity_check", code)
        self.assertIn("pmay_pii.key", code)
        self.assertNotIn("SELECT mobile_no", code)
        self.assertNotIn("SELECT aadhaar_number", code)
        self.assertIn("aggregate row counts only", code)

    def test_diagnostics_checks_reportlab_and_pypdf(self):
        code = self.read("diagnostics.py")
        self.assertIn('"reportlab": "reportlab"', code)
        self.assertIn('"pypdf": "pypdf"', code)

    def test_database_verification_scripts_are_read_only(self):
        root = Path(__file__).resolve().parents[1]
        verify_installation = (root / "verify_installation.py").read_text(encoding="utf-8")
        verify_status = (root / "verify_status_resolution.py").read_text(encoding="utf-8")
        self.assertIn("mode=ro", verify_installation)
        self.assertIn("mode=ro", verify_status)
        self.assertNotIn("from pmay_engine import connect", verify_installation)
        self.assertNotIn("init_db(DB)", verify_status)
        self.assertNotIn("connect(DB)", verify_status)

    def test_setup_guide_explains_local_only_and_server_requirements(self):
        guide = self.read("RUN_ON_ANY_COMPUTER_MR.md")
        self.assertIn("localhost:8501", guide)
        self.assertIn("authentication", guide.lower())
        self.assertIn("matching", guide.lower())


    def test_backup_includes_taluka_village_register_sidecar(self):
        source = (Path(__file__).resolve().parents[1] / "backup_database.py").read_text(encoding="utf-8")
        self.assertIn("SOURCE_TALUKA_REGISTER", source)
        self.assertIn("taluka_village_beneficiary_register.db", source)
        self.assertIn("source.backup(destination)", source)

if __name__ == "__main__":
    unittest.main()
