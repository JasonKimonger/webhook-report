"""Jinja2 HTML → PDF bytes (xhtml2pdf: pure Python, no system libraries)."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from xhtml2pdf import pisa

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"


class RenderError(RuntimeError):
    pass


def _money(v: float, cur: str = "USD", decimals: int = 0) -> str:
    return f"{cur} {v:,.{decimals}f}"


def _pct(v: float | None, signed: bool = False) -> str:
    if v is None:
        return "n/a"
    return f"{v:+.1f}%" if signed else f"{v:.0f}%"


def _dt(v) -> str:
    return v.strftime("%Y-%m-%d %H:%M UTC") if isinstance(v, datetime) else str(v)


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html", "j2"]),  # payload and model text can never inject markup
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters.update(money=_money, pct=_pct, dt=_dt)
    return env


_ENV = _env()


def render_html(template: str, **ctx) -> str:
    ctx.setdefault("generated_at", datetime.now(timezone.utc))
    return _ENV.get_template(template).render(**ctx)


def html_to_pdf(html: str) -> bytes:
    out = io.BytesIO()
    result = pisa.CreatePDF(html, dest=out, encoding="utf-8")
    if result.err:
        raise RenderError(f"PDF rendering failed with {result.err} error(s)")
    return out.getvalue()
