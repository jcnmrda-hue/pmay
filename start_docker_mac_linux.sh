#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed. Install Docker Desktop or Docker Engine, then rerun this script."
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is installed but the Docker engine is not running. Start Docker and retry."
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose v2 is required. Update Docker Desktop / Docker Engine."
  exit 1
fi
[ -f .env ] || cp .env.example .env
mkdir -p logs

docker compose up --build -d
echo "PMAY NMRDA Dashboard: http://localhost:8501"
if command -v open >/dev/null 2>&1; then open http://localhost:8501 || true
elif command -v xdg-open >/dev/null 2>&1; then xdg-open http://localhost:8501 || true
fi
