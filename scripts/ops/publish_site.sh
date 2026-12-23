#!/bin/bash
# Rebuild the static report site. Pass --push to explicitly commit and push to GitHub Pages.
set -euo pipefail

PROJ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJ"
./.venv/bin/python scripts/ops/build_site.py

if [ "${1:-}" != "--push" ]; then
  echo "publish_site: local build complete (auto-push disabled; pass --push to publish)"
  exit 0
fi

git add site/index.html docs/index.html
if git diff --cached --quiet; then
  echo "publish_site: no changes"
  exit 0
fi
git commit -q -m "report: refresh $(date '+%Y-%m-%d %H:%M')"
git push -q origin main
echo "publish_site: pushed $(date '+%Y-%m-%d %H:%M')"
