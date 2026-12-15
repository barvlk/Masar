"""Links that go inside emails, like https://masar.example/reset?token=...

The site's address comes from MASAR_BASE_URL, NEVER from the request. If it came from
the request's Host header, an attacker could ask for a reset email for YOUR address
while sending a fake Host: the email would really come from Masar, but its link would
lead to the attacker's site, and clicking it would hand them your token
("password reset poisoning").
"""

import os
from urllib.parse import urlencode

from tracker import config


def base_url() -> str:
    """The site's public address, without a trailing slash.

    Development may fall back to the local address; the server must set MASAR_BASE_URL.
    """
    url = os.environ.get("MASAR_BASE_URL")
    if url:
        return url.rstrip("/")
    if os.environ.get("MASAR_DEV") == "1":
        return config.DEV_BASE_URL
    raise RuntimeError("MASAR_BASE_URL is not set. See .env.example.")


def token_link(path: str, token: str) -> str:
    """A full link to `path` carrying the token: base_url + path + ?token=...

    urlencode escapes the token, so it can never change the link's meaning.
    """
    return f"{base_url()}{path}?{urlencode({'token': token})}"
