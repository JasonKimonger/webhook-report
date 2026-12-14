"""envelope → validated data → metrics + charts + summary → PDF → Drive."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Protocol

from .render import html_to_pdf, render_html
from .report_types import REGISTRY, ReportType
from .schema import Envelope, Summary

log = logging.getLogger(__name__)


class Summarizer(Protocol):
    def __call__(self, report: ReportType, title: str, data, metrics: dict) -> Summary | None: ...


class Uploader(Protocol):
    def upload(self, folder: list[str], filename: str, pdf: bytes) -> dict: ...


def filename_for(env: Envelope) -> str:
    """Deterministic, so a redelivered webhook lands on the same Drive file."""
    return f"{env.report_type}_{env.event_id}.pdf"


def folder_for(env: Envelope, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    return [env.report_type, now.strftime("%Y-%m")]


def build_pdf(env: Envelope, summarizer: Summarizer | None) -> tuple[bytes, str]:
    """Return (pdf_bytes, summary_source). `env.data` must already validate for its report type."""
    report = REGISTRY[env.report_type]
    data = report.model.model_validate(env.data)
    metrics = report.metrics(data)
    title = env.title or report.label

    summary, source = None, "template"
    if summarizer and env.options.ai_summary:
        try:
            summary = summarizer(report, title, data, metrics)
        except Exception:  # the report must still ship if the model call fails
            log.exception("AI summary failed; using template summary")
        if summary:
            source = "claude"
    if summary is None:
        summary = report.fallback_summary(data, metrics)

    html = render_html(
        report.template,
        title=title,
        label=report.label,
        prepared_for=env.prepared_for,
        accent=env.accent_color,
        event_id=env.event_id,
        data=data,
        m=metrics,
        summary=summary,
        summary_source=source,
        charts=report.charts(data, metrics, env.accent_color),
    )
    return html_to_pdf(html), source
