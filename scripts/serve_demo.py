"""Serve the dashboard for one stage of the ticketing demo, from a temporary copy."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from demo_merchant import copy_merchant, enter_stage

from stateguard.cli.main import main as stateguard


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("vulnerable", "naive_fix", "hardened"))
    parser.add_argument("--port", default="8765")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        merchant = copy_merchant(Path(temporary))
        enter_stage(merchant, args.stage)
        return stateguard(["serve", str(merchant), "--port", args.port])


if __name__ == "__main__":
    sys.exit(main())
