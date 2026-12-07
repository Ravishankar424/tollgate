"""Standalone zero-dependency test runner (also compatible with pytest on test_tollgate.py)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.test_tollgate import ALL_TESTS  # noqa: E402


def main() -> int:
    passed = 0
    t0 = time.time()
    for name, fn in ALL_TESTS:
        fn()
        passed += 1
        print(f"PASS {name}")
    elapsed = time.time() - t0
    print(f"\n{passed}/{len(ALL_TESTS)} tests passed in {elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
