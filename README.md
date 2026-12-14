# Webhook Report Generator

Send it a signed JSON webhook and it files a polished, customized **PDF report in Google Drive**. Each `report_type` has its own data schema, metrics, charts and layout. An optional executive summary is written by **Claude** from the payload, and the report still ships with a template summary if the model is off, refuses, or errors.

```
 sender (Google Form trigger included; or a CRM, monitor, cron…)
     │  POST /webhook   X-Timestamp + X-Signature (HMAC-SHA256)
     ▼
 ┌──────────────────────────── FastAPI (Render) ────────────────────────────┐
 │ 1. Verify      signature + 5-min replay window, 1 MB body cap → 401/413  │
 │ 2. Validate    envelope + report-type schema (Pydantic)       → 422      │
 │ 3. Accept      202 {job_id, status_url}; duplicate event_id → same job   │
 │ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ background job ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ │
 │ 4. Compute     metrics + matplotlib charts                               │
 │ 5. Summarize   Claude (structured output) ──fails?──► template summary   │
 │ 6. Render      Jinja2 (autoescaped) → HTML → PDF (xhtml2pdf)             │
 └──────────────────────────────────┬───────────────────────────────────────┘
                                    ▼  token-checked POST
                     Apps Script web app → Drive /Reports/<type>/<YYYY-MM>/<type>_<event_id>.pdf
GET /jobs/{id} → queued | running | done (+ Drive link) | failed (+ error)
```

## Report types

| `report_type` | input (`data`) | report shows |
|---|---|---|
| `sales_summary` | period, currency, line items (product, region, units, revenue), optional previous revenue and target | KPI tiles, change vs previous, target attainment, product and region tables, bar charts |
| `incident` | id, severity, service, start/resolve times, impact, root cause, timeline, action items | severity/status/duration tiles, timeline, action-item tracker, open items by owner |
| `form_submission` | form name, respondent, Q&A answers, 1–5 ratings | respondent card, answers, ratings chart, blank-answer and low-score flags |

Ready-made payloads are in [`samples/`](samples/). Every request uses the same envelope:

```json
{
  "event_id": "inc-4821",               // idempotency key, also the filename
  "report_type": "incident",
  "title": "Checkout API Outage",       // optional
  "prepared_for": "Engineering",        // optional
  "accent_color": "#B91C1C",            // optional branding
  "data": { ... },                      // validated by the report type's schema
  "options": { "ai_summary": true }
}
```

**Adding a report type** takes one module in `src/reporter/report_types/` (a Pydantic model, metrics, charts and a fallback summary), one template, and one line in the registry. Tests pick up its sample automatically.

## Design decisions

- **Verify before parse.** The HMAC is checked against the raw body bytes, with a timestamp window against replays and `compare_digest` for constant-time comparison.
- **Fail fast for the sender, async for the work.** Envelope and data validation run inside the request, so a bad payload gets a 422 with exact field locations. Rendering and upload run after the 202, which also absorbs Render free-tier cold starts.
- **Idempotent end to end.** A duplicate `event_id` returns the existing job. The Drive filename is deterministic, and the Apps Script returns the existing file instead of writing a duplicate, which still holds after a server restart wipes memory. Failed jobs can be retried.
- **The LLM is optional and never on the critical path.** Claude (`claude-opus-5-5`, low effort) returns a schema-validated `Summary` through structured outputs, with server-side refusal fallbacks turned on. On a refusal, truncation, API error or a missing key, a deterministic summary is used instead. Figures in the report are always computed in code, never by the model, and the PDF labels which kind of summary it carries.
- **Untrusted input everywhere.** Payload text is fenced as data in the prompt and is never treated as instructions. Jinja autoescaping means neither payload nor model text can inject markup. Apps Script whitelists filenames, folder names and MIME type.
- **No Google Cloud console.** Drive writes go through a small token-checked Apps Script web app that runs as the folder's owner, so there's no service account or key file.

## Run it locally

```bash
python -m venv .venv && .venv/Scripts/activate        # or: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                   # set WEBHOOK_SECRET at least
pytest                                                 # 30 tests, no network

python scripts/render_sample.py samples/incident.json          # straight to out/*.pdf, no server
python scripts/render_sample.py samples/incident.json --ai     # with a Claude summary

PYTHONPATH=src uvicorn reporter.app:create_app --factory --port 8000
python scripts/send_sample.py samples/sales_summary.json       # signs, sends, polls the job
```

For the Claude summary, set `ANTHROPIC_API_KEY` in `.env`. Without it, every report uses the template summary.

### Fire it by hand

The **trigger** is a signed POST to `/webhook`, and the **payload** is its JSON body. `send_sample.py` plays the outside system, such as a form tool, a store or a monitor.

1. **Terminal 1** runs the receiver: `PYTHONPATH=src uvicorn reporter.app:create_app --factory --port 8000`. On Windows PowerShell, run `$env:PYTHONPATH="src"` first.
2. **Terminal 2** fires the trigger: `python scripts/send_sample.py samples/incident.json`.

| response | meaning |
|---|---|
| `202` + job `done` | the report was built. `drive_url` is set if Drive is connected; otherwise the PDF is saved at `local_path` under `out/<type>/<YYYY-MM>/` |
| `200` + `"duplicate": true` | that `event_id` was already handled, so nothing new is made. Pass `--event-id something-new` to force a new report |
| `401` | the signature doesn't match `WEBHOOK_SECRET` |
| `422` | the payload is invalid, and `loc` names the field (for example `["data", "severity"]`) |

## Google Drive setup (one time, about 3 minutes, no Google Cloud)

1. In Google Drive, create a folder (for example `Reports`) and open it. Copy the ID from the URL, which is the part after `/folders/`.
2. Go to https://script.new and paste in [`apps_script/Code.gs`](apps_script/Code.gs). Set `TOKEN` to a long random string and `ROOT_FOLDER_ID` to the folder ID, then save.
3. Choose **Deploy → New deployment → Web app**, with *Execute as: Me* and *Who has access: Anyone*, then **Deploy** and authorize Drive access.
4. Put the web app URL (it ends in `/exec`) and the token in `.env` as `DRIVE_WEBHOOK_URL` and `DRIVE_WEBHOOK_TOKEN`.

## Real trigger: Google Form

[`triggers/google_form/Code.gs`](triggers/google_form/Code.gs) turns every Google Form submission into a signed `form_submission` webhook, with no extra service in between:

```
 someone submits the form
        │  (installable onFormSubmit trigger)
        ▼
 Apps Script in the form ── maps answers → envelope, signs HMAC ──► POST /webhook (Render)
                                                                        │
                                       Drive /Reports/form_submission/<YYYY-MM>/…pdf  ◄──┘
```

How the answers are mapped: questions titled **Name / Email / Company / Role** become the respondent card, **linear-scale (1–5)** questions become charted ratings, and everything else becomes question-and-answer rows. The `event_id` is the form response ID, so a resent response never creates a duplicate.

1. Create a form at https://forms.new. For example, add *Name*, *Email*, *Company*, a few paragraph questions, and a couple of 1–5 linear scales.
2. In the form, open **⋮ → Apps Script**, paste in `Code.gs`, and set `REPORTER_URL` (your Render URL) and `WEBHOOK_SECRET` (the same value as the server's). Then save.
3. Select **installTrigger** in the function dropdown, click **Run**, and authorize.
4. Submit the form. After about a minute (the server may need to wake up), the PDF appears in Drive. The **Executions** tab in Apps Script shows the HTTP status, and `resendLatest` re-sends the newest response for testing.

## Deploy to Render (free)

1. Push this repo to GitHub.
2. In Render, choose **New → Blueprint** and pick the repo. It reads [`render.yaml`](render.yaml).
3. Fill in the secrets it asks for: `WEBHOOK_SECRET`, `DRIVE_WEBHOOK_URL`, `DRIVE_WEBHOOK_TOKEN`, and optionally `ANTHROPIC_API_KEY`.
4. When it is live, run `python scripts/send_sample.py samples/incident.json --url https://<your-app>.onrender.com`.

Free instances sleep when idle, so the first request after a while can take around 30 seconds. The webhook replies 202 and does the work in the background for that reason.

## Project layout

```
src/reporter/
  app.py             FastAPI routes: /webhook, /jobs/{id}, /healthz
  security.py        HMAC signing and verification
  schema.py          Envelope + Summary models
  report_types/      one module per report type + registry
  pipeline.py        validate → metrics → charts → summary → PDF
  ai_summary.py      Claude structured-output summary
  charts.py          matplotlib → base64 PNG
  render.py          Jinja2 → HTML → PDF
  drive.py           Apps Script Drive client
  jobs.py            in-memory job store, idempotency
templates/           base layout + one template per report type
apps_script/Code.gs  Drive-side endpoint (token check, de-dup, folders)
triggers/google_form/Code.gs   real trigger: form submission → signed webhook
samples/             example payloads    scripts/  send_sample.py, render_sample.py
tests/               pytest, Claude and Drive faked
```
