#!/usr/bin/env bash
# Commit whatever changed under live/ and push it, retrying if another job
# pushed first. Usage: commit-live.sh "<commit message>"
set -euo pipefail

message="${1:?commit message required}"

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

git add -- live
if git diff --cached --quiet; then
  echo "Nothing new under live/."
  exit 0
fi
git commit --quiet -m "$message"

for attempt in 1 2 3 4 5; do
  if git push --quiet origin "HEAD:${GITHUB_REF_NAME:-master}"; then
    echo "Pushed on attempt ${attempt}."
    exit 0
  fi
  sleep $((attempt * 5))
  if ! git pull --quiet --rebase origin "${GITHUB_REF_NAME:-master}"; then
    # Another job already committed the same file. Its version stands.
    git rebase --abort || true
    echo "Rebase conflict: keeping the version already on the branch." >&2
    exit 1
  fi
done
echo "Could not push after 5 attempts." >&2
exit 1
