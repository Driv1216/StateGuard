"""Prove or score the unseen merchants with the reliability benchmark's own tools.

These merchants were written after two rounds of engine fixes and frozen before StateGuard
was run on them. The engine is not tuned to them afterwards.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "reliability"))

import cases  # noqa: E402

# Set before the tools below read them. Worker processes import this file again.
cases.ROOT = HERE
cases.MERCHANTS = HERE / "merchants"
cases.GROUND_TRUTH = HERE / "ground_truth.json"
cases.FROZEN = ("ground_truth.json", "run.py", "merchants")

import oracle  # noqa: E402
import score  # noqa: E402

if __name__ == "__main__":
    if sys.argv[1:2] == ["prove"]:
        sys.exit(oracle.main())
    sys.exit(score.main())
