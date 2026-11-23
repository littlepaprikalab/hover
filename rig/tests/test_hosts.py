"""QemuHost picks the root-owned fo-link copy when it is installed (docs/06, "Cutting the link")."""

from pathlib import Path

import pytest

from rig import hosts


def test_uses_installed_copy_when_present(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    installed = tmp_path / "fo-link"
    installed.write_text("#!/bin/sh\n")
    monkeypatch.setattr(hosts, "INSTALLED_LINK_SCRIPT", installed)
    assert hosts.QemuHost(nodes_dir=tmp_path).link_script == installed


def test_falls_back_to_repo_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hosts, "INSTALLED_LINK_SCRIPT", tmp_path / "missing")
    assert hosts.QemuHost(nodes_dir=tmp_path).link_script == hosts.ROOT / "scripts" / "fo-link.sh"


def test_explicit_script_wins(tmp_path: Path) -> None:
    mine = tmp_path / "mine.sh"
    assert hosts.QemuHost(nodes_dir=tmp_path, link_script=mine).link_script == mine
