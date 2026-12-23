"""Single-command safe fixture verification for MK Gmail Handler."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    sec = subprocess.run(["bash", "scripts/security_check.sh"], cwd=str(ROOT))
    if sec.returncode != 0:
        return sec.returncode
    py = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=str(ROOT))
    return py.returncode


if __name__ == "__main__":
    raise SystemExit(main())
