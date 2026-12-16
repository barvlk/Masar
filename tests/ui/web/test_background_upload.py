"""Tests for the background picture in the web app: upload, show, remove, and the guards."""

import io
import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from support.users import new_account
from support.web_client import log_in, make_client, use_appearance

from tracker.core import backgrounds, user_settings
from tracker.ui.web import csrf
from tracker.ui.web.app import MAX_REQUEST_BYTES
from tracker.ui.web.appearance import Appearance
from tracker.ui.web.rate_limit import RateLimiter
from tracker.ui.web.routes.settings import TOO_BIG_URL

# The address every page uses for the user's own picture.
PICTURE_URL = re.compile(r"/settings/background/mine\?v=bg-[0-9a-f]{32}")


def png(size: tuple[int, int] = (40, 30)) -> bytes:
    """A small real PNG, as a browser would upload it."""
    output = io.BytesIO()
    Image.new("RGB", size, "#C8A27A").save(output, format="PNG")
    return output.getvalue()


def upload(client: TestClient, data: bytes, name: str = "cat.png", follow: bool = False):  # noqa: ANN201
    """Send the upload form with one file."""
    return client.post(
        "/settings/background",
        files={"picture": (name, data, "image/png")},
        follow_redirects=follow,
    )


# ---------------- the settings card ----------------


def test_the_card_offers_an_upload_and_no_picture_yet(client: TestClient) -> None:
    html = client.get("/settings").text
    assert 'id="background"' in html
    assert 'enctype="multipart/form-data"' in html
    assert 'accept="image/png,image/jpeg,image/webp"' in html
    assert f'data-max-bytes="{backgrounds.MAX_UPLOAD_BYTES}"' in html
    assert "background-preview" not in html  # nothing to show yet
    assert "/settings/background/remove" not in html  # nothing to remove yet


def test_upload_redirects_back_with_good_news(client: TestClient) -> None:
    response = upload(client, png())
    assert response.status_code == 303
    assert response.headers["location"] == "/settings#background"
    html = client.get("/settings").text
    assert "تم! صارت صورتك الخلفية." in html
    assert 'class="form-notice"' in html
    assert PICTURE_URL.search(html)  # the preview
    assert "/settings/background/remove" in html


def test_the_message_shows_once(client: TestClient) -> None:
    upload(client, png())
    client.get("/settings")
    assert "تم! صارت صورتك الخلفية." not in client.get("/settings").text


# ---------------- the picture behind every page ----------------


def test_every_page_shows_the_picture_after_upload(client: TestClient) -> None:
    assert "--user-bg" not in client.get("/today").text
    upload(client, png())
    for page in ("/today", "/settings", "/categories"):
        style = re.search(r"<style>(.*?)</style>", client.get(page).text, re.DOTALL)
        assert style is not None
        assert re.search(r"--user-bg: url\(" + PICTURE_URL.pattern + r"\);", style.group(1))


def test_the_picture_is_served_as_webp_and_kept_private(client: TestClient) -> None:
    upload(client, png())
    response = client.get("/settings/background/mine")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["cache-control"].startswith("private")
    assert Image.open(io.BytesIO(response.content)).format == "WEBP"


def test_no_picture_means_404(client: TestClient) -> None:
    assert client.get("/settings/background/mine").status_code == 404


def test_another_user_never_gets_ali_s_picture(client: TestClient) -> None:
    upload(client, png())
    new_account("sara")
    sara = make_client()
    log_in(sara, "sara")
    assert sara.get("/settings/background/mine").status_code == 404
    assert "--user-bg" not in sara.get("/today").text


def test_logged_out_visitors_get_no_picture(client: TestClient) -> None:
    upload(client, png())
    stranger = make_client()
    response = stranger.get("/settings/background/mine", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


# ---------------- refused files ----------------


def test_a_file_that_is_not_a_picture_is_refused_clearly(client: TestClient) -> None:
    upload(client, b"<script>alert(1)</script>", name="cat.png")
    html = client.get("/settings").text
    assert "هذا الملف مو صورة PNG أو JPG أو WEBP." in html
    assert 'class="form-error"' in html
    assert user_settings.get_background("ali") == ("none", None)


def test_a_form_without_a_file_is_refused(client: TestClient) -> None:
    client.post("/settings/background", data={"picture": "just text"}, follow_redirects=False)
    assert "هذا الملف مو صورة" in client.get("/settings").text


def test_a_body_over_the_limit_is_refused_before_reading(client: TestClient) -> None:
    huge = b"0" * (MAX_REQUEST_BYTES + 1)
    response = upload(client, huge)
    assert response.status_code == 303
    assert response.headers["location"] == TOO_BIG_URL
    assert "الصورة أكبر من 5MB" in client.get(TOO_BIG_URL).text
    assert user_settings.get_background("ali") == ("none", None)


def test_a_file_just_over_5_mb_is_refused_by_the_route(client: TestClient) -> None:
    # Under the request limit (so it reaches the route), over the file limit.
    upload(client, b"0" * (backgrounds.MAX_UPLOAD_BYTES + 10))
    assert "الصورة أكبر من 5MB" in client.get("/settings").text


def test_other_forms_refuse_huge_bodies_too(client: TestClient) -> None:
    response = client.post("/settings/appearance", content=b"x" * (MAX_REQUEST_BYTES + 1))
    assert response.status_code == 413


def test_a_body_without_a_size_is_refused(client: TestClient) -> None:
    # Sent in pieces (chunked): the size is unknown until it has all arrived.
    response = client.post("/settings/appearance", content=iter([b"theme=dark"]))
    assert response.status_code == 411


def test_upload_needs_the_csrf_token(client: TestClient) -> None:
    response = client.post(
        "/settings/background",
        files={"picture": ("cat.png", png(), "image/png")},
        headers={csrf.HEADER: "wrong"},
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert user_settings.get_background("ali") == ("none", None)


def test_too_many_uploads_are_slowed_down(client: TestClient) -> None:
    client.app.state.upload_limiter = RateLimiter(1, 3600)  # type: ignore[attr-defined]
    upload(client, png())
    upload(client, png())
    assert "رفعت صور كثير الحين" in client.get("/settings").text


# ---------------- remove, and the look is kept ----------------


def test_remove_goes_back_to_the_theme_background(client: TestClient) -> None:
    upload(client, png())
    response = client.post("/settings/background/remove", follow_redirects=False)
    assert response.status_code == 303
    html = client.get("/settings").text
    assert "رجعنا للخلفية الافتراضية." in html
    assert "--user-bg" not in html
    assert backgrounds.uploaded_file("ali") is None


def test_remove_needs_the_csrf_token(client: TestClient) -> None:
    upload(client, png())
    response = client.post("/settings/background/remove", headers={csrf.HEADER: "wrong"})
    assert response.status_code == 403
    assert backgrounds.uploaded_file("ali") is not None


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_first_upload_keeps_the_look_from_the_cookie(client: TestClient, theme: str) -> None:
    """Never saved in the account, only in the cookie: uploading must not reset the theme."""
    assert user_settings.get_appearance("ali") is None
    use_appearance(client, Appearance(theme=theme, font_scale=1.125))
    upload(client, png())
    saved = user_settings.get_appearance("ali")
    assert saved is not None
    assert (saved["theme"], saved["font_scale"]) == (theme, "1.125")


# ---------------- the accent color ----------------


def save_accent(client: TestClient, mode: str, color: str = "#7a9e7e"):  # noqa: ANN201
    return client.post(
        "/settings/accent",
        data={"accent_mode": mode, "accent_color": color},
        follow_redirects=False,
    )


def style_of(html: str) -> str:
    match = re.search(r"<style>(.*?)</style>", html, re.DOTALL)
    assert match is not None
    return match.group(1)


def test_the_accent_card_starts_on_the_theme_color(client: TestClient) -> None:
    html = client.get("/settings").text
    assert 'id="accent"' in html
    assert re.search(r'id="accent-theme" value="theme"\s+checked', html)
    assert 'type="color" name="accent_color" value="#e7b98d"' in html
    assert "--accent:" not in style_of(html)  # the theme's own colors


def test_a_custom_color_colors_every_page_in_both_themes(client: TestClient) -> None:
    response = save_accent(client, "custom", "#7a9e7e")
    assert response.headers["location"] == "/settings#accent"
    for page in ("/today", "/settings"):
        style = style_of(client.get(page).text)
        assert ":root, :root[data-theme=dark] { --accent: #" in style
        assert ":root[data-theme=light] { --accent: #" in style
    html = client.get("/settings").text
    assert 'value="#7a9e7e"' in html  # the picker shows the pick again


def test_auto_takes_the_color_from_the_uploaded_picture(client: TestClient) -> None:
    image = Image.new("RGB", (60, 40), (40, 90, 200))
    output = io.BytesIO()
    image.save(output, format="PNG")
    upload(client, output.getvalue())
    save_accent(client, "auto")
    html = client.get("/settings").text
    assert "انحفظ لون التمييز." in html
    assert "--accent: #" in style_of(html)


def test_auto_without_a_picture_says_so(client: TestClient) -> None:
    save_accent(client, "auto")
    html = client.get("/settings").text
    assert "ما لقينا لون واضح في الخلفية" in html
    assert "--accent:" not in style_of(html)


def test_back_to_the_theme_color_removes_the_override(client: TestClient) -> None:
    save_accent(client, "custom")
    save_accent(client, "theme")
    assert "--accent:" not in style_of(client.get("/today").text)


@pytest.mark.parametrize("color", ["red", "#fff;}</style><script>alert(1)</script>"])
def test_a_tampered_color_is_refused_and_never_shown(client: TestClient, color: str) -> None:
    save_accent(client, "custom", color)
    html = client.get("/settings").text
    assert "اختر لون صحيح." in html
    assert 'class="form-error"' in html
    assert "alert(1)" not in html


def test_another_user_keeps_the_theme_color(client: TestClient) -> None:
    save_accent(client, "custom")
    new_account("sara")
    sara = make_client()
    log_in(sara, "sara")
    assert "--accent:" not in style_of(sara.get("/today").text)


def test_the_accent_needs_the_csrf_token(client: TestClient) -> None:
    response = client.post(
        "/settings/accent",
        data={"accent_mode": "custom", "accent_color": "#7a9e7e"},
        headers={csrf.HEADER: "wrong"},
    )
    assert response.status_code == 403
    assert user_settings.get_accent("ali") == ("theme", None)


def test_saving_the_accent_keeps_the_look_from_the_cookie(client: TestClient) -> None:
    use_appearance(client, Appearance(theme="light"))
    save_accent(client, "custom")
    saved = user_settings.get_appearance("ali")
    assert saved is not None and saved["theme"] == "light"
