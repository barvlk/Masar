"""The user's own background picture: checked, cleaned, saved, found and removed.

Uploading a file means accepting something from outside onto our disk, so every
picture goes through prepare_image before it is kept:
1. at most 5 MB, read no further than that;
2. the REAL type, asked from the file itself (Pillow), not its name: PNG, JPEG or WEBP;
3. at most 40 million pixels, checked BEFORE decoding (a "decompression bomb" is a
   tiny file that unpacks into gigabytes);
4. drawn again from its pixels as a new WEBP: hidden data is left behind (EXIF with
   the phone's GPS location, code hidden in a "polyglot" file), and big photos shrink.

The new file gets a random name in the user's own folder; the original name is never
used. One picture per account: a new upload deletes the old file.

Also here: the accent color. "theme" keeps the theme's own, "custom" is a color the user
picked, and "auto" takes it from the picture (K-Means, algorithms/palette.py). An "auto"
accent is worked out again whenever the picture changes.
"""

import io
import re
import secrets
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from tracker.algorithms import palette
from tracker.algorithms.contrast import parse_hex
from tracker.core import user_settings
from tracker.storage import file_storage

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_PIXELS = 40_000_000  # about 8000 x 5000: more than any phone photo
MAX_SIDE = 2400  # wide enough for big screens; the picture is blurred and dimmed anyway
ACCEPTED_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
WEBP_QUALITY = 82  # good-looking, about 10x smaller than the original photo
ACCENT_MODES = ("theme", "auto", "custom")
PALETTE_SIDE = 64  # the picture is shrunk to this before K-Means: a few thousand pixels

# The only names we ever create: "bg-" + 32 random hex characters + ".webp".
# Checked again before reading, so a damaged database value can't become a path.
_FILE_NAME = re.compile(r"bg-[0-9a-f]{32}\.webp")


class BackgroundError(ValueError):
    """A picture we refuse. `reason` is a key the interface turns into a message."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason  # "too_big", "too_many_pixels" or "not_an_image"


def prepare_image(data: bytes) -> bytes:
    """Check an uploaded file and return it as a clean WEBP, or raise BackgroundError.

    Pure: bytes in, bytes out, no files and no database. The checks, in order:
    size, real type, pixel count (before decoding), then redraw.
    """
    if len(data) > MAX_UPLOAD_BYTES:
        raise BackgroundError("too_big")
    try:
        # open() only reads the header (type and size): nothing is decoded yet.
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in ACCEPTED_FORMATS:
                raise BackgroundError("not_an_image")
            width, height = image.size
            if width * height > MAX_PIXELS:
                raise BackgroundError("too_many_pixels")
            return _redraw(image)
    except BackgroundError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as error:
        # Not a picture at all, or a damaged one that fails while decoding.
        raise BackgroundError("not_an_image") from error


def save_upload(username: str, data: bytes) -> None:
    """Check and save the user's new background picture, and choose it.

    The old uploaded picture (if any) is deleted only after the new one is saved
    and chosen, so a failure on the way never leaves the user without a picture.
    Raises BackgroundError for a refused file, LookupError if the account is gone.
    """
    clean = prepare_image(data)
    old_file = uploaded_file(username)
    name = f"bg-{secrets.token_hex(16)}.webp"  # secrets: unguessable, unlike random
    path = file_storage.user_file(username, name)
    file_storage.write_bytes(path, clean)
    try:
        user_settings.save_background(username, "upload", name)
    except BaseException:
        file_storage.delete_file(path)  # not chosen: don't leave an orphan file
        raise
    if old_file is not None:
        file_storage.delete_file(old_file)
    _refresh_auto_accent(username)


def remove_upload(username: str) -> None:
    """Go back to the theme's own background and delete the uploaded picture."""
    old_file = uploaded_file(username)
    user_settings.save_background(username, "none", None)
    if old_file is not None:
        file_storage.delete_file(old_file)
    _refresh_auto_accent(username)


def choose_accent(username: str, mode: str, custom: str | None = None) -> str | None:
    """Save where the accent comes from, and return the base color saved (or None).

    - "theme": the theme's own accent (None is saved).
    - "custom": `custom` ("#RRGGBB" from the color picker), calmed down like picture
      colors are, so even a loud pick stays in Masar's quiet style.
    - "auto": taken from the uploaded picture. None when there is no picture, or when
      it is all grey: the theme's own accent is shown then.
    Raises ValueError for an unknown mode or a custom color that isn't "#RRGGBB".
    """
    if mode == "theme":
        color = None
    elif mode == "custom":
        color = palette.to_hex(palette.soften(parse_hex(custom or "")))
    elif mode == "auto":
        color = picture_accent(username)
    else:
        raise ValueError(f"Unknown accent mode: {mode!r}")
    user_settings.save_accent(username, mode, color)
    return color


def picture_accent(username: str) -> str | None:
    """Return the base accent "#RRGGBB" of the user's uploaded picture, or None.

    The saved picture is already a clean WEBP of ours, so it is shrunk to PALETTE_SIDE
    and its pixels go to K-Means. About half a second: done once when the picture or the
    mode changes, never on every page.
    """
    path = uploaded_file(username)
    if path is None:
        return None
    with Image.open(io.BytesIO(file_storage.read_bytes(path))) as image:
        small = image.convert("RGB")
    small.thumbnail((PALETTE_SIDE, PALETTE_SIDE))
    raw = small.tobytes()  # red, green, blue, red, green, blue, ...
    pixels = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
    base = palette.base_accent(palette.extract_palette(pixels))
    return palette.to_hex(base) if base is not None else None


def _refresh_auto_accent(username: str) -> None:
    """If the accent comes from the picture, take it again from the current picture."""
    mode, _ = user_settings.get_accent(username)
    if mode == "auto":
        user_settings.save_accent(username, "auto", picture_accent(username))


def uploaded_file(username: str) -> Path | None:
    """Return the path of the user's uploaded picture, or None if they have none in use."""
    kind, value = user_settings.get_background(username)
    if kind != "upload" or value is None or _FILE_NAME.fullmatch(value) is None:
        return None
    path = file_storage.user_file(username, value)
    return path if path.is_file() else None


def _redraw(image: Image.Image) -> bytes:
    """Draw the picture again from its pixels as a WEBP at most MAX_SIDE wide or tall."""
    # Phones save photos sideways plus a note "turn me": apply the turn to the pixels,
    # because the note (EXIF) is not copied into the new file.
    upright = ImageOps.exif_transpose(image)
    pixels = upright.convert("RGB")  # also drops transparency: a background is opaque
    pixels.thumbnail((MAX_SIDE, MAX_SIDE))  # shrinks only; keeps the shape
    output = io.BytesIO()
    # No exif= and no icc_profile=: the new file carries pixels only.
    pixels.save(output, format="WEBP", quality=WEBP_QUALITY)
    return output.getvalue()
