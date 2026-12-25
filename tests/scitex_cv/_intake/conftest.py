"""Real folders, real PDFs and a real HTTP server in place of the OCR model.

No mocks (PA-306). ``ssh`` is a setting of the intake, and the tests set it to a
small shell script that runs the far command on this machine.
"""

import base64
import json
import os
import socket
import struct
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pymupdf = pytest.importorskip("pymupdf")
yaml = pytest.importorskip("yaml")

LAYOUT = json.dumps([{"label": "Text", "bbox": "1 2 3 4", "count": 10}])


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _size(body: dict) -> tuple:
    """Width and height of the image that was sent."""
    url = body["messages"][0]["content"][0]["image_url"]["url"]
    return struct.unpack(">II", base64.b64decode(url.split(",")[1])[16:24])


class OcrServer:
    """Answers like a llama-server. ``whole`` and ``band`` are the answers."""

    def __init__(self):
        self.whole = "<p>Invoice</p><p>2026-01-05</p>"
        self.band = "<p>Invoice from a band</p>"
        self.code = 200
        self.delay = 0.0
        #: Applied to square pages only, see ``make_pdf(square=...)``.
        self.square_code = 200
        self.square_delay = 0.0
        self.requests = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.requests += 1
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                width, height = _size(body)
                square = abs(width - height) < 3
                time.sleep(outer.square_delay if square else outer.delay)
                # A page of the tests is upright, a band of it lies on its side.
                text = outer.band if width > height + 3 else outer.whole
                answer = json.dumps(
                    {
                        "choices": [{"message": {"content": text}}],
                        "usage": {"prompt_tokens": 7},
                    }
                ).encode()
                try:
                    self.send_response(outer.square_code if square else outer.code)
                    self.end_headers()
                    self.wfile.write(answer)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1/chat/completions"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def ocr():
    server = OcrServer()
    yield server
    server.close()


@pytest.fixture
def make_pdf():
    """``make_pdf(path, pages, text)``: scanned-looking pages, or a text layer.
    ``square`` is the index of a page the server can be told to choke on."""

    def make(path, pages=1, text=None, age=3600.0, mark=1, square=None):
        with pymupdf.open() as document:
            for number in range(pages):
                tall = 300 if number == square else 400
                page = document.new_page(width=300, height=tall)
                if text:
                    page.insert_text((30, 60), text)
                else:
                    box = pymupdf.Rect(20, 20, 200 + mark, 200 + number)
                    page.draw_rect(box, fill=(0, 0, 0))
            path.parent.mkdir(parents=True, exist_ok=True)
            document.save(str(path))
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    yield make


@pytest.fixture
def far_shell(tmp_path):
    """Stands where ssh would: ``<script> <host> <command>``."""
    script = tmp_path / "far-shell"
    # A banner on stdout would damage a tar stream, so only listings get one.
    script.write_text(
        "#!/bin/sh\n"
        'case "$2" in *find*) echo "a login banner";; esac\n'
        'exec sh -c "$2"\n'
    )
    script.chmod(0o755)
    return str(script)


@pytest.fixture
def configure(tmp_path, ocr):
    """Write settings and load them. Keywords replace top-level keys."""
    from scitex_cv._intake._config import load_config

    def make(**changes):
        inbox = tmp_path / "inbox"
        inbox.mkdir(exist_ok=True)
        intake = {
            "root": str(tmp_path / "scans"),
            # 0: taken at first sight. The waiting has tests of its own.
            "sources": [{"name": "local", "path": str(inbox), "min_age_seconds": 0}],
            "ocr": {"endpoint": ocr.url},
            **changes,
        }
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump({"intake": intake}), encoding="utf-8")
        return load_config(path)

    return make


@pytest.fixture
def said():
    """Collects progress lines: pass ``said.append`` as ``say``."""
    return []


@pytest.fixture
def small_disk():
    """``with small_disk(bytes):`` no file may grow beyond that, as on a disk
    that is full: a real failed write, set by the kernel for this process."""
    resource = pytest.importorskip("resource")

    @contextmanager
    def limit(size):
        soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, hard))
        try:
            yield
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))

    yield limit
