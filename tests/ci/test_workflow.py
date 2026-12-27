from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from stateguard.ci.workflow import WORKFLOW, render_workflow, write_workflow


def test_workflow_is_valid_yaml_and_only_names_secrets() -> None:
    document = yaml.safe_load(render_workflow("apps/shop", ["B_KEY", "A_KEY", "B_KEY"]))
    steps = document["jobs"]["payments"]["steps"]
    gate = steps[-1]

    assert document["permissions"] == {"contents": "read"}
    assert gate["with"] == {"project": "apps/shop", "explore-depth": "3"}
    assert gate["env"] == {"A_KEY": "${{ secrets.A_KEY }}", "B_KEY": "${{ secrets.B_KEY }}"}


def test_workflow_lands_in_the_git_root_and_is_never_replaced(tmp_path: Path) -> None:
    project = tmp_path / "apps" / "shop"
    project.mkdir(parents=True)
    (tmp_path / ".git").mkdir()
    (project / "requirements.txt").write_text("fastapi\n", encoding="utf-8")

    target = write_workflow(project, [])
    text = target.read_text(encoding="utf-8")
    assert target == tmp_path / WORKFLOW
    gate = yaml.safe_load(text)["jobs"]["payments"]["steps"][-1]
    assert gate["with"]["project"] == "apps/shop"
    assert gate["with"]["requirements"] == "apps/shop/requirements.txt"
    assert "env" not in gate

    with pytest.raises(FileExistsError):
        write_workflow(project, ["NEW_KEY"])
    assert target.read_text(encoding="utf-8") == text


def test_workflow_needs_a_git_checkout_and_stays_inside_it(tmp_path: Path) -> None:
    project = tmp_path / "repository"
    project.mkdir()
    with pytest.raises(ValueError, match="git checkout"):
        write_workflow(project, [])

    outside = tmp_path / "outside"
    outside.mkdir()
    (project / ".git").mkdir()
    (project / ".github").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="outside"):
        write_workflow(project, [])
    assert list(outside.iterdir()) == []
