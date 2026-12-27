"""Which addresses may be opened at all."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import ScreenError

_HOST = re.compile(r"[\w-]+(\.[\w-]+)*\.?|[0-9a-f.%]*:[0-9a-f:.%]*", re.I)


def web_url(text: str) -> str:
    """A web address from what was asked for, or an error. Only http and https are ever opened."""
    text = text.strip()
    if text == "about:blank":
        return text
    if "://" not in text:
        scheme = text.lower().startswith(("javascript:", "data:", "file:", "about:", "chrome:", "view-source:", "tel:", "sms:", "mailto:"))
        if scheme or " " in text or "." not in text and not text.startswith("localhost"):
            raise ScreenError("Give a web address, like example.com.")
        text = "https://" + text
    if not text.lower().startswith(("http://", "https://")):
        raise ScreenError("Only http and https addresses can be opened.")
    try:
        host = urlsplit(text).hostname or ""
    except ValueError:
        host = ""
    if not _HOST.fullmatch(host):
        raise ScreenError("That is not a web address.")
    return text
