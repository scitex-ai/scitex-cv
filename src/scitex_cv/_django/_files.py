"""Keep hosted film and sidecar handles inside the authorized workspace."""

import errno
import json
import os
from contextlib import contextmanager, nullcontext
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
from ._film_list import film_duration, film_name_parts

_FILM_SCAN_LIMIT = 20_000
_MAX_LIST_SIDECAR_BYTES = 1024 * 1024


@contextmanager
def _project_root(root):
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise CapabilityUnavailable("This system cannot open project films safely.")
    try:
        project = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise AccessError("Project folder cannot be a symbolic link.", 403) from exc
        raise
    try:
        yield project
    finally:
        os.close(project)


def _project_folder(project, path):
    return (
        open_folder_below(project, path.as_posix())
        if path.parts
        else nullcontext(project)
    )


@contextmanager
def open_project_film(root, name):
    """Open a regular MP4 and keep its parent directory open for sidecar I/O."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\0" in name:
        raise AccessError("Choose a film within this project.", 403)
    if path.suffix.lower() != ".mp4":
        raise FileNotFoundError("Film not found.")
    with _project_root(root) as project, _open_film_below(project, path) as film:
        yield film


@contextmanager
def _open_film_below(project, path):
    with (
        _project_folder(project, path.parent) as parent,
        open_file_below(parent, path.name) as source,
    ):
        yield ProjectFilm(parent, source, path)


def _read_list_sidecar(parent, name, missing):
    try:
        with open_file_below(parent, name) as source:
            if os.fstat(source.fileno()).st_size <= _MAX_LIST_SIDECAR_BYTES:
                raw = source.read(_MAX_LIST_SIDECAR_BYTES + 1)
                if len(raw) <= _MAX_LIST_SIDECAR_BYTES:
                    return json.loads(raw)
    except FileNotFoundError:
        return missing
    except (AccessError, OSError, RecursionError, ValueError):
        pass
    return None


def describe_films(root, names):
    """Read titles, note counts and MP4 headers using project-safe handles."""
    results = []
    with _project_root(root) as project:
        for name in names:
            try:
                with _open_film_below(project, PurePosixPath(name)) as film:
                    results.append(film.description(name))
            except (AccessError, FileNotFoundError, PermissionError):
                continue
    return results


def project_films(root):
    """Return the sorted MP4 names and whether the scan was cut short."""
    films = []
    inspected = 0
    truncated = False
    pending = [PurePosixPath()]
    with _project_root(root) as project:
        while pending and not truncated:
            path = pending.pop()
            try:
                with (
                    _project_folder(project, path) as folder,
                    os.scandir(folder) as entries,
                ):
                    for entry in entries:
                        # Count all entries, including folders, to bound folder-only scans.
                        if inspected == _FILM_SCAN_LIMIT:
                            truncated = True
                            break
                        inspected += 1
                        try:
                            entry.name.encode("utf-8")
                        except UnicodeEncodeError:
                            continue
                        relative = path / entry.name
                        if entry.is_dir(follow_symlinks=False):
                            if not entry.name.startswith(".") and (
                                entry.name != "node_modules"
                            ):
                                pending.append(relative)
                        elif relative.suffix.lower() == ".mp4" and entry.is_file(
                            follow_symlinks=False
                        ):
                            films.append(relative.as_posix())
            except (AccessError, FileNotFoundError, PermissionError):
                # A folder may disappear, become a link, or be unreadable.
                continue
    return sorted(films, key=lambda name: (name.casefold(), name)), truncated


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
        # Apply the host umask and this directory's default ACL and group.
        temporary = f".film-notes-{uuid4().hex}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(temporary, flags, 0o666, dir_fd=self.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as target:
                if os.geteuid() == 0:
                    owner = os.fstat(self.parent)
                    os.fchown(fd, owner.st_uid, owner.st_gid)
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

    def display_title(self, name):
        stem = PurePosixPath(self.name).stem
        for suffix in (".film.json", ".json"):
            details = _read_list_sidecar(self.parent, stem + suffix, {})
            if isinstance(details, dict):
                title = details.get("title")
                if isinstance(title, str) and title.strip():
                    return (
                        title.strip().encode("utf-8", errors="replace").decode("utf-8")
                    )
        (_, base, _), _ = film_name_parts(name)
        return base.replace("_", " ")

    def description(self, name):
        records = _read_list_sidecar(self.parent, self.sidecar, [])
        open_count = None
        if isinstance(records, list):
            open_count = sum(
                isinstance(record, dict) and record.get("state") == "open"
                for record in records
            )
        return {
            "name": name,
            "title": self.display_title(name),
            "duration": film_duration(self.source),
            "open_count": open_count,
        }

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
                allow_delete=True,
            )
