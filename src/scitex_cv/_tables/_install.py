"""Import RapidTable: from a read-only installation, and without usage events.

``rapid_table`` creates an empty ``models`` folder beside its own code when it
is imported, also when the caller brings the model files. In a container whose
packages are mounted read-only that import fails, although nothing would ever
be put there: :mod:`._models` names every file.

``rapid_table`` and ``rapidocr`` load ``onnxruntime``, whose official Linux
wheels send usage events to Microsoft unless ``ORT_DISABLE_TELEMETRY`` is set
before they are loaded. Reading a table must not contact anybody.
"""

import errno
import importlib
import importlib.util
import os
import threading
from contextlib import contextmanager
from pathlib import Path

#: What creating a folder says when the place cannot be written to.
_NOT_WRITABLE = {errno.EROFS, errno.EACCES, errno.EPERM}
_LOCK = threading.Lock()


@contextmanager
def _may_stay_missing(folder: Path):
    """While open, failing to create exactly *folder* in a place without write access is not an error."""
    create = Path.mkdir

    def mkdir(self, *args, **kwargs):
        try:
            return create(self, *args, **kwargs)
        except OSError as error:
            if self != folder or error.errno not in _NOT_WRITABLE:
                raise

    with _LOCK:
        Path.mkdir = mkdir
        try:
            yield
        finally:
            Path.mkdir = create


def import_rapid_table():
    """The ``rapid_table`` module; ``ImportError`` when it is not installed.

    Switches ``onnxruntime``'s usage events off first, unless the caller's
    environment says otherwise.
    """
    os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
    spec = importlib.util.find_spec("rapid_table")
    if spec is None or not spec.origin:
        raise ImportError("rapid_table is not installed")
    with _may_stay_missing(Path(spec.origin).resolve().parent / "models"):
        return importlib.import_module("rapid_table")
