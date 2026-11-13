#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
if [[ ! -x .venv/bin/python ]]; then
  echo 'Nejprve nainstalujte prostředí podle README.md.' >&2
  exit 1
fi
mkdir -p data
exec .venv/bin/python -m uvicorn orchestrator.app:app --host 127.0.0.1 --port "${ORCHESTRATOR_PORT:-8765}" --workers 1 --no-access-log
