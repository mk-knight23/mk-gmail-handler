#!/usr/bin/env python3
"""Project entry point.

Usage:  ./.venv/bin/python mk_gmail_handler.py <command> [options]
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
