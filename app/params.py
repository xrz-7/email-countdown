"""Validation of request parameters."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from .errors import BadRequest
from .settings import Settings
from .timeutil import parse_end

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
TEMPLATE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class RenderRequest:
    template: str
    end: datetime
    width: int
    height: int
    transparent: bool
    bg: str | None
    fg: str | None
    accent: str | None
    title: str | None
    sub: str | None
    foot: str | None
    logo: str | None
    lang: str
    frames: int
    step: int


def _text(query: Mapping[str, str], key: str, limit: int = 120) -> str | None:
    raw = (query.get(key) or "").strip()
    if not raw:
        return None
    raw = CONTROL_CHARS.sub("", raw)
    if len(raw) > limit:
        raise BadRequest(f"{key} is too long (max {limit} characters)")
    return raw


def _color(query: Mapping[str, str], key: str) -> str | None:
    raw = (query.get(key) or "").strip()
    if not raw:
        return None
    if not HEX_COLOR.match(raw):
        raise BadRequest(f"{key} must look like #RRGGBB")
    return raw.lower()


def _int(
    query: Mapping[str, str], key: str, default: int, minimum: int, maximum: int
) -> int:
    raw = (query.get(key) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise BadRequest(f"{key} must be an integer") from exc
    if value < minimum or value > maximum:
        raise BadRequest(f"{key} must be between {minimum} and {maximum}")
    return value


def _flag(query: Mapping[str, str], key: str) -> bool:
    return (query.get(key) or "").strip().lower() in {"1", "true", "yes", "on"}


def _logo(query: Mapping[str, str], settings: Settings) -> str | None:
    raw = (query.get("logo") or "").strip()
    if not raw:
        return None
    if not settings.allowed_image_hosts:
        raise BadRequest("logo is disabled; set ALLOWED_IMAGE_HOSTS to enable it")
    parts = urlsplit(raw)
    if parts.scheme != "https" or not parts.hostname:
        raise BadRequest("logo must be an https URL")
    if parts.username or parts.password:
        raise BadRequest("logo must not contain credentials")
    if parts.port not in (None, 443):
        raise BadRequest("logo must use the default https port")
    host = parts.hostname.lower()
    allowed = any(
        host == candidate or host.endswith("." + candidate)
        for candidate in settings.allowed_image_hosts
    )
    if not allowed:
        raise BadRequest("logo host is not allowlisted")
    if len(raw) > 500:
        raise BadRequest("logo URL is too long")
    return raw


def parse_render_request(
    query: Mapping[str, str], settings: Settings, templates: set[str]
) -> RenderRequest:
    template = (query.get("tpl") or settings.default_template).strip()
    if not TEMPLATE_NAME.match(template):
        raise BadRequest("tpl contains invalid characters")
    if template not in templates:
        raise BadRequest(f"unknown template: {template}")

    return RenderRequest(
        template=template,
        end=parse_end(query.get("e", "")),
        width=_int(query, "w", 600, 100, settings.max_width),
        height=_int(query, "h", 220, 40, settings.max_height),
        transparent=_flag(query, "tr"),
        bg=_color(query, "bg"),
        fg=_color(query, "fg"),
        accent=_color(query, "accent"),
        title=_text(query, "title"),
        sub=_text(query, "sub"),
        foot=_text(query, "foot"),
        logo=_logo(query, settings),
        lang=(query.get("lang") or "en").strip()[:8] or "en",
        frames=_int(query, "frames", 12, 1, settings.gif_max_frames),
        step=_int(query, "step", 1, 1, 60),
    )
