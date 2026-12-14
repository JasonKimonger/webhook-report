"""Form submission: a respondent's answers plus optional 1-5 ratings, as a client/lead brief."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from .. import charts
from ..schema import Summary
from .base import ReportType


class Respondent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=200)
    role: str | None = Field(default=None, max_length=120)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=300)
    answer: str = Field(max_length=5000)


class Rating(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=120)
    score: int = Field(ge=1, le=5)


class FormData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    form_name: str = Field(min_length=1, max_length=200)
    submitted_at: datetime
    respondent: Respondent
    answers: list[Answer] = Field(default_factory=list, max_length=200)
    ratings: list[Rating] = Field(default_factory=list, max_length=50)


def metrics(d: FormData) -> dict:
    answered = [a for a in d.answers if a.answer.strip()]
    avg = sum(r.score for r in d.ratings) / len(d.ratings) if d.ratings else None
    return {
        "answered": len(answered),
        "total_questions": len(d.answers),
        "avg_rating": avg,
        "low_ratings": [r.label for r in d.ratings if r.score <= 2],
        "high_ratings": [r.label for r in d.ratings if r.score >= 4],
    }


def make_charts(d: FormData, m: dict, accent: str) -> list[tuple[str, str]]:
    if len(d.ratings) < 2:
        return []
    return [("Ratings (1-5)", charts.hbar([r.label for r in d.ratings], [r.score for r in d.ratings],
                                         accent, value_fmt="{:.0f}"))]


def fallback_summary(d: FormData, m: dict) -> Summary:
    who = d.respondent.name + (f" ({d.respondent.company})" if d.respondent.company else "")
    points = [f"{who} answered {m['answered']} of {m['total_questions']} questions on '{d.form_name}'."]
    if m["avg_rating"] is not None:
        points.append(f"Average rating: {m['avg_rating']:.1f} / 5.")
    if m["high_ratings"]:
        points.append("Rated highly: " + ", ".join(m["high_ratings"]) + ".")
    risks = []
    if m["low_ratings"]:
        risks.append("Rated low: " + ", ".join(m["low_ratings"]) + ".")
    if m["answered"] < m["total_questions"]:
        risks.append(f"{m['total_questions'] - m['answered']} question(s) left blank.")
    return Summary(
        headline=f"New '{d.form_name}' submission from {who}.",
        key_points=points,
        risks=risks,
        recommendation="Follow up with the respondent within one business day.",
    )


REPORT = ReportType(
    name="form_submission",
    label="Form Submission Brief",
    model=FormData,
    template="form_submission.html.j2",
    metrics=metrics,
    charts=make_charts,
    fallback_summary=fallback_summary,
)
