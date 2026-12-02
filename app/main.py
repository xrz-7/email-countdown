"""FastAPI application: signed countdown images plus a private preview page."""

from __future__ import annotations

import html
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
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

def _image_headers() -> dict[str, str]:
    if settings.edge_cache_seconds > 0:
        cache = (
            f"public, max-age={settings.edge_cache_seconds}, "
            f"s-maxage={settings.edge_cache_seconds}"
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
    return Response(content=body, media_type=media_type, headers=_image_headers())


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
    end = (datetime.now(tz) + timedelta(days=1)).replace(
        minute=0, second=0, microsecond=0
    )
    return end.isoformat()


def _form_values(query: dict[str, str]) -> dict[str, str]:
    values = {
        "key": query.get("key", ""),
        "tpl": query.get("tpl") or settings.default_template,
        "e": query.get("e") or _default_end(),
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


@app.get("/preview", response_class=HTMLResponse)
async def preview(request: Request) -> HTMLResponse:
    query = dict(request.query_params)
    if settings.preview_key and query.get("key") != settings.preview_key:
        return HTMLResponse("<h1>403</h1><p>Invalid preview key.</p>", status_code=403)

    values = _form_values(query)
    templates = renderer.list_templates()
    image_url = ""
    snippet = ""
    error = ""
    end_local = ""
    kind = "gif" if values["kind"] == "gif" else "png"

    if "e" in query:
        try:
            params = _params_from_values(values)
            params["cb"] = str(int(time.time()))
            render_request = parse_render_request(params, settings, set(templates))
            image_url = build_url_with_secret(
                settings.secret, settings.public_base_url, params, kind
            )
            countdown = compute(render_request.end)
            end_local = countdown.end_local
            if kind == "png":
                alt = f"{values['title'] or 'Sale'} ends {countdown.end_local}"
                snippet = (
                    f'<a href="https://maxmake.com/">'
                    f'<img src="{html.escape(image_url, quote=True)}" '
                    f'width="{render_request.width}" height="{render_request.height}" '
                    f'alt="{html.escape(alt, quote=True)}" '
                    f'style="display:block;border:0;max-width:100%;height:auto;"></a>'
                )
        except BadRequest as exc:
            error = str(exc)

    page = ui.get_template("preview.html").render(
        values=values,
        templates=templates,
        image_url=image_url,
        snippet=snippet,
        error=error,
        end_local=end_local,
        kind=kind,
        public_base=settings.public_base_url,
    )
    return HTMLResponse(page)


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    suffix = f"?key={settings.preview_key}" if settings.preview_key else ""
    return HTMLResponse(
        "<!doctype html><meta charset='utf-8'>"
        "<title>Email Countdown</title>"
        "<body style='font:16px system-ui;padding:40px;max-width:720px;margin:auto'>"
        "<h1>Email Countdown</h1>"
        "<p>Self-hosted dynamic countdown images for email.</p>"
        f"<p><a href='/preview{suffix}'>Open the preview builder</a></p>"
        "<p>Health check: <a href='/healthz'>/healthz</a></p>"
        "</body>"
    )
