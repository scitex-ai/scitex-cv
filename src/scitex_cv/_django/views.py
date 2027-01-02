"""Serve film notes with project authorization and host storage admission."""

import json
import os
from functools import wraps
from urllib.parse import urlencode

try:
    from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
    from django.middleware.csrf import get_token
    from django.templatetags.static import static
    from django.utils.translation import get_language
    from django.views.decorators.cache import never_cache
    from django.views.decorators.csrf import csrf_protect
    from django.views.decorators.http import require_http_methods, require_safe
    from scitex_sdk.host import (
        AccessError,
        CapabilityUnavailable,
        StorageRefused,
        authenticated_user,
        project_access,
        require_storage_write,
    )
except ImportError as exc:
    raise ImportError("Install scitex-cv[app] with Python 3.10 or newer.") from exc

from .._film._note_page import page, stream_chunks, video_range
from .._film._notes import MAX_NOTE_BYTES, NoteConflict
from ._files import open_project_film


def _guard(view):
    @wraps(view)
    def wrapped(request):
        try:
            return view(request)
        except (AccessError, StorageRefused) as exc:
            return JsonResponse({"error": str(exc)}, status=exc.status)
        except CapabilityUnavailable:
            return JsonResponse({"error": "Project access is unavailable."}, status=503)
        except FileNotFoundError as exc:
            raise Http404("Film not found.") from exc
        except NoteConflict as exc:
            return JsonResponse({"error": str(exc)}, status=409)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)

    return wrapped


class _VideoChunks:
    """Let Django close the open file even if the response is never iterated."""

    def __init__(self, source, start, end):
        self.source = os.fdopen(os.dup(source.fileno()), "rb")
        self.start = start
        self.end = end

    def __iter__(self):
        return stream_chunks(self.source, self.start, self.end)

    def close(self):
        self.source.close()


@require_safe
@never_cache
@_guard
def index(request):
    user = authenticated_user(request)
    if not getattr(user, "is_authenticated", False):
        return JsonResponse({"error": "Authentication required."}, status=401)
    options = {
        "css": static("scitex_cv/film-notes.css"),
        "script": static("scitex_cv/film-notes.js"),
        "language": "ja" if (get_language() or "").startswith("ja") else "en",
    }
    if request.GET.get("film"):
        access = project_access(request, remember=False)
        name = request.GET["film"]
        with open_project_film(access.root, name) as film:
            title = film.name
        query = urlencode({"project": access.id, "film": name})
        prefix = request.path.rstrip("/") + "/"
        options.update(
            video=f"{prefix}video/?{query}",
            notes=f"{prefix}notes/?{query}",
            title=title,
            author=user.get_username(),
            csrf=get_token(request),
            writable=access.can_write,
        )
    return HttpResponse(page(**options))


@require_safe
@never_cache
@_guard
def video(request):
    access = project_access(request, remember=False)
    with open_project_film(access.root, request.GET.get("film", "")) as film:
        total = os.fstat(film.source.fileno()).st_size
        try:
            status, start, end = video_range(request.headers.get("Range"), total)
        except ValueError:
            return HttpResponse(
                status=416, headers={"Content-Range": f"bytes */{total}"}
            )
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start)}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end - 1}/{total}"
        chunks = (
            () if request.method == "HEAD" else _VideoChunks(film.source, start, end)
        )
    return StreamingHttpResponse(
        chunks, status=status, content_type="video/mp4", headers=headers
    )


@require_http_methods(["GET", "POST"])
@never_cache
@csrf_protect
@_guard
def notes(request):
    write = request.method == "POST"
    access = project_access(request, write=write, remember=False)
    name = request.GET.get("film", "")
    if not write:
        with open_project_film(access.root, name) as film:
            return JsonResponse(film.current())
    if request.content_type != "application/json":
        return JsonResponse({"error": "Send JSON."}, status=415)
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_NOTE_BYTES:
        return JsonResponse({"error": "The note is too large."}, status=413)
    body = request.body
    if len(body) > MAX_NOTE_BYTES:
        return JsonResponse({"error": "The note is too large."}, status=413)

    def admit(size):
        require_storage_write(request, access, incoming_sizes=[size])

    with open_project_film(access.root, name) as film:
        result = film.change(
            json.loads(body), by=request.user.get_username(), before_write=admit
        )
    return JsonResponse(result)
