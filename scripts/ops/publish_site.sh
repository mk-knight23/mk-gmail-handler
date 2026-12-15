#!/bin/bash
# Rebuild the report and publish it to GitHub Pages from THIS repository.
# Pages source: branch main, folder /docs  →  https://mk-knight23.github.io/mk-gmail-handler/
set -euo pipefail

PROJ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJ"
./.venv/bin/python scripts/ops/build_site.py

git add site/index.html docs/index.html
if git diff --cached --quiet; then
  echo "publish_site: no changes"
  exit 0
fi
git -c user.name="Kazi Musharraf" -c user.email="teachdeepseek@gmail.com" \
    commit -q -m "report: refresh $(date '+%Y-%m-%d %H:%M')"
git push -q origin main
echo "publish_site: pushed $(date '+%Y-%m-%d %H:%M')"
