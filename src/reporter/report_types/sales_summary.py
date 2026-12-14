"""Sales summary: line items for a period, compared with the previous period and a target."""

from __future__ import annotations

from collections import defaultdict

from pydantic import BaseModel, ConfigDict, Field

from .. import charts
from ..schema import Summary
from .base import ReportType


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product: str = Field(min_length=1, max_length=120)
    region: str = Field(default="Unspecified", max_length=80)
    units: int = Field(ge=0)
    revenue: float = Field(ge=0)


class SalesData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(min_length=1, max_length=60)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    line_items: list[LineItem] = Field(min_length=1, max_length=2000)
    previous_revenue: float | None = Field(default=None, ge=0)
    target_revenue: float | None = Field(default=None, gt=0)


def _group(items: list[LineItem], key: str) -> list[dict]:
    rev: dict[str, float] = defaultdict(float)
    units: dict[str, int] = defaultdict(int)
    for it in items:
        rev[getattr(it, key)] += it.revenue
        units[getattr(it, key)] += it.units
    total = sum(rev.values()) or 1.0
    rows = [{"name": k, "revenue": rev[k], "units": units[k], "share": rev[k] / total} for k in rev]
    return sorted(rows, key=lambda r: r["revenue"], reverse=True)


def metrics(d: SalesData) -> dict:
    total = sum(i.revenue for i in d.line_items)
    units = sum(i.units for i in d.line_items)
    m = {
        "currency": d.currency,
        "total_revenue": total,
        "total_units": units,
        "avg_price": total / units if units else 0.0,
        "change_pct": None,
        "attainment_pct": None,
        "by_product": _group(d.line_items, "product"),
        "by_region": _group(d.line_items, "region"),
    }
    if d.previous_revenue:
        m["change_pct"] = (total - d.previous_revenue) / d.previous_revenue * 100
    if d.target_revenue:
        m["attainment_pct"] = total / d.target_revenue * 100
    return m


def make_charts(d: SalesData, m: dict, accent: str) -> list[tuple[str, str]]:
    out = [("Revenue by product", charts.hbar([r["name"] for r in m["by_product"]],
                                              [r["revenue"] for r in m["by_product"]], accent))]
    if len(m["by_region"]) > 1:
        out.append(("Revenue by region", charts.hbar([r["name"] for r in m["by_region"]],
                                                     [r["revenue"] for r in m["by_region"]], accent)))
    return out


def fallback_summary(d: SalesData, m: dict) -> Summary:
    cur = m["currency"]
    top = m["by_product"][0]
    points = [
        f"Total revenue for {d.period} was {cur} {m['total_revenue']:,.0f} across {m['total_units']:,} units.",
        f"Top product: {top['name']} ({top['share']:.0%} of revenue).",
    ]
    if len(m["by_region"]) > 1:
        points.append(f"Leading region: {m['by_region'][0]['name']}.")
    risks = []
    if m["change_pct"] is not None:
        points.append(f"Revenue changed {m['change_pct']:+.1f}% versus the previous period.")
        if m["change_pct"] < 0:
            risks.append("Revenue declined versus the previous period.")
    if m["attainment_pct"] is not None:
        points.append(f"Target attainment: {m['attainment_pct']:.0f}%.")
        if m["attainment_pct"] < 100:
            risks.append(f"Below target by {100 - m['attainment_pct']:.0f} percentage points.")
    if top["share"] > 0.5:
        risks.append(f"Revenue is concentrated: {top['name']} alone is over half of the total.")
    return Summary(
        headline=f"{d.period}: {cur} {m['total_revenue']:,.0f} in revenue.",
        key_points=points,
        risks=risks,
        recommendation="Review the lowest-performing products and regions against plan.",
    )


REPORT = ReportType(
    name="sales_summary",
    label="Sales Summary",
    model=SalesData,
    template="sales_summary.html.j2",
    metrics=metrics,
    charts=make_charts,
    fallback_summary=fallback_summary,
)
