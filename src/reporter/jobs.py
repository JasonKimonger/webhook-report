"""In-memory job store with idempotency by event_id.

Memory is lost when the server restarts; Drive-side de-duplication by filename covers that case.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


@dataclass
class Job:
    job_id: str
    event_id: str
    report_type: str
    status: str = "queued"          # queued | running | done | failed
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    finished_at: str | None = None
    filename: str | None = None
    drive_url: str | None = None
    local_path: str | None = None       # set when Drive isn't configured
    summary_source: str | None = None   # claude | template
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class JobStore:
    def __init__(self, max_jobs: int = 1000):
        self._jobs: dict[str, Job] = {}
        self._by_event: dict[str, str] = {}
        self._lock = threading.Lock()
        self._max = max_jobs

    def create_or_get(self, event_id: str, report_type: str) -> tuple[Job, bool]:
        """Return (job, created). A failed job for the same event is replaced so senders can retry."""
        with self._lock:
            existing_id = self._by_event.get(event_id)
            if existing_id:
                job = self._jobs[existing_id]
                if job.status != "failed":
                    return job, False
            job = Job(job_id=uuid.uuid4().hex[:16], event_id=event_id, report_type=report_type)
            self._jobs[job.job_id] = job
            self._by_event[event_id] = job.job_id
            while len(self._jobs) > self._max:  # drop oldest
                old = next(iter(self._jobs))
                self._by_event.pop(self._jobs.pop(old).event_id, None)
            return job, True

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def update(self, job: Job, **changes) -> None:
        with self._lock:
            for k, v in changes.items():
                setattr(job, k, v)
            if changes.get("status") in ("done", "failed"):
                job.finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
