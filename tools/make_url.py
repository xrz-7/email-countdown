#!/usr/bin/env python3
"""Generate a signed countdown image URL and optional HTML snippet."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.settings import load_env_file  # noqa: E402
from app.signing import build_url_with_secret  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", required=True, help="ISO-8601 deadline with offset")
    parser.add_argument("--base", default=None, help="public base URL")
    parser.add_argument("--tpl", default=None, help="template name")
    parser.add_argument("--width", type=int, default=600)
    parser.add_argument("--height", type=int, default=220)
    parser.add_argument("--bg", default=None)
    parser.add_argument("--fg", default=None)
    parser.add_argument("--accent", default=None)
    parser.add_argument("--title", default=None)
    parser.add_argument("--sub", default=None)
    parser.add_argument("--foot", default=None)
    parser.add_argument("--logo", default=None)
    parser.add_argument("--lang", default="en")
    parser.add_argument("--transparent", action="store_true")
    parser.add_argument("--kind", choices=("png", "gif"), default="png")
    parser.add_argument("--frames", type=int, default=12)
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--link", default="https://maxmake.com/")
    parser.add_argument("--html", action="store_true", help="also print HTML snippet")
    args = parser.parse_args()

    load_env_file(ROOT / ".env")
    secret = os.environ.get("TIMER_SECRET", "").strip()
    if not secret:
        print("TIMER_SECRET is not set (env or .env)", file=sys.stderr)
        return 2

    base = args.base or os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000")
    params: dict[str, str] = {
        "e": args.end,
        "tpl": args.tpl or os.environ.get("DEFAULT_TEMPLATE", "bfcm"),
        "w": str(args.width),
        "h": str(args.height),
        "lang": args.lang,
    }
    for key in ("bg", "fg", "accent", "title", "sub", "foot", "logo"):
        value = getattr(args, key)
        if value:
            params[key] = value
    if args.transparent:
        params["tr"] = "1"
    if args.kind == "gif":
        params["frames"] = str(args.frames)
        params["step"] = str(args.step)

    url = build_url_with_secret(secret, base, params, args.kind)
    print(url)

    if args.html:
        alt = f"{args.title or 'Sale'} ends {args.end}"
        src = url.replace("&", "&amp;")
        print()
        print(
            f'<a href="{args.link}"><img src="{src}" width="{args.width}" '
            f'height="{args.height}" alt="{alt}" '
            f'style="display:block;border:0;max-width:100%;height:auto;"></a>'
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
