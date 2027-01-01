"""Path confinement tests (infrastructure layer and catalogued audit runner)."""

from __future__ import annotations

import os

import pytest

from ms03_data_engineering.domain.errors import UnsafePathError
from ms03_data_engineering.infrastructure.paths import resolve_confined


@pytest.mark.parametrize(
    "relative",
    ["", "/etc/passwd", "../secret", "a/../../b", "a\\b", "C:/Windows", "C:\\Windows", "a/\x00b"],
)
def test_unsafe_relative_paths_rejected(tmp_path, relative):
    with pytest.raises(UnsafePathError):
        resolve_confined(tmp_path, relative)


def test_confined_path_accepted(tmp_path):
    (tmp_path / "a").mkdir()
    assert resolve_confined(tmp_path, "a/b.json") == (tmp_path / "a" / "b.json").resolve()


def test_symlink_components_rejected(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "r.json").write_text("{}", encoding="utf-8")
    try:
        os.symlink(outside, root / "escape", target_is_directory=True)
        os.symlink(root / "x", root / "inner_link")
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links not supported on this platform/user")
    with pytest.raises(UnsafePathError):
        resolve_confined(root, "escape/r.json")
    with pytest.raises(UnsafePathError):
        resolve_confined(root, "inner_link")
