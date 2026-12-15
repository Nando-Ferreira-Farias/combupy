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
# The project's server files: its routes, and its ASGI and WSGI applications.
for file in urls.py asgi.py wsgi.py; do
  test -f "demo/demo/$file" || { echo "startproject wrote no demo/demo/$file" >&2; exit 1; }
done
# startproject installs the agent skills from the wheel: each with every file the repo has.
for skill in "$repo"/src/combupy/skills/*/SKILL.md; do
  name="$(basename "$(dirname "$skill")")"
  diff -r --exclude=.combupy-installed.json "$(dirname "$skill")" "demo/.claude/skills/$name"
done
# Every skill combupy ships is inside the wheel, and installed in the new project.
skills=(combupy-data combupy-modeling combupy-query combupy-timeseries)
"$work/venv/bin/python" - "$work"/dist/*.whl "${skills[@]}" <<'EOF'
import sys
import zipfile

names = set(zipfile.ZipFile(sys.argv[1]).namelist())
missing = [skill for skill in sys.argv[2:] if f"combupy/skills/{skill}/SKILL.md" not in names]
sys.exit(f"the wheel lacks the skills {', '.join(missing)}" if missing else 0)
EOF
for name in "${skills[@]}"; do
  test -f "demo/.claude/skills/$name/SKILL.md"
done
cd demo
"$work/venv/bin/combupy" --help
"$work/venv/bin/combupy" skills install
# The wheel is installed without combupy[api], so runserver is a usage error saying to install it.
status=0
"$work/venv/bin/combupy" runserver 2>"$work/runserver.err" || status=$?
if [[ $status -ne 2 ]] || ! grep -q 'install combupy\[api\]' "$work/runserver.err"; then
  cat "$work/runserver.err" >&2
  echo "runserver without combupy[api] exited $status" >&2
  exit 1
fi
echo "Wheel smoke test passed."
