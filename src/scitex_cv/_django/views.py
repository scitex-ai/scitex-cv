"""Serve film notes with project authorization and host storage admission."""

import json
from functools import wraps
from pathlib import PurePosixPath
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

from .._film._note_page import page, video_chunks, video_range
from .._film._notes import (
    MAX_NOTE_BYTES,
    NoteConflict,
    change_record,
    current_records,
    film_version,
)


def _guard(view):
    @wraps(view)
    def wrapped(request):
        try:
            return view(request)
        except (AccessError, StorageRefused) as exc:
            return JsonResponse({"error": str(exc)}, status=exc.status)
        except CapabilityUnavailable:
            return JsonResponse({"error": "Project access is unavailable."}, status=503)
        except NoteConflict as exc:
            return JsonResponse({"error": str(exc)}, status=409)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)

    return wrapped


def _film(request, *, write=False):
    access = project_access(request, write=write, remember=False)
    name = request.GET.get("film", "")
    if not name or PurePosixPath(name).is_absolute():
        raise Http404("Choose a film within this project.")
    file = access.path(name)
    if file.suffix.lower() != ".mp4" or not file.is_file():
        raise Http404("Film not found.")
    return access, file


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
        access, file = _film(request)
        query = urlencode({"project": access.id, "film": request.GET["film"]})
        prefix = request.path.rstrip("/") + "/"
        options.update(
            video=f"{prefix}video/?{query}",
            notes=f"{prefix}notes/?{query}",
            title=file.name,
            author=user.get_username(),
            csrf=get_token(request),
            writable=access.can_write,
        )
    return HttpResponse(page(**options))


@require_safe
@never_cache
@_guard
def video(request):
    _, film = _film(request)
    total = film.stat().st_size
    try:
        status, start, end = video_range(request.headers.get("Range"), total)
    except ValueError:
        return HttpResponse(status=416, headers={"Content-Range": f"bytes */{total}"})
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start)}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end - 1}/{total}"
    chunks = () if request.method == "HEAD" else video_chunks(film, start, end)
    return StreamingHttpResponse(
        chunks, status=status, content_type="video/mp4", headers=headers
    )


@require_http_methods(["GET", "POST"])
@never_cache
@csrf_protect
@_guard
def notes(request):
    write = request.method == "POST"
    access, film = _film(request, write=write)
    if not write:
        return JsonResponse(current_records(film, film_version(film)))
    if request.content_type != "application/json":
        return JsonResponse({"error": "Send JSON."}, status=415)
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_NOTE_BYTES:
        return JsonResponse({"error": "The note is too large."}, status=413)
    body = request.body
    if len(body) > MAX_NOTE_BYTES:
        return JsonResponse({"error": "The note is too large."}, status=413)

    def admit(size):
        require_storage_write(request, access, incoming_sizes=[size])

    result = change_record(
        film, json.loads(body), by=request.user.get_username(), before_write=admit
    )
    return JsonResponse(result)
