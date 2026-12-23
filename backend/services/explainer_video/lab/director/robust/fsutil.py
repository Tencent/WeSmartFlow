"""File moves that survive macOS provenance protection.

On some Macs a process may rewrite a file another app created but may not rename or
delete it (EPERM). Runs started from one tool and resumed from another hit this on
every archive/move. These helpers try the normal atomic operation first and fall back
to copy-in-place, leaving the source emptied (or set to `empty`) instead of removed.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def move(src, dst, *, empty: bytes = b"") -> None:
    src, dst = Path(src), Path(dst)
    try:
        os.replace(src, dst)
        return
    except PermissionError:
        pass  # fall back below; other errors (missing source) are real
    with (
        src.open("rb") as a,
        dst.open("wb") as b,
    ):  # in-place rewrite is allowed where rename is not
        shutil.copyfileobj(a, b)
        b.flush()
        os.fsync(b.fileno())
    try:
        src.unlink()
    except OSError:
        src.write_bytes(empty)


def remove(path, *, empty: bytes = b"") -> None:
    path = Path(path)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        if path.exists():
            path.write_bytes(empty)


def tolerate_existing_dirs() -> None:
    """Make Path.mkdir(exist_ok=True) a no-op on an existing directory again.

    A file-operation shim injected into Python on some hosts routes Path.mkdir through
    a broker that raises FileExistsError even with exist_ok=True (and for existing
    parents with parents=True). Standard semantics are restored around it; directory
    creation itself still goes through whatever Path.mkdir is installed.
    """
    import pathlib

    original = pathlib.Path.mkdir
    if getattr(original, "_tolerates_existing", False):
        return

    def mkdir(self, mode=0o777, parents=False, exist_ok=False):
        if self.is_dir():
            if exist_ok:
                return
            raise FileExistsError(f"[Errno 17] File exists: {str(self)!r}")
        targets = [self]
        if parents:
            probe = self.parent
            while not probe.exists() and probe != probe.parent:
                targets.append(probe)
                probe = probe.parent
        for directory in reversed(targets):
            try:
                original(directory, mode)
            except FileExistsError:
                if not directory.is_dir():
                    raise

    mkdir._tolerates_existing = True
    pathlib.Path.mkdir = mkdir
