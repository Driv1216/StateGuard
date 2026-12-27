"""Record the public demo from real StateGuard runs on the bundled ticketing merchant.

The three stages of the example run one after another in one private copy. Each answer is
saved exactly as the local control API would send it. The published dashboard only reads
these files, so it executes nothing.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from demo_merchant import REPOSITORY, SECRETS, copy_merchant, enter_stage
from pydantic import BaseModel

from stateguard.jobs.contracts import JobListV1

OUTPUT = REPOSITORY / "dashboard" / "recorded" / "api" / "v1"


def save(name: str, model: BaseModel) -> None:
    path = OUTPUT / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(model.model_dump_json() + "\n", encoding="utf-8")


def main() -> None:
    shutil.rmtree(OUTPUT, ignore_errors=True)
    with tempfile.TemporaryDirectory() as temporary:
        merchant = copy_merchant(Path(temporary))
        for stage in ("vulnerable", "naive_fix", "hardened"):
            control = enter_stage(merchant, stage)
            run = control.verify()
            save(f"runs/{run.run_id}", run)
            save(f"runs/{run.run_id}/report", control.report_run(run.run_id))
            exploration = control.explore(max_depth=3, keep_going=True)
            save(f"explorations/{exploration.run_id}", exploration)
            # Taken now, while the files still match the run.
            save(
                f"explorations/{exploration.run_id}/sources",
                control.exploration_sources(exploration.run_id),
            )
            print(f"{stage}: {run.summary.verified_fail} failed, {exploration.outcome.value}")
        save("project", control.project_setup())
        save("semantics", control.semantic_snapshot())
        save("graph", control.current_graph())
        save("runs", control.list_runs())
        save("runs/latest", control.report_latest_run())
        save("explorations", control.list_explorations())
        save("jobs", JobListV1())
        run_ids = [item.run_id for item in control.list_runs().runs]
        for base in run_ids:
            for current in run_ids:
                if base != current:
                    save(f"runs/{base}/compare/{current}", control.compare_runs(base, current))
        _refuse_private_content(temporary)


def _refuse_private_content(temporary: str) -> None:
    """The recording is public, so it must hold no test secret or local path."""

    forbidden = (*SECRETS.values(), temporary, str(Path.home()))
    for path in OUTPUT.rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        json.loads(text)
        if any(value in text for value in forbidden):
            sys.exit(f"{path.name} contains a test secret or a local path")


if __name__ == "__main__":
    main()
