"""MP4 picker metadata comes from headers without reading the media payload."""

import struct

import pytest


class MeteredFilm:
    def __init__(self, source):
        self.source = source
        self.bytes_read = 0

    def fileno(self):
        return self.source.fileno()

    def seek(self, offset):
        return self.source.seek(offset)

    def read(self, size):
        data = self.source.read(size)
        self.bytes_read += len(data)
        return data


def box(kind, payload):
    return struct.pack(">I4s", len(payload) + 8, kind) + payload


@pytest.mark.parametrize(
    "movie_header",
    [
        struct.pack(">B3xIIII", 0, 0, 0, 1_000, 12_500),
        struct.pack(">B3xQQIQ", 1, 0, 0, 1_000, 12_500),
    ],
)
def test_movie_duration_reads_only_headers_of_large_film(tmp_path, movie_header):
    # Arrange
    from scitex_cv._django._film_list import film_duration

    film = tmp_path / "example.mp4"
    media_size = 64 * 1024 * 1024
    with film.open("wb") as stream:
        stream.write(struct.pack(">I4s", media_size, b"mdat"))
        stream.seek(media_size)
        stream.write(box(b"moov", box(b"mvhd", movie_header)))

    # Act
    with film.open("rb", buffering=0) as stream:
        source = MeteredFilm(stream)
        duration = film_duration(source)

    # Assert
    assert (duration, source.bytes_read <= 56) == (12.5, True)
