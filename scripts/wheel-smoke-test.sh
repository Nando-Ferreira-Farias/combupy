#!/usr/bin/env bash
# Build combupy's wheel, install it into a clean virtual environment and run the installed command
# from outside the repository, so that nothing is imported from the source tree.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

uv build --wheel --out-dir "$work/dist" "$repo"
uv venv --no-project "$work/venv"
uv pip install --python "$work/venv/bin/python" "$work"/dist/*.whl

cd "$work"
"$work/venv/bin/combupy" --help
"$work/venv/bin/combupy" startproject demo
# The template's empty folders reach the wheel only through their placeholder files.
test -d demo/migrations && test -d demo/data
cd demo
"$work/venv/bin/combupy" --help
echo "Wheel smoke test passed."
