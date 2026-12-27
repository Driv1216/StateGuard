"""Generate a GitHub Actions workflow that runs the release gate on pull requests."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from stateguard import __version__

WORKFLOW = Path(".github/workflows/stateguard.yml")


def git_root(project: Path) -> Path | None:
    """The folder GitHub reads workflows from, or None outside a git checkout."""

    root = project.resolve(strict=True)
    return next((item for item in (root, *root.parents) if (item / ".git").exists()), None)


def render_workflow(
    project: str, secret_names: Iterable[str], requirements: str | None = None
) -> str:
    """Build the workflow text. It names secrets and never holds a value."""

    names = sorted(set(secret_names))
    lines = [
        "name: StateGuard",
        "",
        "on:",
        "  pull_request:",
        "",
        "permissions:",
        "  contents: read",
        "",
        "jobs:",
        "  payments:",
        "    runs-on: ubuntu-latest",
        "    timeout-minutes: 15",
        "    steps:",
        "      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
        "        with:",
        "          persist-credentials: false",
        f"      - uses: Driv1216/StateGuard@v{__version__}",
        "        with:",
        f"          project: {json.dumps(project)}",
    ]
    if requirements is not None:
        lines.append(f"          requirements: {json.dumps(requirements)}")
    lines.append('          explore-depth: "3"')
    if names:
        lines.append("        # Add these as repository secrets. Use test values, never live ones.")
        lines.append("        env:")
        lines.extend(f"          {name}: ${{{{ secrets.{name} }}}}" for name in names)
    return "\n".join(lines) + "\n"


def write_workflow(project: Path, secret_names: Iterable[str]) -> Path:
    """Create the workflow. An existing file is never replaced."""

    root = git_root(project)
    if root is None:
        raise ValueError("the project is not inside a git checkout")
    relative = project.resolve(strict=True).relative_to(root).as_posix()
    requirements = project / "requirements.txt"
    text = render_workflow(
        relative,
        secret_names,
        requirements.resolve().relative_to(root).as_posix() if requirements.is_file() else None,
    )
    target = root / WORKFLOW
    if not target.parent.resolve().is_relative_to(root):
        raise ValueError("the workflows folder points outside the git checkout")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as handle:
        handle.write(text)
    return target
