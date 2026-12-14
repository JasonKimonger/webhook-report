"""FastAPI service: signed webhook in → 202 + job id → PDF report filed in Google Drive."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from . import security
from .ai_summary import ClaudeSummarizer
from .config import Settings, load_settings
from .drive import DriveUploader
from .jobs import Job, JobStore
from .pipeline import Summarizer, Uploader, build_pdf, filename_for, folder_for
from .report_types import REGISTRY
from .schema import Envelope

log = logging.getLogger("reporter")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(
    settings: Settings | None = None,
    summarizer: Summarizer | None = None,
    uploader: Uploader | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    if summarizer is None and settings.ai_enabled:
        summarizer = ClaudeSummarizer(api_key=settings.anthropic_api_key, model=settings.claude_model)
    if uploader is None and settings.drive_enabled:
        uploader = DriveUploader(settings.drive_webhook_url, settings.drive_webhook_token)
    local_dir = Path(settings.local_output_dir).resolve()
    if uploader is None:
        log.warning("DRIVE_WEBHOOK_URL/TOKEN not set: reports will be saved locally under %s", local_dir)

    app = FastAPI(title="Webhook Report Generator", version="0.1.0")
    jobs = JobStore()
    app.state.jobs = jobs

    def run(job: Job, env: Envelope) -> None:
        jobs.update(job, status="running")
        try:
            pdf, source = build_pdf(env, summarizer)
            filename = filename_for(env)
            changes = {"filename": filename, "summary_source": source}
            if uploader:
                result = uploader.upload(folder_for(env), filename, pdf)
                changes["drive_url"] = result["url"]
            else:
                path = local_dir.joinpath(*folder_for(env), filename)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(pdf)
                changes["local_path"] = str(path)
            jobs.update(job, status="done", **changes)
            log.info("job %s done: %s (%d bytes, summary=%s)", job.job_id, filename, len(pdf), source)
        except Exception as e:
            log.exception("job %s failed", job.job_id)
            jobs.update(job, status="failed", error=f"{type(e).__name__}: {e}"[:500])

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "report_types": sorted(REGISTRY), "ai_summary": summarizer is not None,
                "drive": uploader is not None}

    @app.post("/webhook", status_code=202)
    async def webhook(request: Request, background: BackgroundTasks):
        body = await request.body()
        if len(body) > settings.max_body_bytes:
            raise HTTPException(413, "payload too large")
        try:
            security.verify(settings.webhook_secret, request.headers.get("X-Timestamp"),
                            request.headers.get("X-Signature"), body, settings.max_skew_seconds)
        except security.SignatureError as e:
            raise HTTPException(401, str(e)) from None

        try:
            env = Envelope.model_validate(json.loads(body))
        except (ValueError, ValidationError) as e:
            return _invalid(e)
        report = REGISTRY.get(env.report_type)
        if report is None:
            return JSONResponse({"detail": f"unknown report_type '{env.report_type}'",
                                 "known": sorted(REGISTRY)}, status_code=422)
        try:  # validate data now, so the sender gets the error instead of a failed job later
            report.model.model_validate(env.data)
        except ValidationError as e:
            return _invalid(e, prefix=["data"])

        job, created = jobs.create_or_get(env.event_id, env.report_type)
        if created:
            background.add_task(run, job, env)
        return JSONResponse({"job_id": job.job_id, "status": job.status, "duplicate": not created,
                             "status_url": f"/jobs/{job.job_id}"}, status_code=202 if created else 200)

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str):
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "unknown job")
        return job.to_dict()

    return app


def _invalid(e: Exception, prefix: list[str] | None = None) -> JSONResponse:
    if isinstance(e, ValidationError):
        errors = [{"loc": (prefix or []) + [str(p) for p in err["loc"]], "msg": err["msg"]} for err in e.errors()]
    else:
        errors = [{"loc": [], "msg": "body is not valid JSON"}]
    return JSONResponse({"detail": errors}, status_code=422)

# Run with: uvicorn reporter.app:create_app --factory
