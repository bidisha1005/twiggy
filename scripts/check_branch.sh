#!/usr/bin/env bash
set -euo pipefail

BRANCH="${1:-$(git rev-parse --abbrev-ref HEAD)}"

PATTERN='^(chore/00-foundation|feature/0[1-9]-[a-z0-9-]+|chore/10-deployment|docs/11-submission|fix/(0[0-9]|1[0-1])-[a-z0-9-]+)$'

if [[ "$BRANCH" == "main" ]]; then
  echo "ERROR: Direct project work on 'main' is not permitted. Use a phase branch." >&2
  exit 1
fi

if [[ "$BRANCH" == "develop" ]]; then
  echo "ERROR: 'develop' branch is disallowed by PRD §5." >&2
  exit 1
fi

if [[ ! "$BRANCH" =~ $PATTERN ]]; then
  echo "ERROR: Branch '$BRANCH' does not match PRD §5 naming rules." >&2
  echo "Allowed: chore/00-foundation, feature/01..09-*, chore/10-deployment, docs/11-submission, fix/NN-*" >&2
  exit 1
fi

echo "PASS branch policy: $BRANCH"
