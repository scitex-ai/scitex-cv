"""Serve film notes with project authorization and host storage admission."""

import json
import os
from asyncio import to_thread
from functools import wraps
from urllib.parse import urlencode

try:
    from django.core.handlers.asgi import ASGIRequest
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
        ProjectNotFound,
        StorageRefused,
        authenticated_user,
        project_access,
        require_storage_write,
    )
except ImportError as exc:
    raise ImportError("Install scitex-cv[app] with Python 3.10 or newer.") from exc

from .._film._note_page import page, stream_chunks, video_range
from .._film._notes import (
    MAX_NOTE_BYTES,
    NoteConflict,
    NoteDeleteDenied,
    NoteEditDenied,
)
from ._files import describe_films, open_project_film, project_films
from ._film_list import group_films

_MAX_VIDEO_RANGE = 4 * 1024 * 1024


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
        except (NoteDeleteDenied, NoteEditDenied) as exc:
            return JsonResponse({"error": str(exc)}, status=403)
        except NoteConflict as exc:
            return JsonResponse({"error": str(exc)}, status=409)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)

    return wrapped


class _FilmSlice:
    """Let Django close the open file even if the response is never iterated."""

    def __init__(self, source, start, end):
        self.source = os.fdopen(os.dup(source.fileno()), "rb")
        self.start = start
        self.end = end

    def close(self):
        self.source.close()


class _VideoChunks(_FilmSlice):
    def __iter__(self):
        return stream_chunks(self.source, self.start, self.end)


class _AsyncVideoChunks(_FilmSlice):
    async def __aiter__(self):
        chunks = stream_chunks(self.source, self.start, self.end)
        while (chunk := await to_thread(next, chunks, None)) is not None:
            yield chunk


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
        "strings": static("scitex_cv/film-notes-strings.js"),
        "viewport_script": static("scitex_cv/film-notes-viewport.js"),
        "markers_script": static("scitex_cv/film-notes-markers.js"),
        "language": "ja" if (get_language() or "").startswith("ja") else "en",
    }
    name = request.GET.get("film", "")
    try:
        access = project_access(request, remember=False)
    except ProjectNotFound:
        if name or request.GET.get("project"):
            raise
        return HttpResponse(page(**options))
    picker_url = request.path + "?" + urlencode({"project": access.id})
    if name:
        with open_project_film(access.root, name) as film:
            title = film.display_title(name)
        query = urlencode({"project": access.id, "film": name})
        prefix = request.path.rstrip("/") + "/"
        options.update(
            video=f"{prefix}video/?{query}",
            notes=f"{prefix}notes/?{query}",
            title=title,
            author=user.get_username(),
            csrf=get_token(request),
            writable=access.can_write,
            can_delete=access.can_write,
            picker_url=picker_url,
        )
    else:
        names, options["scan_truncated"] = project_films(access.root)
        films = describe_films(access.root, names)
        for film in films:
            film["url"] = picker_url + "&" + urlencode({"film": film["name"]})
        options.update(films=list(group_films(films)), picker_url=picker_url)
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
        headers = {"Accept-Ranges": "bytes"}
        if status == 206:
            end = min(end, start + _MAX_VIDEO_RANGE)
            headers["Content-Range"] = f"bytes {start}-{end - 1}/{total}"
        headers["Content-Length"] = str(end - start)
        if request.method == "HEAD":
            return HttpResponse(
                status=status, content_type="video/mp4", headers=headers
            )
        reader = _AsyncVideoChunks if isinstance(request, ASGIRequest) else _VideoChunks
        chunks = reader(film.source, start, end)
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

    user = authenticated_user(request)
    if not getattr(user, "is_authenticated", False):
        return JsonResponse({"error": "Authentication required."}, status=401)
    with open_project_film(access.root, name) as film:
        result = film.change(
            json.loads(body), by=user.get_username(), before_write=admit
        )
    return JsonResponse(result)
