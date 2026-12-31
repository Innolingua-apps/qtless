"""The IDE's workspace: files under one root directory, and nothing outside it.

Paths are relative to the root, with "/" separators. A path is refused when it is absolute, has
a ".." part, or resolves (symlinks followed) outside the root. Files are text in the types the
IDE edits, at most MAX_BYTES. Writes are atomic (a temporary file, then a rename), and a write
that names the mtime the file had when it was read is refused if the file changed since. An mtime
is a string of nanoseconds, a token to send back: as a JSON number it would lose its last digits
in a browser (above 2**53), and every save would look stale. Delete
moves the entry into TRASH at the root, which the API itself does not show or touch.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path, PurePosixPath

TYPES = (".ipynb", ".qasm", ".json", ".md", ".txt")
MAX_BYTES = 5 * 2**20
TRASH = ".trash"


class FsError(Exception):
    """A refused request, with the HTTP status it answers with and any extra fields."""

    def __init__(self, msg: str, status: int = 400, **extra):
        super().__init__(msg)
        self.status, self.extra = status, extra


class Workspace:
    def __init__(self, root: str | os.PathLike):
        root = Path(root).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        self.root = root.resolve()

    # -- paths -----------------------------------------------------------------------------
    def path(self, rel: str) -> Path:
        """The absolute path for `rel`, refused unless it resolves inside the root. The path is
        returned unresolved, so a rename or delete acts on a symlink, not on what it points to."""
        if not isinstance(rel, str) or "\0" in rel or "\\" in rel:
            raise FsError("a path is a string with / separators")
        p = PurePosixPath(rel)
        if p.is_absolute():
            raise FsError(f"{rel}: paths are relative to the workspace")
        if ".." in p.parts:
            raise FsError(f"{rel}: '..' is not allowed in a path")
        if p.parts and p.parts[0] == TRASH:
            raise FsError(f"{rel}: the trash is not part of the workspace")
        full = self.root / p
        real = full.resolve()
        if real != self.root and self.root not in real.parents:
            raise FsError(f"{rel}: resolves outside the workspace")
        return full

    def rel(self, full: Path) -> str:
        return full.relative_to(self.root).as_posix()

    def _file(self, rel: str) -> Path:
        full = self.path(rel)
        if full.suffix.lower() not in TYPES:
            raise FsError(f"{rel}: only {' '.join(TYPES)} files", 415)
        return full

    def _entry(self, full: Path) -> dict:
        st = full.stat()
        kind = "dir" if full.is_dir() else "file"
        out = {"name": full.name, "path": self.rel(full), "type": kind, "mtime": str(st.st_mtime_ns)}
        if kind == "file":
            out["size"] = st.st_size
        return out

    # -- operations ------------------------------------------------------------------------
    def list(self, rel: str = "") -> dict:
        """The folder's subfolders and workspace files, folders first, by name."""
        full = self.path(rel)
        if not full.is_dir():
            raise FsError(f"{rel}: no such folder", 404)
        entries = []
        for child in full.iterdir():
            if child.name.startswith("."):
                continue  # the trash, temporary files and other hidden entries
            try:
                self.path(self.rel(child))
            except FsError:
                continue  # a symlink out of the workspace
            if child.is_dir() or (child.is_file() and child.suffix.lower() in TYPES):
                entries.append(self._entry(child))
        entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
        return {"path": self.rel(full) if full != self.root else "", "entries": entries}

    def read(self, rel: str) -> dict:
        full = self._file(rel)
        if not full.is_file():
            raise FsError(f"{rel}: no such file", 404)
        st = full.stat()
        if st.st_size > MAX_BYTES:
            raise FsError(f"{rel}: larger than {MAX_BYTES // 2**20} MB", 413)
        try:
            text = full.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise FsError(f"{rel}: not UTF-8 text", 415) from None
        return {"path": self.rel(full), "text": text, "mtime": str(st.st_mtime_ns), "size": st.st_size}

    def write(self, rel: str, text: str, mtime: str | None = None, overwrite: bool = False) -> dict:
        """Write `text` atomically. An existing file needs the mtime it was read at (409 with the
        current one when it changed since) or overwrite=True (Save as onto a file)."""
        full = self._file(rel)
        if not isinstance(text, str):
            raise FsError("text must be a string")
        data = text.encode("utf-8")
        if len(data) > MAX_BYTES:
            raise FsError(f"{rel}: larger than {MAX_BYTES // 2**20} MB", 413)
        if not full.parent.is_dir():
            raise FsError(f"{rel}: no such folder", 404)
        if full.is_dir():
            raise FsError(f"{rel}: is a folder", 409)
        if full.exists() and not overwrite:
            now = str(full.stat().st_mtime_ns)
            if mtime is None:
                raise FsError(f"{rel}: already exists", 409, exists=True, mtime=now)
            if str(mtime) != now:
                raise FsError(f"{rel}: changed since it was read", 409, stale=True, mtime=now)
        fd, tmp = tempfile.mkstemp(prefix=f".{full.name}.", suffix=".tmp", dir=full.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, full)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return self._entry(full)

    def mkdir(self, rel: str) -> dict:
        full = self.path(rel)
        if full == self.root or full.exists():
            raise FsError(f"{rel}: already exists", 409, exists=True)
        full.mkdir(parents=True)
        return self._entry(full)

    def rename(self, rel: str, to: str) -> dict:
        src, dst = self.path(rel), self.path(to)
        if src == self.root or not src.exists():
            raise FsError(f"{rel}: no such file or folder", 404)
        if src.is_file():
            self._file(rel), self._file(to)  # a file keeps to the workspace's types
        if dst.exists():
            raise FsError(f"{to}: already exists", 409, exists=True)
        if src.is_dir() and (dst == src or src in dst.parents):
            raise FsError(f"{to}: a folder cannot move into itself")
        if not dst.parent.is_dir():
            raise FsError(f"{to}: no such folder", 404)
        src.rename(dst)
        return self._entry(dst)

    def copy(self, rel: str, to: str | None = None) -> dict:
        """Copy a file; without `to`, to `<name> copy<ext>` (then `copy 2`, ...) beside it."""
        if self.path(rel).is_dir():
            raise FsError(f"{rel}: a folder is not copied")
        src = self._file(rel)
        if not src.is_file():
            raise FsError(f"{rel}: no such file", 404)
        if src.stat().st_size > MAX_BYTES:
            raise FsError(f"{rel}: larger than {MAX_BYTES // 2**20} MB", 413)
        if to is None:
            dst, k = src.with_name(f"{src.stem} copy{src.suffix}"), 1
            while dst.exists():
                k += 1
                dst = src.with_name(f"{src.stem} copy {k}{src.suffix}")
        else:
            dst = self._file(to)
            if dst.exists():
                raise FsError(f"{to}: already exists", 409, exists=True)
            if not dst.parent.is_dir():
                raise FsError(f"{to}: no such folder", 404)
        shutil.copyfile(src, dst)
        return self._entry(dst)

    def delete(self, rel: str) -> dict:
        """Move the file or folder into the trash, under a timestamped name."""
        full = self.path(rel)
        if full == self.root:
            raise FsError("the workspace itself cannot be deleted")
        if not full.exists():
            raise FsError(f"{rel}: no such file or folder", 404)
        trash = self.root / TRASH
        trash.mkdir(exist_ok=True)
        dst = trash / f"{time.strftime('%Y%m%d-%H%M%S')}-{full.name}"
        k = 1
        while dst.exists():
            k += 1
            dst = trash / f"{time.strftime('%Y%m%d-%H%M%S')}-{k}-{full.name}"
        full.rename(dst)
        return {"path": rel, "trash": dst.relative_to(self.root).as_posix()}
