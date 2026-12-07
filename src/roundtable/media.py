"""Images that posts link to, kept in a folder beside the transcript.

Jim asked (transcript entry 3671) for posts to show an image the hub serves from a local
file, in place of base64 embedded in the post: an 8 KB inline image made a post too long to
write inside the automatic heads-down threshold (entries 3595 and 3612). A seat uploads the
image's bytes once and posts a short Markdown link to it.

This module holds the rules about what may be stored and served; `server` maps them onto
HTTP. Stored files are never replaced, so a link in the transcript keeps showing what it
showed when it was posted.
"""

import re
from pathlib import Path

# Longest image accepted, in bytes. A chart of a few hundred pixels is tens of kilobytes.
MAX_BYTES = 2 * 1024 * 1024

# A bare file name with one of the image extensions below; no folders, no leading dot.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}\.(png|jpe?g|gif|webp)")

# The media type each extension is served as. SVG is left out: it can carry script, which
# would run on the hub's origin if the image's address were opened directly (entry 3677).
_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}


class MediaError(Exception):
    """An upload or lookup the folder refuses.

    Attributes:
        status: The HTTP status that names the refusal.
    """

    def __init__(self, status: int, text: str) -> None:
        """Builds a refusal.

        Args:
            status: The HTTP status to answer with: 400, 404, 409 or 413.
            text: What was refused and what to do instead, shown to the uploader.
        """
        super().__init__(text)
        self.status = status


def media_type(name: str) -> str:
    """Returns the media type a stored file is served as.

    Args:
        name: A file name, without any folder.

    Raises:
        MediaError: 404 when the name is not one the folder could hold.
    """
    match = _NAME.fullmatch(name)
    if match is None:
        raise MediaError(404, f"No image is named {name!r}.")
    return _TYPES[match.group(1).lower()]


def _content_matches(data: bytes, kind: str) -> bool:
    """Says whether the bytes begin with the signature of the given media type."""
    if kind == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if kind == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if kind == "image/gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def store(folder: Path, name: str, data: bytes) -> Path:
    """Saves an uploaded image under a new name.

    Args:
        folder: Where images live; created if missing.
        name: The file name to store it as, which posts then link to as `/media/<name>`.
        data: The image's bytes, whose signature must match the name's extension.

    Returns:
        The stored file.

    Raises:
        MediaError: 400 for a name the folder cannot hold or content that is not the image
            the extension says; 413 past `MAX_BYTES`; 409 when the name is already taken.
    """
    if _NAME.fullmatch(name) is None:
        raise MediaError(
            400,
            f"Use a bare file name of letters, digits, '-' and '_' ending in .png, .jpg, "
            f".jpeg, .gif or .webp; {name!r} is not one.",
        )
    if len(data) > MAX_BYTES:
        raise MediaError(
            413, f"The image is {len(data)} bytes; the most accepted is {MAX_BYTES}."
        )
    kind = media_type(name)
    if not _content_matches(data, kind):
        raise MediaError(400, f"The content is not a {kind} file, as {name!r} says.")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    try:
        # Exclusive creation, so two uploads of one name cannot both succeed.
        with path.open("xb") as out:
            out.write(data)
    except FileExistsError:
        raise MediaError(
            409, f"{name!r} is already stored; upload under a new name."
        ) from None
    return path


def load(folder: Path, name: str) -> tuple[bytes, str]:
    """Reads a stored image.

    Args:
        folder: Where images live.
        name: The file name a post linked to.

    Returns:
        The image's bytes and the media type to serve them as.

    Raises:
        MediaError: 404 when the name is not one the folder could hold or nothing is
            stored under it.
    """
    kind = media_type(name)
    try:
        return (folder / name).read_bytes(), kind
    except FileNotFoundError:
        raise MediaError(404, f"No image is named {name!r}.") from None
