"""What a report type provides. Adding a new report = one module + one template + one registry line."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel

from ..schema import Summary


@dataclass(frozen=True)
class ReportType:
    name: str                                   # the envelope's report_type
    label: str                                  # human title, e.g. "Sales Summary"
    model: type[BaseModel]                      # validates envelope.data
    template: str                               # file in templates/
    metrics: Callable[[Any], dict]              # data -> numbers/tables the template shows
    charts: Callable[[Any, dict, str], list[tuple[str, str]]]   # (data, metrics, accent) -> [(caption, png_b64)]
    fallback_summary: Callable[[Any, dict], Summary]            # used when Claude is off or fails
