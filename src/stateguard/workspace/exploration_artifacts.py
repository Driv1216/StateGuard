"""Immutable storage for exploration runs, beside verification runs."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from pydantic import TypeAdapter

from stateguard.contracts.common import ExplorationRunId
from stateguard.contracts.identity import canonical_json
from stateguard.explorer.contracts import ExplorationRun

EXPLORATIONS_RELATIVE_DIRECTORY = Path(".stateguard/explorations")
_RUN_ID_ADAPTER = TypeAdapter(ExplorationRunId)


class InvalidExplorationRunIdError(ValueError):
    """A caller supplied a non-canonical exploration run ID."""


class ExplorationRunNotFoundError(ValueError):
    """The requested exploration run does not exist."""


class ExplorationRunArtifactError(ValueError):
    """A stored exploration run is invalid."""


def _validated_run_id(run_id: str) -> ExplorationRunId:
    try:
        return _RUN_ID_ADAPTER.validate_python(run_id)
    except ValueError as exc:
        raise InvalidExplorationRunIdError("invalid exploration run ID") from exc


def _directory(repository_root: Path, *, create: bool) -> Path:
    directory = repository_root / EXPLORATIONS_RELATIVE_DIRECTORY
    for path in (directory.parent, directory):
        if path.is_symlink():
            raise ExplorationRunArtifactError("refusing to use symlinked exploration storage")
        if create:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name == "posix":
                os.chmod(path, 0o700)
    return directory


def write_exploration_run(repository_root: Path, artifact: ExplorationRun) -> Path:
    """Publish one completed run atomically. An existing run is never replaced."""

    directory = _directory(repository_root, create=True)
    final = directory / artifact.run_id
    if final.exists() or final.is_symlink():
        raise FileExistsError("exploration run ID already exists")
    staging = Path(tempfile.mkdtemp(prefix=f".{artifact.run_id}.", suffix=".tmp", dir=directory))
    try:
        staged = staging / "run.json"
        descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(canonical_json(artifact) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if _load(staged) != artifact:
            raise ExplorationRunArtifactError("staged exploration run differs from its source")
        os.rename(staging, final)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return final / "run.json"


def _load(path: Path) -> ExplorationRun:
    if path.is_symlink() or not path.is_file():
        raise ExplorationRunArtifactError("exploration run artifact is missing")
    try:
        return ExplorationRun.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExplorationRunArtifactError("invalid StateGuard exploration run") from exc


def load_exploration_run(repository_root: Path, run_id: str) -> ExplorationRun:
    selected = _validated_run_id(run_id)
    directory = _directory(repository_root, create=False) / selected
    if directory.is_symlink():
        raise ExplorationRunArtifactError("refusing to use a symlinked exploration run")
    if not directory.is_dir():
        raise ExplorationRunNotFoundError("exploration run does not exist")
    run = _load(directory / "run.json")
    if run.run_id != selected:
        raise ExplorationRunArtifactError("exploration directory and artifact identities differ")
    return run


def list_exploration_runs(repository_root: Path) -> tuple[ExplorationRun, ...]:
    directory = _directory(repository_root, create=False)
    if not directory.is_dir():
        return ()
    runs = [
        load_exploration_run(repository_root, item.name)
        for item in directory.iterdir()
        if not item.name.startswith(".")
    ]
    return tuple(sorted(runs, key=lambda item: (item.completed_at, item.run_id), reverse=True))
