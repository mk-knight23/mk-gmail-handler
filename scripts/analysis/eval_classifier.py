"""Classifier accuracy report over the labelled fixture set.

    ./.venv/bin/python scripts/analysis/eval_classifier.py [--verbose]

Prints overall accuracy, per-category accuracy and every mismatch.  Use this
to measure a classifier change instead of asserting it.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gmail_handler.classify import classify_fixture  # noqa: E402

CASES = ROOT / "tests" / "fixtures" / "emails" / "cases.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--cases", default=str(CASES))
    args = ap.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    total = correct = 0
    per = defaultdict(lambda: [0, 0])
    mismatches = []

    for c in cases:
        expect = c.get("expect_category")
        if not expect:
            continue
        got = classify_fixture(c).category
        total += 1
        per[expect][1] += 1
        if got == expect:
            correct += 1
            per[expect][0] += 1
        else:
            mismatches.append((c.get("name"), expect, got))

    print(f"cases: {total}   correct: {correct}   accuracy: {correct/total*100:.1f}%")
    for cat in sorted(per):
        ok, n = per[cat]
        print(f"  {cat:<28} {ok}/{n}")
    if mismatches:
        print("\nmismatches:")
        for name, exp, got in mismatches:
            print(f"  {name:<28} expected={exp:<28} got={got}")
    elif args.verbose:
        print("\nno mismatches")
    return 0


if __name__ == "__main__":
    sys.exit(main())
