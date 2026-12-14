"""The webhook envelope and the summary model shared by every report type."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ai_summary: bool = True


class Envelope(BaseModel):
    """What every webhook carries. `data` is validated later by the report type's own model."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    report_type: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    prepared_for: str | None = Field(default=None, max_length=200)
    accent_color: str = Field(default="#2F5BEA", pattern=r"^#[0-9A-Fa-f]{6}$")
    data: dict[str, Any]
    options: Options = Options()


class Summary(BaseModel):
    """Executive summary block. Written by Claude, or by a deterministic fallback."""

    headline: str = Field(description="One sentence: the single most important takeaway.")
    key_points: list[str] = Field(description="3-5 short factual bullet points drawn from the data.")
    risks: list[str] = Field(description="0-3 risks or concerns visible in the data; empty if none.")
    recommendation: str = Field(description="One concrete next step for the reader.")
