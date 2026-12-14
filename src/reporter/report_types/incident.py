"""Incident report: severity, impact window, timeline, root cause and action items."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .. import charts
from ..schema import Summary
from .base import ReportType


class TimelineEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    at: datetime
    event: str = Field(min_length=1, max_length=500)


class ActionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str = Field(min_length=1, max_length=300)
    owner: str = Field(default="Unassigned", max_length=100)
    due: date | None = None
    done: bool = False


class IncidentData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    incident_id: str = Field(min_length=1, max_length=60)
    severity: Literal["SEV1", "SEV2", "SEV3", "SEV4"]
    service: str = Field(min_length=1, max_length=120)
    started_at: datetime
    resolved_at: datetime | None = None
    impact: str = Field(min_length=1, max_length=2000)
    customers_affected: int | None = Field(default=None, ge=0)
    root_cause: str | None = Field(default=None, max_length=3000)
    timeline: list[TimelineEvent] = Field(default_factory=list, max_length=200)
    action_items: list[ActionItem] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _order(self):
        if self.resolved_at and self.resolved_at < self.started_at:
            raise ValueError("resolved_at is before started_at")
        self.timeline.sort(key=lambda e: e.at)
        return self


def metrics(d: IncidentData) -> dict:
    minutes = int((d.resolved_at - d.started_at).total_seconds() // 60) if d.resolved_at else None
    open_items = [a for a in d.action_items if not a.done]
    return {
        "status": "Resolved" if d.resolved_at else "Ongoing",
        "duration_min": minutes,
        "duration_text": f"{minutes // 60}h {minutes % 60}m" if minutes is not None else "ongoing",
        "open_actions": len(open_items),
        "total_actions": len(d.action_items),
        "unowned_actions": sum(1 for a in open_items if a.owner == "Unassigned"),
    }


def make_charts(d: IncidentData, m: dict, accent: str) -> list[tuple[str, str]]:
    if len(d.action_items) < 2:
        return []
    owners: dict[str, int] = {}
    for a in d.action_items:
        if not a.done:
            owners[a.owner] = owners.get(a.owner, 0) + 1
    if not owners:
        return []
    return [("Open action items by owner", charts.hbar(list(owners), list(owners.values()), accent))]


def fallback_summary(d: IncidentData, m: dict) -> Summary:
    points = [
        f"{d.severity} incident on {d.service}, status: {m['status'].lower()} ({m['duration_text']}).",
        f"Impact: {d.impact}",
    ]
    if d.customers_affected is not None:
        points.append(f"Customers affected: {d.customers_affected:,}.")
    points.append(f"{m['open_actions']} of {m['total_actions']} action items are still open.")
    risks = []
    if not d.root_cause:
        risks.append("Root cause has not been identified yet.")
    if m["unowned_actions"]:
        risks.append(f"{m['unowned_actions']} open action item(s) have no owner.")
    if not d.resolved_at:
        risks.append("The incident is still ongoing.")
    return Summary(
        headline=f"{d.incident_id}: {d.severity} on {d.service} ({m['status'].lower()}).",
        key_points=points,
        risks=risks,
        recommendation="Assign an owner and due date to every open action item." if m["open_actions"]
        else "Close out the post-incident review.",
    )


REPORT = ReportType(
    name="incident",
    label="Incident Report",
    model=IncidentData,
    template="incident.html.j2",
    metrics=metrics,
    charts=make_charts,
    fallback_summary=fallback_summary,
)
