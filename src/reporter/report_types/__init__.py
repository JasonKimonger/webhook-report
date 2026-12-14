"""Registry of report types, keyed by the envelope's `report_type`."""

from __future__ import annotations

from . import form_submission, incident, sales_summary
from .base import ReportType

REGISTRY: dict[str, ReportType] = {
    r.name: r for r in (sales_summary.REPORT, incident.REPORT, form_submission.REPORT)
}

__all__ = ["REGISTRY", "ReportType"]
