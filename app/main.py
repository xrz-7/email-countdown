"""FastAPI application: signed countdown images plus a private preview page."""

from __future__ import annotations

import html
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .errors import BadRequest
from .params import parse_render_request
from .renderer import Renderer
from .settings import UI_DIR, load_settings
from .signing import build_url_with_secret, verify
from .timeutil import compute

settings = load_settings()
renderer = Renderer(settings)
ui = Environment(
    loader=FileSystemLoader(UI_DIR),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)

def _image_headers(kind: str = "png") -> dict[str, str]:
    if kind == "gif":
        seconds = settings.gif_edge_cache_seconds
    else:
        seconds = settings.edge_cache_seconds
    if seconds > 0:
        cache = (
            f"public, max-age={seconds}, "
            f"s-maxage={seconds}"
        )
        headers = {"Cache-Control": cache}
    else:
        headers = {
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
        }
    headers["X-Robots-Tag"] = "noindex, nofollow"
    return headers


@asynccontextmanager
async def lifespan(_: FastAPI):
    await renderer.start()
    try:
        yield
    finally:
        await renderer.stop()


app = FastAPI(
    title="Email Countdown",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


async def _serve(signature: str, request: Request, kind: str) -> Response:
    query = dict(request.query_params)
    if not verify(settings.secret, query, signature):
        return PlainTextResponse("Not found", status_code=404)
    try:
        render_request = parse_render_request(
            query, settings, set(renderer.list_templates())
        )
        now = datetime.now(timezone.utc)
        if kind == "gif":
            body = await renderer.render_gif(render_request, now)
            media_type = "image/gif"
        else:
            body = await renderer.render_png(render_request, now)
            media_type = "image/png"
    except BadRequest as exc:
        return PlainTextResponse(str(exc), status_code=400)
    return Response(
        content=body, media_type=media_type, headers=_image_headers(kind)
    )


@app.get("/t/{signature}.png")
async def timer_png(signature: str, request: Request) -> Response:
    return await _serve(signature, request, "png")


@app.get("/t/{signature}.gif")
async def timer_gif(signature: str, request: Request) -> Response:
    return await _serve(signature, request, "gif")


@app.get("/healthz")
async def healthz() -> JSONResponse:
    return JSONResponse({"ok": True, "templates": renderer.list_templates()})


def _default_end() -> str:
    tz = timezone(timedelta(hours=settings.default_utc_offset_hours))
    end = (datetime.now(tz) + timedelta(days=3)).replace(
        hour=23, minute=59, second=0, microsecond=0
    )
    return end.isoformat()


def _form_values(query: dict[str, str]) -> dict[str, str]:
    values = {
        "key": query.get("key", ""),
        "tpl": query.get("tpl") or settings.default_template,
        "e": _normalize_end(query.get("e") or _default_end()),
        "w": query.get("w") or "600",
        "h": query.get("h") or "220",
        "bg": query.get("bg", ""),
        "fg": query.get("fg", ""),
        "accent": query.get("accent", ""),
        "title": query.get("title", ""),
        "sub": query.get("sub", ""),
        "foot": query.get("foot", ""),
        "logo": query.get("logo", ""),
        "lang": query.get("lang") or "en",
        "tr": query.get("tr", ""),
        "kind": query.get("kind") or "png",
        "frames": query.get("frames") or "12",
        "step": query.get("step") or "1",
    }
    return values


def _params_from_values(values: dict[str, str]) -> dict[str, str]:
    params = {
        key: value
        for key, value in values.items()
        if key not in {"key", "kind", "tr"} and value != ""
    }
    if values.get("tr"):
        params["tr"] = "1"
    return params


TEMPLATE_LABELS = {
    "bfcm": "黑五 · 大字",
    "minimal": "极简 · 一行",
    "tiles": "卡片 · 四格",
    "stripe": "色块 · 横幅",
    "ghost": "透明 · 无底",
}


def _normalize_end(raw: str) -> str:
    """Accept `2026-12-01T15:00` from the datetime picker and pin the offset."""
    text = (raw or "").strip()
    if not text or text.endswith(("Z", "z")):
        return text
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return text
    if parsed.tzinfo is not None:
        return text
    offset = timedelta(hours=settings.default_utc_offset_hours)
    return parsed.replace(tzinfo=timezone(offset)).isoformat()


def _mint(values: dict[str, str]) -> tuple[str, str, str]:
    """Build the signed image URL plus the Klaviyo-ready HTML snippet."""
    kind = "gif" if values.get("kind") == "gif" else "png"
    params = _params_from_values(values)
    params["cb"] = str(int(time.time()))
    render_request = parse_render_request(
        params, settings, set(renderer.list_templates())
    )
    image_url = build_url_with_secret(
        settings.secret, settings.public_base_url, params, kind
    )
    countdown = compute(render_request.end)
    alt = f"{values.get('title') or 'Sale'} ends {countdown.end_local}"
    snippet = (
        '<table role="presentation" width="100%" border="0" cellpadding="0" cellspacing="0" '
        'style="background-color:transparent;">'
        '<tr><td align="center" style="text-align:center;background-color:transparent;">'
        '<a href="https://maxmake.com/" style="text-decoration:none;border:0;">'
        f'<img src="{html.escape(image_url, quote=True)}" '
        f'width="{render_request.width}" border="0" '
        f'alt="{html.escape(alt, quote=True)}" '
        'style="display:block;margin:0 auto;max-width:100%;height:auto;border:0;">'
        '</a>'
        '</td></tr></table>'
    )
    return image_url, snippet, countdown.end_local


def _preview_key_ok(query: dict[str, str]) -> bool:
    return not settings.preview_key or query.get("key") == settings.preview_key


@app.get("/preview", response_class=HTMLResponse)
async def preview(request: Request) -> HTMLResponse:
    query = dict(request.query_params)
    if not _preview_key_ok(query):
        return HTMLResponse("<h1>403</h1><p>Invalid preview key.</p>", status_code=403)

    values = _form_values(query)
    templates = [
        {"name": name, "label": TEMPLATE_LABELS.get(name, name)}
        for name in renderer.list_templates()
    ]
    image_url = ""
    snippet = ""
    error = ""
    end_local = ""
    if "e" in query:
        try:
            image_url, snippet, end_local = _mint(values)
        except BadRequest as exc:
            error = str(exc)

    page = ui.get_template("studio.html").render(
        values=values,
        templates=templates,
        image_url=image_url,
        snippet=snippet,
        error=error,
        end_local=end_local,
        kind="gif" if values["kind"] == "gif" else "png",
        public_base=settings.public_base_url,
    )
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


@app.get("/api/mint")
async def api_mint(request: Request) -> JSONResponse:
    query = dict(request.query_params)
    if not _preview_key_ok(query):
        return JSONResponse({"error": "invalid preview key"}, status_code=403)
    try:
        image_url, snippet, end_local = _mint(_form_values(query))
    except BadRequest as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(
        {"image_url": image_url, "snippet": snippet, "end_local": end_local},
        headers={"Cache-Control": "no-store"},
    )


THUMB_END = datetime(2030, 1, 1, 0, 0, 0, tzinfo=timezone(timedelta(hours=8)))
THUMB_NOW = THUMB_END - timedelta(days=3, hours=12, minutes=5, seconds=40)


@app.get("/thumb/{name}.png")
async def thumb(name: str) -> Response:
    available = renderer.list_templates()
    if name not in available:
        return PlainTextResponse("Not found", status_code=404)
    render_request = parse_render_request(
        {"tpl": name, "e": THUMB_END.isoformat(), "w": "600", "h": "220"},
        settings,
        set(available),
    )
    body = await renderer.render_png(render_request, THUMB_NOW)
    return Response(
        content=body,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=600, s-maxage=600",
            "X-Robots-Tag": "noindex, nofollow",
        },
    )


@app.get("/studio")
async def studio() -> Response:
    suffix = f"?key={quote(settings.preview_key)}" if settings.preview_key else ""
    return RedirectResponse(url=f"preview{suffix}", status_code=302)


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    suffix = f"?key={settings.preview_key}" if settings.preview_key else ""
    return HTMLResponse(
        "<!doctype html><meta charset='utf-8'>"
        "<title>Email Countdown</title>"
        "<body style='font:16px system-ui;padding:40px;max-width:720px;margin:auto'>"
        "<h1>Email Countdown</h1>"
        "<p>Self-hosted dynamic countdown images for email.</p>"
        "<p><a href='studio'>Open the countdown studio</a> "
        f"(direct link: <a href='preview{suffix}'>preview</a>)</p>"
        "<p>Health check: <a href='healthz'>/healthz</a></p>"
        "</body>"
    )
