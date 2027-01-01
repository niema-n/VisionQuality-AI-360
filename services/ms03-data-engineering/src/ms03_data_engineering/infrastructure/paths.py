"""Path confinement: every file access goes through :func:`resolve_confined`."""

from __future__ import annotations

from pathlib import Path, PurePosixPath, PureWindowsPath

from ms03_data_engineering.domain.errors import UnsafePathError


def check_relative(relative: str) -> PurePosixPath:
    """Reject anything that is not a plain relative POSIX path (absolute, drive, ``..``, backslash, empty)."""
    if not relative or "\\" in relative or "\x00" in relative:
        raise UnsafePathError(f"invalid relative path: {relative!r}")
    posix = PurePosixPath(relative)
    if posix.is_absolute() or PureWindowsPath(relative).drive or ".." in posix.parts:
        raise UnsafePathError(f"path must be relative and confined: {relative!r}")
    return posix


def resolve_confined(root: Path, relative: str) -> Path:
    """Join ``relative`` to ``root`` and guarantee the result stays inside ``root``.

    Symbolic links are refused on every component below the root, even if they point inside it.
    """
    posix = check_relative(relative)
    base = root.resolve()
    current = base
    for part in posix.parts:
        current = current / part
        if current.is_symlink():
            raise UnsafePathError(f"symbolic links are not allowed: {relative!r}")
    resolved = current.resolve()
    if not resolved.is_relative_to(base):
        raise UnsafePathError(f"path escapes its root: {relative!r}")
    return resolved
