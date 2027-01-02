"""Keep hosted film and sidecar handles inside the authorized workspace."""

import errno
import os
from contextlib import ExitStack, contextmanager
from pathlib import PurePosixPath
from uuid import uuid4

try:
    from scitex_sdk.files_below import open_file_below, open_folder_below
    from scitex_sdk.host import AccessError, CapabilityUnavailable
except ImportError as exc:
    raise ImportError("Install scitex-cv[app] with Python 3.10 or newer.") from exc

from .._film._notes import (
    _locked_directory,
    apply_change,
    decode_records,
    encode_records,
    records_for_version,
    stream_version,
)


@contextmanager
def open_project_film(root, name):
    """Open a regular MP4 and keep its parent directory open for sidecar I/O."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\0" in name:
        raise AccessError("Choose a film within this project.", 403)
    if path.suffix.lower() != ".mp4":
        raise FileNotFoundError("Film not found.")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise CapabilityUnavailable("This system cannot open project films safely.")
    try:
        project = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise AccessError("Project folder cannot be a symbolic link.", 403) from exc
        raise
    with ExitStack() as stack:
        stack.callback(os.close, project)
        parent = project
        if len(path.parts) > 1:
            parent = stack.enter_context(
                open_folder_below(project, path.parent.as_posix())
            )
        source = stack.enter_context(open_file_below(parent, path.name))
        yield ProjectFilm(parent, source, path)


class ProjectFilm:
    """A film stream with its sidecar resolved against the same open parent."""

    def __init__(self, parent, source, path):
        self.parent = parent
        self.source = source
        self.name = path.name
        self.sidecar = path.with_suffix(".notes.json").name

    def _read(self):
        try:
            with open_file_below(self.parent, self.sidecar) as source:
                return decode_records(source, self.sidecar)
        except FileNotFoundError:
            return []

    def _write(self, records):
        # Preserve private sidecar permissions, including on the temporary file.
        temporary = f".film-notes-{uuid4().hex}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(temporary, flags, 0o600, dir_fd=self.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as target:
                target.write(encode_records(records))
            os.replace(
                temporary, self.sidecar, src_dir_fd=self.parent, dst_dir_fd=self.parent
            )
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=self.parent)
            except FileNotFoundError:
                pass
            raise

    def current(self):
        return records_for_version(self._read(), stream_version(self.source))

    def change(self, change, *, by, before_write):
        with _locked_directory(self.parent):
            return apply_change(
                change,
                stream_version(self.source),
                self._read,
                self._write,
                by=by,
                before_write=before_write,
            )
