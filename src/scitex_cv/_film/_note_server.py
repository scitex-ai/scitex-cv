"""Open the standalone film notes application on IPv4 loopback."""

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ._note_page import ASSETS, page, video_chunks, video_range
from ._notes import (
    MAX_NOTE_BYTES,
    NoteConflict,
    NoteDeleteDenied,
    NoteEditDenied,
    change_record,
    current_records,
    film_version,
)

_ASSET_TYPES = {
    "/film-notes.css": "text/css; charset=utf-8",
    "/film-notes.js": "text/javascript; charset=utf-8",
    "/film-notes-strings.js": "text/javascript; charset=utf-8",
    "/film-notes-markers.js": "text/javascript; charset=utf-8",
    "/film-notes-viewport.js": "text/javascript; charset=utf-8",
}


class FilmNotesServer(ThreadingHTTPServer):
    """Serve one explicitly selected film and its sidecar."""

    def __init__(self, film, *, port=0, author="", language="en"):
        self.film = Path(film).absolute()
        if self.film.suffix.lower() != ".mp4" or not self.film.is_file():
            raise ValueError("Choose an existing MP4 film.")
        self.author = author.strip()
        self.language = language
        super().__init__(("127.0.0.1", port), _FilmNotesHandler)

    @property
    def address(self):
        return f"127.0.0.1:{self.server_port}"

    @property
    def origin(self):
        return f"http://{self.address}"


class _FilmNotesHandler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def _headers(self, status, kind, length, **headers):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), str(value))
        self.end_headers()

    def _reply(self, body, kind="application/json", status=HTTPStatus.OK):
        if kind == "application/json":
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self._headers(status, kind, len(body))
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status, message):
        self._reply({"error": str(message)}, status=status)

    def _local(self):
        if self.headers.get("Host") == self.server.address:
            return True
        self._error(HTTPStatus.FORBIDDEN, "Use the local review address.")
        return False

    def _video(self):
        total = self.server.film.stat().st_size
        try:
            status, start, end = video_range(self.headers.get("Range"), total)
        except ValueError:
            self._headers(416, "video/mp4", 0, Content_Range=f"bytes */{total}")
            return
        headers = {"Accept_Ranges": "bytes"}
        if status == 206:
            headers["Content_Range"] = f"bytes {start}-{end - 1}/{total}"
        self._headers(status, "video/mp4", end - start, **headers)
        if self.command != "HEAD":
            for chunk in video_chunks(self.server.film, start, end):
                self.wfile.write(chunk)

    def do_GET(self):
        if not self._local():
            return
        try:
            if self.path == "/":
                document = page(
                    css="/film-notes.css",
                    script="/film-notes.js",
                    strings="/film-notes-strings.js",
                    viewport_script="/film-notes-viewport.js",
                    markers_script="/film-notes-markers.js",
                    video="/video",
                    notes="/notes",
                    title=self.server.film.name,
                    author=self.server.author,
                    language=self.server.language,
                )
                self._reply(document.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path in _ASSET_TYPES:
                body = (ASSETS / self.path[1:]).read_bytes()
                self._reply(body, _ASSET_TYPES[self.path])
            elif self.path == "/video":
                self._video()
            elif self.path == "/notes":
                self._reply(
                    current_records(self.server.film, film_version(self.server.film))
                )
            else:
                self._error(HTTPStatus.NOT_FOUND, "Page not found.")
        except (BrokenPipeError, ConnectionResetError):
            # Seeking or closing the tab can cancel a video range mid-stream.
            pass
        except (OSError, ValueError) as exc:
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, exc)

    do_HEAD = do_GET

    def do_POST(self):
        if not self._local():
            return
        if self.path != "/notes":
            return self._error(HTTPStatus.NOT_FOUND, "Page not found.")
        if self.headers.get("Origin") != self.server.origin:
            return self._error(
                HTTPStatus.FORBIDDEN, "Open the local review page to edit notes."
            )
        if self.headers.get_content_type() != "application/json":
            return self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send JSON.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_NOTE_BYTES:
                return self._error(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The note is too large."
                )
            change = json.loads(self.rfile.read(length))
            result = change_record(
                self.server.film, change, by=self.server.author or None
            )
            self._reply(result)
        except (NoteDeleteDenied, NoteEditDenied) as exc:
            self._error(HTTPStatus.FORBIDDEN, exc)
        except NoteConflict as exc:
            self._error(HTTPStatus.CONFLICT, exc)
        except ValueError as exc:
            self._error(HTTPStatus.BAD_REQUEST, exc)
        except OSError as exc:
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, exc)
