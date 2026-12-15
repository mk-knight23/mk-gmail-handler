#!/bin/bash
# Rebuild the public report site and push it to GitHub Pages.
#
#   ./scripts/ops/publish_site.sh
#
# Skipped cleanly when nothing changed (no empty commits).
set -euo pipefail

PROJ="/Users/mkazi/mk-gmail-handler"
REPORT="/Users/mkazi/mk-gmail-handler-report"

cd "$PROJ"
./.venv/bin/python scripts/ops/build_site.py

cp "$PROJ/site/index.html" "$REPORT/index.html"

cd "$REPORT"
git add index.html
if git diff --cached --quiet; then
  echo "publish_site: no changes"
  exit 0
fi
git -c user.name="Kazi Musharraf" -c user.email="teachdeepseek@gmail.com" \
    commit -q -m "Report update $(date '+%Y-%m-%d %H:%M')"
git push -q origin gh-pages
echo "publish_site: pushed $(date '+%Y-%m-%d %H:%M')"
