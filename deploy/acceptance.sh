#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
python_bin="$PWD/.venv/bin/python"
test -x "$python_bin"
"$python_bin" scripts/readiness.py --data data
"$python_bin" -m contest --doctor
"$python_bin" scripts/check.py
evidence="$(find output/verification -mindepth 1 -maxdepth 1 -type d | LC_ALL=C sort | tail -1)"
"$python_bin" scripts/release_gate.py "$evidence" --local
if [ "$#" -eq 1 ]; then
    "$python_bin" scripts/docker_smoke.py "$1"
    "$python_bin" scripts/protocol_smoke.py "$1"
    "$python_bin" scripts/project_bench.py "$1"
fi
