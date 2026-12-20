#!/usr/bin/env bash
# Commit whatever changed under live/ and push it, retrying if another job
# pushed first. Append-only *.attempts.jsonl rebase conflicts are merged by
# line union; conflicts on journals or status records abort without overwriting
# the branch. Usage: commit-live.sh "<commit message>"
set -euo pipefail

message="${1:?commit message required}"
branch="${GITHUB_REF_NAME:-master}"
sleep_base="${COMMIT_LIVE_SLEEP_BASE:-5}"

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

git add -- live
if git diff --cached --quiet; then
  echo "Nothing new under live/."
  exit 0
fi

if git rev-parse --verify HEAD >/dev/null 2>&1; then
  staged_files="$(git diff --cached --name-only)"
  if STAGED_FILES="${staged_files}" python3 - << 'PY'
import json
import os
import subprocess
import sys
from pathlib import Path

allowed = {"live/metrics.json", "live/equity_curve.png"}
paths = [line.strip() for line in os.environ.get("STAGED_FILES", "").splitlines() if line.strip()]
if not paths or any(path not in allowed for path in paths):
    sys.exit(1)

for path in paths:
    probe = subprocess.run(
        ["git", "cat-file", "-e", f"HEAD:{path}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if probe.returncode != 0:
        sys.exit(1)

if "live/metrics.json" in paths:
    head_raw = subprocess.check_output(["git", "show", "HEAD:live/metrics.json"], text=True)
    head_obj = json.loads(head_raw)
    work_obj = json.loads(Path("live/metrics.json").read_text(encoding="utf-8"))
    head_obj.pop("generated_at", None)
    work_obj.pop("generated_at", None)
    if head_obj != work_obj:
        sys.exit(1)

sys.exit(0)
PY
  then
    git checkout --quiet HEAD -- live
    echo "Nothing materially new under live/ (timestamp/chart refresh only)."
    exit 0
  fi
fi

git commit --quiet -m "$message"

for attempt in 1 2 3 4 5; do
  if git push --quiet origin "HEAD:${branch}"; then
    echo "Pushed on attempt ${attempt}."
    exit 0
  fi
  sleep $((attempt * sleep_base))
  if git pull --quiet --rebase origin "${branch}"; then
    continue
  fi
  conflicted="$(git diff --name-only --diff-filter=U || true)"
  only_attempts=true
  if [ -z "${conflicted}" ]; then
    only_attempts=false
  else
    while IFS= read -r path; do
      [ -z "${path}" ] && continue
      case "${path}" in
        live/runs/*.attempts.jsonl) ;;
        *) only_attempts=false ;;
      esac
    done <<< "${conflicted}"
  fi
  if [ "${only_attempts}" = "true" ]; then
    python3 - ${conflicted} << 'PY'
import sys
from pathlib import Path

for rel in sys.argv[1:]:
    p = Path(rel)
    seen = []
    seen_set = set()
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("<<<<<<<", "=======", ">>>>>>>", "|||||||")):
            continue
        if line not in seen_set:
            seen_set.add(line)
            seen.append(line)
    p.write_text("\n".join(seen) + ("\n" if seen else ""), encoding="utf-8")
PY
    git add -- ${conflicted}
    if GIT_EDITOR=true git rebase --continue; then
      continue
    fi
  fi
  git rebase --abort || true
  echo "Rebase conflict in (${conflicted:-unknown}): keeping the version already on ${branch}." >&2
  exit 1
done
echo "Could not push after 5 attempts." >&2
exit 1
