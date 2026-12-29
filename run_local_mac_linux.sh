#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PYTHON_BIN=""
for candidate in python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    version=$("$candidate" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)
    case "$version" in 3.11|3.12|3.13) PYTHON_BIN=$(command -v "$candidate"); break;; esac
  fi
done
if [ -z "$PYTHON_BIN" ]; then
  echo "Python 3.11–3.13 is required. For a cross-platform setup without system Python, install Docker and use ./start_docker_mac_linux.sh."
  exit 1
fi
if [ -x .venv/bin/python ]; then
  venv_version=$(.venv/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)
  case "$venv_version" in 3.11|3.12|3.13) ;; *) mv .venv ".venv_incompatible_$(date +%Y%m%d_%H%M%S)";; esac
fi
[ -x .venv/bin/python ] || "$PYTHON_BIN" -m venv .venv
.venv/bin/python -m ensurepip --upgrade
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python diagnostics.py
.venv/bin/python -m unittest discover -s tests -v
exec .venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless false --browser.gatherUsageStats false
