"""Unit + end-to-end tests. Claude and Drive are faked; nothing touches the network."""

from __future__ import annotations

import copy
import json
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from reporter import security
from reporter.ai_summary import ClaudeSummarizer
from reporter.app import create_app
from reporter.config import Settings
from reporter.drive import DriveError, DriveUploader
from reporter.pipeline import build_pdf, filename_for
from reporter.report_types import REGISTRY
from reporter.schema import Envelope, Summary

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
SECRET = "test-secret"


def sample(name: str) -> dict:
    return json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


ALL_SAMPLES = sorted(p.stem for p in SAMPLES.glob("*.json"))


class FakeUploader:
    def __init__(self):
        self.calls = []

    def upload(self, folder, filename, pdf):
        self.calls.append((folder, filename, pdf))
        return {"file_id": "f1", "url": f"https://drive.example/{filename}", "existed": False}


def fake_summarizer(report, title, data, metrics):
    return Summary(headline="AI headline", key_points=["a", "b", "c"], risks=[], recommendation="Do X.")


def make_client(summarizer=None, uploader=None, local_dir=None):
    settings = Settings(webhook_secret=SECRET, drive_webhook_url="", drive_webhook_token="", anthropic_api_key="",
                        local_output_dir=str(local_dir or tempfile.mkdtemp()))
    return TestClient(create_app(settings, summarizer=summarizer, uploader=uploader))


def signed(payload: dict, secret: str = SECRET, ts: int | None = None) -> tuple[bytes, dict]:
    body = json.dumps(payload).encode()
    ts = ts if ts is not None else int(time.time())
    return body, {"Content-Type": "application/json", "X-Timestamp": str(ts),
                  "X-Signature": security.sign(secret, ts, body)}


# --- security ---------------------------------------------------------------

def test_signature_roundtrip():
    body = b'{"a":1}'
    security.verify(SECRET, "1000", security.sign(SECRET, 1000, body), body, now=1000)


@pytest.mark.parametrize("ts,sig_secret,body_sent,err", [
    ("1000", "wrong", b'{"a":1}', "bad signature"),
    ("1000", SECRET, b'{"a":2}', "bad signature"),     # body tampered after signing
    ("100", SECRET, b'{"a":1}', "stale timestamp"),
    ("abc", SECRET, b'{"a":1}', "bad timestamp"),
    (None, SECRET, b'{"a":1}', "missing"),
])
def test_signature_rejections(ts, sig_secret, body_sent, err):
    sig = security.sign(sig_secret, ts if ts and ts.isdigit() else 1000, b'{"a":1}')
    with pytest.raises(security.SignatureError, match=err):
        security.verify(SECRET, ts, sig, body_sent, now=1000)


# --- report types & rendering -------------------------------------------------

@pytest.mark.parametrize("name", ALL_SAMPLES)
def test_every_sample_renders_a_pdf(name):
    env = Envelope.model_validate(sample(name))
    pdf, source = build_pdf(env, summarizer=None)
    assert pdf.startswith(b"%PDF") and len(pdf) > 5000
    assert source == "template"


def test_every_report_type_has_a_sample():
    assert set(REGISTRY) == set(ALL_SAMPLES)


def test_sales_metrics():
    rt = REGISTRY["sales_summary"]
    m = rt.metrics(rt.model.model_validate(sample("sales_summary")["data"]))
    assert m["total_revenue"] == pytest.approx(212840)
    assert m["by_product"][0]["name"] == "Trail Pack 40L"
    assert m["change_pct"] == pytest.approx((212840 - 182000) / 182000 * 100)


def test_incident_rejects_resolution_before_start():
    data = sample("incident")["data"]
    data["resolved_at"] = "2026-12-09T13:00:00Z"
    with pytest.raises(ValueError, match="before started_at"):
        REGISTRY["incident"].model.model_validate(data)


def test_payload_html_is_escaped(monkeypatch):
    import reporter.pipeline as pipeline
    p = sample("form_submission")
    p["data"]["answers"][0]["answer"] = "<script>alert(1)</script><b>bold</b>"
    captured = {}
    monkeypatch.setattr(pipeline, "html_to_pdf", lambda html: captured.setdefault("html", html) and b"%PDF")
    build_pdf(Envelope.model_validate(p), None)
    assert "&lt;script&gt;" in captured["html"] and "<script>" not in captured["html"]


# --- AI summary ----------------------------------------------------------------

def test_ai_summary_used_when_available():
    _, source = build_pdf(Envelope.model_validate(sample("incident")), fake_summarizer)
    assert source == "claude"


def test_ai_summary_falls_back_on_error():
    def boom(*a):
        raise RuntimeError("api down")
    _, source = build_pdf(Envelope.model_validate(sample("incident")), boom)
    assert source == "template"


def test_ai_summary_respects_opt_out():
    p = sample("incident")
    p["options"] = {"ai_summary": False}
    _, source = build_pdf(Envelope.model_validate(p), fake_summarizer)
    assert source == "template"


def _fake_claude(response):
    calls = []
    def parse(**kw):
        calls.append(kw)
        return response
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    return ClaudeSummarizer(client=client), calls


def _summarize(summarizer):
    rt = REGISTRY["sales_summary"]
    data = rt.model.model_validate(sample("sales_summary")["data"])
    return summarizer(rt, "T", data, rt.metrics(data))


def test_claude_summarizer_request_and_parse():
    want = Summary(headline="h", key_points=["k"], risks=[], recommendation="r")
    s, calls = _fake_claude(SimpleNamespace(stop_reason="end_turn", parsed_output=want))
    assert _summarize(s) == want
    kw = calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["output_format"] is Summary
    assert kw["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in kw["betas"]
    assert "<payload>" in kw["messages"][0]["content"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_claude_summarizer_returns_none_on_unusable(stop):
    s, _ = _fake_claude(SimpleNamespace(stop_reason=stop, parsed_output=None, stop_details=None))
    assert _summarize(s) is None


# --- Drive client ---------------------------------------------------------------

class _Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code, self.text = data, status, json.dumps(data)

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


def test_drive_uploader_payload_shape():
    sent = {}
    class S:
        def post(self, url, data, headers, timeout):
            sent.update(json.loads(data))
            return _Resp({"ok": True, "fileId": "abc", "url": "https://drive/abc", "existed": False})
    out = DriveUploader("https://script", "tok", session=S()).upload(["incident", "2026-12"], "x.pdf", b"%PDF-1")
    assert out == {"file_id": "abc", "url": "https://drive/abc", "existed": False}
    assert sent["token"] == "tok" and sent["folder"] == ["incident", "2026-12"]
    assert sent["mime_type"] == "application/pdf" and sent["data_b64"] == "JVBERi0x"


def test_drive_uploader_surfaces_script_errors():
    class S:
        def post(self, *a, **k):
            return _Resp({"ok": False, "error": "unauthorized"})
    with pytest.raises(DriveError, match="unauthorized"):
        DriveUploader("u", "t", session=S()).upload([], "x.pdf", b"x")


# --- HTTP end to end ---------------------------------------------------------------

def test_webhook_end_to_end():
    up = FakeUploader()
    client = make_client(summarizer=fake_summarizer, uploader=up)
    body, headers = signed(sample("sales_summary"))
    r = client.post("/webhook", content=body, headers=headers)
    assert r.status_code == 202, r.text
    job = client.get(r.json()["status_url"]).json()   # TestClient runs background tasks before returning
    assert job["status"] == "done", job
    assert job["summary_source"] == "claude"
    assert job["drive_url"].endswith("sales_summary_sales-2026-11-acme.pdf")
    folder, filename, pdf = up.calls[0]
    assert folder[0] == "sales_summary" and filename == filename_for(Envelope.model_validate(sample("sales_summary")))
    assert pdf.startswith(b"%PDF")


def test_without_drive_pdf_is_saved_locally(tmp_path):
    client = make_client(local_dir=tmp_path)
    body, headers = signed(sample("incident"))
    job = client.get(client.post("/webhook", content=body, headers=headers).json()["status_url"]).json()
    assert job["status"] == "done" and job["drive_url"] is None
    path = Path(job["local_path"])
    assert path.parent.parent == tmp_path / "incident" and path.name == "incident_inc-4821.pdf"
    assert path.read_bytes().startswith(b"%PDF")


def test_duplicate_event_is_idempotent():
    up = FakeUploader()
    client = make_client(uploader=up)
    body, headers = signed(sample("incident"))
    first = client.post("/webhook", content=body, headers=headers).json()
    r2 = client.post("/webhook", content=body, headers=headers)
    assert r2.status_code == 200 and r2.json()["duplicate"] is True
    assert r2.json()["job_id"] == first["job_id"]
    assert len(up.calls) == 1


def test_failed_job_reports_error_and_can_be_retried():
    class Broken:
        def upload(self, *a):
            raise DriveError("Drive script error: unauthorized")
    client = make_client(uploader=Broken())
    body, headers = signed(sample("incident"))
    job_id = client.post("/webhook", content=body, headers=headers).json()["job_id"]
    job = client.get(f"/jobs/{job_id}").json()
    assert job["status"] == "failed" and "unauthorized" in job["error"]
    r = client.post("/webhook", content=body, headers=headers)
    assert r.status_code == 202 and r.json()["job_id"] != job_id


def test_bad_signature_is_401():
    client = make_client()
    body, headers = signed(sample("incident"), secret="nope")
    assert client.post("/webhook", content=body, headers=headers).status_code == 401


def test_unknown_report_type_is_422():
    client = make_client()
    p = copy.deepcopy(sample("incident"))
    p["report_type"] = "weather"
    body, headers = signed(p)
    r = client.post("/webhook", content=body, headers=headers)
    assert r.status_code == 422 and "unknown report_type" in r.json()["detail"]


def test_invalid_data_is_422_with_location():
    client = make_client()
    p = copy.deepcopy(sample("incident"))
    p["data"]["severity"] = "SEV9"
    body, headers = signed(p)
    r = client.post("/webhook", content=body, headers=headers)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["data", "severity"]


def test_non_json_is_422():
    client = make_client()
    body = b"not json"
    ts = int(time.time())
    r = client.post("/webhook", content=body, headers={"X-Timestamp": str(ts), "X-Signature": security.sign(SECRET, ts, body)})
    assert r.status_code == 422


def test_oversized_body_is_413():
    client = make_client()
    body = b"x" * 1_000_001
    assert client.post("/webhook", content=body, headers={"X-Timestamp": "1", "X-Signature": "x"}).status_code == 413


def test_settings_strip_pasted_whitespace_and_quotes(monkeypatch):
    from reporter.config import load_settings
    monkeypatch.setenv("WEBHOOK_SECRET", "  abc\n")
    monkeypatch.setenv("DRIVE_WEBHOOK_TOKEN", '"tok" ')
    monkeypatch.setenv("DRIVE_WEBHOOK_URL", " https://x/exec ")
    s = load_settings()
    assert (s.webhook_secret, s.drive_webhook_token, s.drive_webhook_url) == ("abc", "tok", "https://x/exec")


def test_healthz_and_unknown_job():
    client = make_client()
    h = client.get("/healthz").json()
    assert h["ok"] and set(h["report_types"]) == set(REGISTRY)
    assert client.get("/jobs/nope").status_code == 404
