"""Tests for core/backgrounds.py: the user's own background picture."""

import colorsys
import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy.exc import IntegrityError
from support.users import PASSWORD, new_account

from tracker.auth import accounts
from tracker.core import backgrounds, export, user_settings
from tracker.core.backgrounds import BackgroundError, prepare_image
from tracker.storage import file_storage

# EXIF tag numbers (from the EXIF standard).
MAKE = 0x010F  # the camera or phone maker
ORIENTATION = 0x0112  # "turn me" note: 6 = turn 90 degrees clockwise
GPS_INFO = 0x8825  # where the GPS block starts


def picture(
    fmt: str = "PNG", size: tuple[int, int] = (40, 30), mode: str = "RGB", **save_options: object
) -> bytes:
    """A small made-up picture in `fmt`, as the bytes a browser would upload."""
    image = Image.new(mode, size, "#C8A27A" if mode != "1" else 0)
    output = io.BytesIO()
    image.save(output, format=fmt, **save_options)
    return output.getvalue()


def phone_photo() -> bytes:
    """A JPEG like a phone's: maker, a GPS location, and saved sideways (orientation 6)."""
    exif = Image.Exif()
    exif[MAKE] = "SomePhone"
    exif[ORIENTATION] = 6
    exif.get_ifd(GPS_INFO).update({1: "N", 2: (24.0, 42.0, 0.0), 3: "E", 4: (46.0, 43.0, 0.0)})
    return picture("JPEG", size=(40, 20), exif=exif.tobytes())


def opened(data: bytes) -> Image.Image:
    """Open picture bytes for checking."""
    return Image.open(io.BytesIO(data))


# ---------------- prepare_image: what is accepted ----------------


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_accepted_types_come_out_as_webp(fmt: str) -> None:
    assert opened(prepare_image(picture(fmt))).format == "WEBP"


def test_transparent_png_is_accepted() -> None:
    assert opened(prepare_image(picture("PNG", mode="RGBA"))).mode == "RGB"


def test_big_pictures_shrink_and_keep_their_shape() -> None:
    clean = opened(prepare_image(picture("PNG", size=(3000, 1000))))
    assert clean.size == (backgrounds.MAX_SIDE, 800)


def test_small_pictures_are_not_enlarged() -> None:
    assert opened(prepare_image(picture("PNG", size=(40, 30)))).size == (40, 30)


# ---------------- prepare_image: privacy ----------------


def test_location_and_phone_details_are_removed() -> None:
    original = opened(phone_photo())
    assert original.getexif()[MAKE] == "SomePhone"  # the test photo really has them
    assert original.getexif().get_ifd(GPS_INFO)
    clean = opened(prepare_image(phone_photo()))
    assert dict(clean.getexif()) == {}  # nothing at all: no maker, no GPS
    assert "exif" not in clean.info and "icc_profile" not in clean.info


def test_sideways_phone_photos_are_turned_upright() -> None:
    # Saved 40 wide x 20 tall with "turn 90 degrees": really 20 x 40.
    assert opened(prepare_image(phone_photo())).size == (20, 40)


# ---------------- prepare_image: what is refused ----------------


def test_more_than_5_mb_is_refused() -> None:
    with pytest.raises(BackgroundError) as refused:
        prepare_image(b"0" * (backgrounds.MAX_UPLOAD_BYTES + 1))
    assert refused.value.reason == "too_big"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"hello, I am a text file named cat.png",
        b"<script>alert(1)</script>",
        picture("PNG")[:60],  # a damaged (cut) picture
    ],
    ids=["empty", "text", "script", "cut-picture"],
)
def test_files_that_are_not_pictures_are_refused(data: bytes) -> None:
    with pytest.raises(BackgroundError) as refused:
        prepare_image(data)
    assert refused.value.reason == "not_an_image"


@pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF"])
def test_other_picture_types_are_refused(fmt: str) -> None:
    with pytest.raises(BackgroundError) as refused:
        prepare_image(picture(fmt))
    assert refused.value.reason == "not_an_image"


def test_a_decompression_bomb_is_refused_before_decoding() -> None:
    # 10000 x 5000 black-and-white pixels: a tiny PNG file, 50 million pixels inside.
    bomb = picture("PNG", size=(10_000, 5_000), mode="1")
    assert len(bomb) < 100_000
    with pytest.raises(BackgroundError) as refused:
        prepare_image(bomb)
    assert refused.value.reason == "too_many_pixels"


def test_background_error_is_a_value_error() -> None:
    """Callers that catch ValueError for bad input catch this too."""
    assert issubclass(BackgroundError, ValueError)


# ---------------- saving, finding, removing ----------------


@pytest.fixture
def ali() -> str:
    return new_account("ali")


def files_of(username: str) -> list[str]:
    """Names of the files in the user's folder."""
    folder = file_storage.user_file(username, "x").parent
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def test_nothing_uploaded_yet(ali: str) -> None:
    assert backgrounds.uploaded_file(ali) is None
    assert user_settings.get_background(ali) == ("none", None)


def test_upload_is_saved_with_a_random_name_and_chosen(ali: str) -> None:
    backgrounds.save_upload(ali, picture("JPEG"))
    kind, name = user_settings.get_background(ali)
    assert kind == "upload"
    assert name is not None and name.startswith("bg-") and name.endswith(".webp")
    path = backgrounds.uploaded_file(ali)
    assert path is not None and path.name == name
    assert opened(path.read_bytes()).format == "WEBP"


def test_two_uploads_get_different_names(ali: str) -> None:
    backgrounds.save_upload(ali, picture())
    first = user_settings.get_background(ali)[1]
    backgrounds.save_upload(ali, picture())
    assert user_settings.get_background(ali)[1] != first


def test_a_new_upload_deletes_the_old_file(ali: str) -> None:
    backgrounds.save_upload(ali, picture())
    backgrounds.save_upload(ali, picture("WEBP"))
    assert files_of(ali) == [user_settings.get_background(ali)[1]]


def test_remove_goes_back_to_none_and_deletes_the_file(ali: str) -> None:
    backgrounds.save_upload(ali, picture())
    backgrounds.remove_upload(ali)
    assert user_settings.get_background(ali) == ("none", None)
    assert backgrounds.uploaded_file(ali) is None
    assert files_of(ali) == []


def test_remove_without_a_picture_is_fine(ali: str) -> None:
    backgrounds.remove_upload(ali)
    assert user_settings.get_background(ali) == ("none", None)


def test_a_refused_file_changes_nothing(ali: str) -> None:
    backgrounds.save_upload(ali, picture())
    before = user_settings.get_background(ali)
    with pytest.raises(BackgroundError):
        backgrounds.save_upload(ali, b"not a picture")
    assert user_settings.get_background(ali) == before
    assert files_of(ali) == [before[1]]


def test_if_choosing_fails_the_new_file_is_removed(
    ali: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(user_settings, "save_background", broken)
    with pytest.raises(RuntimeError):
        backgrounds.save_upload(ali, picture())
    assert files_of(ali) == []  # no orphan file left behind


def test_users_never_see_each_other_s_picture(ali: str) -> None:
    sara = new_account("sara")
    backgrounds.save_upload(ali, picture())
    assert backgrounds.uploaded_file(sara) is None
    path = backgrounds.uploaded_file(ali)
    assert path is not None and path.parent.name == "ali"


def test_a_strange_saved_name_is_never_used_as_a_path(ali: str) -> None:
    # As if the database were edited by hand: the name must match our own pattern.
    user_settings.save_background(ali, "upload", "../../masar.db")
    assert backgrounds.uploaded_file(ali) is None


def test_a_missing_file_counts_as_no_picture(ali: str) -> None:
    backgrounds.save_upload(ali, picture())
    path = backgrounds.uploaded_file(ali)
    assert path is not None
    path.unlink()
    assert backgrounds.uploaded_file(ali) is None


def test_no_account_no_upload() -> None:
    with pytest.raises(LookupError):
        backgrounds.save_upload("ghost", picture())
    assert files_of("ghost") == []


# ---------------- the database rules ----------------


def test_the_database_refuses_an_unknown_kind(ali: str) -> None:
    with pytest.raises(IntegrityError):
        user_settings.save_background(ali, "video", None)


def test_the_database_refuses_an_upload_without_a_file(ali: str) -> None:
    with pytest.raises(IntegrityError):
        user_settings.save_background(ali, "upload", None)


def test_the_database_refuses_a_value_with_none(ali: str) -> None:
    with pytest.raises(IntegrityError):
        user_settings.save_background(ali, "none", "bg-leftover.webp")


def test_saving_a_background_keeps_the_saved_look(ali: str) -> None:
    user_settings.save_appearance(ali, "dark", 1.125, "en")
    backgrounds.save_upload(ali, picture())
    assert user_settings.get_appearance(ali) == {
        "theme": "dark",
        "font_scale": "1.125",
        "language": "en",
    }


# ---------------- the account owns it ----------------


def test_the_export_includes_the_picture(ali: str, tmp_path: Path) -> None:
    backgrounds.save_upload(ali, picture())
    zip_path = export.export_user_data(ali, tmp_path, now=datetime(2026, 12, 16, tzinfo=UTC))
    with zipfile.ZipFile(zip_path) as archive:
        assert opened(archive.read("background.webp")).format == "WEBP"


def test_the_export_without_a_picture_has_no_picture_file(ali: str, tmp_path: Path) -> None:
    zip_path = export.export_user_data(ali, tmp_path, now=datetime(2026, 12, 16, tzinfo=UTC))
    with zipfile.ZipFile(zip_path) as archive:
        assert "background.webp" not in archive.namelist()


def test_deleting_the_account_deletes_the_picture(ali: str) -> None:
    backgrounds.save_upload(ali, picture())
    path = backgrounds.uploaded_file(ali)
    assert path is not None
    accounts.delete_account(ali, PASSWORD, confirmation=ali)
    assert not path.exists()


# ---------------- the accent color ----------------


def colorful_picture() -> bytes:
    """A picture that is mostly a clear blue, with some grey."""
    image = Image.new("RGB", (60, 40), (40, 90, 200))
    image.paste((128, 128, 128), (0, 0, 20, 40))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _hue(color: str) -> float:
    red, green, blue = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(red, green, blue)[0] * 360


def test_accent_starts_as_the_theme_s(ali: str) -> None:
    assert user_settings.get_accent(ali) == ("theme", None)


def test_auto_takes_the_color_from_the_picture(ali: str) -> None:
    backgrounds.save_upload(ali, colorful_picture())
    color = backgrounds.choose_accent(ali, "auto")
    assert color is not None
    assert _hue(color) == pytest.approx(_hue("#285AC8"), abs=4)  # blue, not the grey
    assert user_settings.get_accent(ali) == ("auto", color)


def test_auto_without_a_picture_keeps_the_theme_color(ali: str) -> None:
    assert backgrounds.choose_accent(ali, "auto") is None
    assert user_settings.get_accent(ali) == ("auto", None)


def test_auto_with_a_grey_picture_keeps_the_theme_color(ali: str) -> None:
    grey = io.BytesIO()
    Image.new("RGB", (30, 30), (120, 120, 120)).save(grey, format="PNG")
    backgrounds.save_upload(ali, grey.getvalue())
    assert backgrounds.choose_accent(ali, "auto") is None


def test_auto_follows_a_new_picture(ali: str) -> None:
    backgrounds.choose_accent(ali, "auto")
    backgrounds.save_upload(ali, colorful_picture())
    mode, color = user_settings.get_accent(ali)
    assert mode == "auto" and color is not None


def test_auto_forgets_the_color_when_the_picture_is_removed(ali: str) -> None:
    backgrounds.save_upload(ali, colorful_picture())
    backgrounds.choose_accent(ali, "auto")
    backgrounds.remove_upload(ali)
    assert user_settings.get_accent(ali) == ("auto", None)


def test_a_new_picture_does_not_change_a_custom_color(ali: str) -> None:
    backgrounds.choose_accent(ali, "custom", "#7A9E7E")
    before = user_settings.get_accent(ali)
    backgrounds.save_upload(ali, colorful_picture())
    assert user_settings.get_accent(ali) == before


def test_custom_keeps_a_calm_pick_as_it_is(ali: str) -> None:
    assert backgrounds.choose_accent(ali, "custom", "#7a9e7e") == "#7A9E7E"


def test_custom_calms_a_loud_pick(ali: str) -> None:
    color = backgrounds.choose_accent(ali, "custom", "#FF0000")
    assert color is not None and color != "#FF0000"
    red, green, blue = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    assert colorsys.rgb_to_hls(red, green, blue)[2] <= 0.61  # saturation capped


def test_back_to_the_theme_color(ali: str) -> None:
    backgrounds.choose_accent(ali, "custom", "#7A9E7E")
    assert backgrounds.choose_accent(ali, "theme") is None
    assert user_settings.get_accent(ali) == ("theme", None)


@pytest.mark.parametrize("bad", ["", "red", "#FFF", "#GGGGGG", "#fff;}</style><script>"])
def test_custom_refuses_anything_but_a_hex_color(ali: str, bad: str) -> None:
    with pytest.raises(ValueError):
        backgrounds.choose_accent(ali, "custom", bad)
    assert user_settings.get_accent(ali) == ("theme", None)


def test_an_unknown_mode_is_refused(ali: str) -> None:
    with pytest.raises(ValueError, match="mode"):
        backgrounds.choose_accent(ali, "rainbow")


def test_the_database_refuses_custom_without_a_color(ali: str) -> None:
    with pytest.raises(IntegrityError):
        user_settings.save_accent(ali, "custom", None)


def test_the_database_refuses_theme_with_a_color(ali: str) -> None:
    with pytest.raises(IntegrityError):
        user_settings.save_accent(ali, "theme", "#123456")


def test_the_database_refuses_a_long_color(ali: str) -> None:
    with pytest.raises(IntegrityError):
        user_settings.save_accent(ali, "custom", "#1234567")
