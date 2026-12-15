#!/bin/bash
# Refresh the report inside the canonical private Gmail Handler repository.
# No second clone, Git commits, pushes, or public publishing.
set -euo pipefail

PROJ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJ"
./.venv/bin/python scripts/ops/build_site.py
echo "publish_site: refreshed local site/index.html"
