"""HTML/CSS template rendering via headless Chromium."""

from __future__ import annotations

import asyncio
import base64
import io
import os
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any

from jinja2 import Environment, FileSystemLoader, TemplateNotFound, select_autoescape
from PIL import Image
from playwright.async_api import Browser, BrowserContext, Playwright, async_playwright

from .errors import BadRequest
from .params import RenderRequest
from .settings import STATIC_DIR, TEMPLATES_DIR, Settings
from .timeutil import compute

MIME_TYPES = {
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


class Renderer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.env = Environment(
            loader=FileSystemLoader(TEMPLATES_DIR),
            autoescape=select_autoescape(["html"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.env.globals["asset"] = self._asset_uri
        self.env.globals["font_face"] = self._font_face

        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._semaphore = asyncio.Semaphore(settings.render_concurrency)
        self._cache: OrderedDict[Any, bytes] = OrderedDict()

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        launch_options: dict[str, Any] = {
            "args": [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--font-render-hinting=none",
                "--disable-lcd-text",
            ]
        }
        if self.settings.chromium_executable:
            launch_options["executable_path"] = self.settings.chromium_executable
        self._browser = await self._playwright.chromium.launch(**launch_options)
        self._context = await self._browser.new_context(
            device_scale_factor=2,
            java_script_enabled=True,
            bypass_csp=True,
        )
        self._context.set_default_timeout(10_000)

    async def stop(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    def list_templates(self) -> list[str]:
        return sorted(
            path.stem
            for path in TEMPLATES_DIR.glob("*.html")
            if not path.stem.startswith("_")
        )

    def _asset_uri(self, name: str) -> str:
        root = STATIC_DIR.resolve()
        path = (root / name).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            return ""
        if not path.is_file():
            return ""
        mime = MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    def _font_face(self, filename: str, family: str, weight: int = 400) -> str:
        uri = self._asset_uri(f"fonts/{filename}")
        if not uri:
            return ""
        fmt = {".woff2": "woff2", ".woff": "woff", ".ttf": "truetype", ".otf": "opentype"}.get(
            os.path.splitext(filename)[1].lower(), "woff2"
        )
        return (
            f"@font-face{{font-family:'{family}';src:url('{uri}') format('{fmt}');"
            f"font-weight:{weight};font-style:normal;font-display:block;}}"
        )

    @staticmethod
    def _is_transparent(request: RenderRequest) -> bool:
        """The ghost template is transparent by design, without needing tr=1."""
        return request.transparent or request.template == "ghost"

    def _template_context(self, request: RenderRequest, now: datetime) -> dict[str, Any]:
        countdown = compute(request.end, now)
        return {
            "days": countdown.days,
            "hours": countdown.hours,
            "minutes": countdown.minutes,
            "seconds": countdown.seconds,
            "dd": countdown.dd,
            "hh": countdown.hh,
            "mm": countdown.mm,
            "ss": countdown.ss,
            "total_hours": countdown.total_hours,
            "total_seconds": countdown.total_seconds,
            "ended": countdown.ended,
            "end_local": countdown.end_local,
            "end_iso": countdown.end_iso,
            "now_iso": now.isoformat(),
            "title": request.title,
            "sub": request.sub,
            "foot": request.foot,
            "bg": request.bg,
            "fg": request.fg,
            "accent": request.accent,
            "logo": request.logo,
            "lang": request.lang,
            "width": request.width,
            "height": request.height,
            "transparent": self._is_transparent(request),
        }

    def _render_html(self, request: RenderRequest, now: datetime) -> str:
        try:
            template = self.env.get_template(f"{request.template}.html")
        except TemplateNotFound as exc:
            raise BadRequest(f"unknown template: {request.template}") from exc
        return template.render(**self._template_context(request, now))

    async def _render_html_png(
        self,
        request: RenderRequest,
        now: datetime,
        scale: str = "device",
        settle: bool = True,
    ) -> bytes:
        if self._context is None:
            raise RuntimeError("renderer is not started")
        html = self._render_html(request, now)

        async with self._semaphore:
            page = await self._context.new_page()
            try:
                await page.set_viewport_size(
                    {"width": request.width, "height": request.height}
                )
                await page.set_content(html, wait_until="load")
                if settle:
                    try:
                        await page.wait_for_load_state("networkidle", timeout=4_000)
                    except Exception:
                        pass
                await page.evaluate("async () => { await document.fonts.ready; return true; }")
                return await page.screenshot(
                    type="png",
                    omit_background=self._is_transparent(request),
                    scale="css" if scale == "css" else "device",
                )
            finally:
                await page.close()

    def _cache_key(
        self, request: RenderRequest, now: datetime, kind: str
    ) -> tuple[Any, ...] | None:
        if self.settings.cache_entries <= 0 or self.settings.cache_seconds <= 0:
            return None
        bucket = int(now.timestamp() // self.settings.cache_seconds)
        return (request, bucket, kind)

    def _cache_get(self, key: tuple[Any, ...] | None) -> bytes | None:
        if key is None:
            return None
        value = self._cache.get(key)
        if value is not None:
            self._cache.move_to_end(key)
        return value

    def _cache_put(self, key: tuple[Any, ...] | None, body: bytes) -> None:
        if key is None:
            return
        self._cache[key] = body
        self._cache.move_to_end(key)
        while len(self._cache) > self.settings.cache_entries:
            self._cache.popitem(last=False)

    async def render_png(
        self, request: RenderRequest, now: datetime | None = None
    ) -> bytes:
        now = now or datetime.now(timezone.utc)
        key = self._cache_key(request, now, "png")
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        body = await self._render_html_png(request, now)
        self._cache_put(key, body)
        return body

    async def render_gif(
        self, request: RenderRequest, now: datetime | None = None
    ) -> bytes:
        now = now or datetime.now(timezone.utc)
        key = self._cache_key(request, now, "gif")
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        frames_png = await asyncio.gather(
            *[
                self._render_html_png(
                    request, now + timedelta(seconds=index * request.step),
                    scale="device", settle=False,
                )
                for index in range(request.frames)
            ]
        )
        images: list[Image.Image] = [
            Image.open(io.BytesIO(png)).convert("RGBA") for png in frames_png
        ]

        transparent = self._is_transparent(request)
        frames, save_extra = _prepare_gif_frames(images, transparent)
        buffer = io.BytesIO()
        frames[0].save(
            buffer,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=request.step * 1000,
            loop=0,
            disposal=2 if transparent else 1,
            optimize=not transparent,
            **save_extra,
        )
        body = buffer.getvalue()
        self._cache_put(key, body)
        return body


def _prepare_gif_frames(
    images: list[Image.Image], transparent: bool
) -> tuple[list[Image.Image], dict[str, int]]:
    """Convert frames to GIF-friendly P mode.

    Pillow cannot reliably write multiple RGBA frames directly (it raises
    "invalid palette size"), so quantize explicitly. For transparent output we
    reserve palette index 255 for fully transparent pixels.
    """
    if not transparent:
        return (
            [
                image.convert("RGB").quantize(
                    colors=256,
                    method=Image.Quantize.MEDIANCUT,
                    dither=Image.Dither.NONE,
                )
                for image in images
            ],
            {},
        )

    frames: list[Image.Image] = []
    for image in images:
        rgba = image.convert("RGBA")
        mask = rgba.getchannel("A").point(lambda alpha: 255 if alpha < 96 else 0)
        frame = rgba.convert("RGB").quantize(
            colors=256,
            method=Image.Quantize.MEDIANCUT,
            dither=Image.Dither.NONE,
        )
        frame.paste(255, mask=mask)
        frames.append(frame)
    return frames, {"transparency": 255}
