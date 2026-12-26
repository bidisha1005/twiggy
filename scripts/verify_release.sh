#!/usr/bin/env bash
set -euo pipefail

echo "== Twiggy Genie release checks =="

if [[ -n "$(git status --porcelain 2>/dev/null || true)" ]]; then
  echo "WARN: working tree has uncommitted changes"
fi

for f in README.md ARCHITECTURE.md docs/PRD.md docs/AI_USAGE.md docs/EVAL_RESULTS.md docs/RELEASE.md .env.example Dockerfile compose.yaml alembic.ini; do
  if [[ ! -f "$f" ]]; then
    echo "FAIL: missing required file $f" >&2
    exit 1
  fi
done

if command -v gitleaks >/dev/null 2>&1; then
  gitleaks dir . --redact
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    gitleaks git . --log-opts="--all" --redact || true
  fi
else
  echo "WARN: gitleaks not installed locally; install with 'brew install gitleaks' before publishing."
fi

echo "PASS structural release checks"
