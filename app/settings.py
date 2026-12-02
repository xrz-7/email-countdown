"""Environment-driven configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
UI_DIR = BASE_DIR / "ui"
STATIC_DIR = BASE_DIR / "static"


def load_env_file(path: Path) -> None:
    """Load a simple KEY=VALUE .env file without overwriting real env vars."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
    if value < minimum or value > maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


@dataclass(frozen=True)
class Settings:
    secret: str
    public_base_url: str = "http://localhost:8000"
    preview_key: str = ""
    default_template: str = "bfcm"
    render_concurrency: int = 4
    cache_seconds: int = 20
    cache_entries: int = 300
    max_width: int = 1200
    max_height: int = 800
    gif_max_frames: int = 20
    allowed_image_hosts: tuple[str, ...] = ()
    default_utc_offset_hours: int = 8
    edge_cache_seconds: int = 0
    gif_edge_cache_seconds: int = 300
    chromium_executable: str = ""


def load_settings() -> Settings:
    load_env_file(BASE_DIR.parent / ".env")

    secret = os.environ.get("TIMER_SECRET", "").strip()
    if len(secret) < 16:
        raise RuntimeError(
            "TIMER_SECRET is missing or too short. Generate one with: "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
        )

    hosts = tuple(
        host.strip().lower().lstrip(".")
        for host in os.environ.get("ALLOWED_IMAGE_HOSTS", "").split(",")
        if host.strip()
    )

    return Settings(
        secret=secret,
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/"),
        preview_key=os.environ.get("PREVIEW_KEY", "").strip(),
        default_template=os.environ.get("DEFAULT_TEMPLATE", "bfcm").strip() or "bfcm",
        render_concurrency=_env_int("RENDER_CONCURRENCY", 4, 1, 32),
        cache_seconds=_env_int("CACHE_SECONDS", 20, 0, 300),
        cache_entries=_env_int("CACHE_ENTRIES", 300, 0, 5000),
        max_width=_env_int("MAX_WIDTH", 1200, 200, 2400),
        max_height=_env_int("MAX_HEIGHT", 800, 60, 1600),
        gif_max_frames=_env_int("GIF_MAX_FRAMES", 20, 1, 60),
        allowed_image_hosts=hosts,
        default_utc_offset_hours=_env_int("DEFAULT_UTC_OFFSET", 8, -12, 14),
        edge_cache_seconds=_env_int("EDGE_CACHE_SECONDS", 0, 0, 3600),
        gif_edge_cache_seconds=_env_int("GIF_EDGE_CACHE_SECONDS", 300, 0, 86400),
        chromium_executable=os.environ.get("CHROMIUM_EXECUTABLE", "").strip(),
    )
