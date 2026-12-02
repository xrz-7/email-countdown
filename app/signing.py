"""HMAC signing for image URLs.

Every visual parameter is signed so the service cannot be used as an
open-ended image renderer. `cb` and `u` are deliberately unsigned: they exist
only to defeat client-side image caching.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from collections.abc import Mapping
from urllib.parse import quote

SIGNED_KEYS = frozenset(
    {
        "e",
        "tpl",
        "w",
        "h",
        "tr",
        "bg",
        "fg",
        "accent",
        "title",
        "sub",
        "foot",
        "logo",
        "lang",
        "frames",
        "step",
    }
)
UNSIGNED_KEYS = ("cb", "u")


def canonical(params: Mapping[str, object]) -> str:
    """Stable query string covering signed keys only."""
    pairs = []
    for key in sorted(params):
        if key not in SIGNED_KEYS:
            continue
        value = params[key]
        if value is None:
            continue
        text = str(value)
        if text == "":
            continue
        pairs.append(f"{quote(key, safe='')}={quote(text, safe='')}")
    return "&".join(pairs)


def sign(secret: str, params: Mapping[str, object]) -> str:
    digest = hmac.new(
        secret.encode("utf-8"), canonical(params).encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:22]


def verify(secret: str, params: Mapping[str, object], signature: str) -> bool:
    if not signature:
        return False
    return hmac.compare_digest(sign(secret, params), signature)


def build_url_with_secret(
    secret: str,
    base_url: str,
    params: Mapping[str, object],
    kind: str = "png",
) -> str:
    """Build a signed absolute URL, keeping cache-busting params unsigned."""
    signed = canonical(params)
    extras = [
        f"{key}={quote(str(params[key]), safe='')}"
        for key in UNSIGNED_KEYS
        if params.get(key)
    ]
    query = "&".join(part for part in (signed, "&".join(extras)) if part)
    url = f"{base_url.rstrip('/')}/t/{sign(secret, params)}.{kind}"
    return f"{url}?{query}" if query else url
