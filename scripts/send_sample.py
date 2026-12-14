"""Sign a payload file and POST it to the webhook, then poll the job until it finishes.

    python scripts/send_sample.py samples/sales_summary.json --url http://localhost:8000
    python scripts/send_sample.py samples/incident.json --url https://<your-app>.onrender.com
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from reporter.security import sign  # noqa: E402


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("payload", type=Path)
    ap.add_argument("--url", default=os.environ.get("REPORTER_URL", "http://localhost:8000"))
    ap.add_argument("--event-id", help="override event_id (to force a new report)")
    ap.add_argument("--timeout", type=int, default=180, help="seconds to wait for the job")
    args = ap.parse_args()

    secret = os.environ.get("WEBHOOK_SECRET")
    if not secret:
        print("WEBHOOK_SECRET is not set (put it in .env)", file=sys.stderr)
        return 2

    payload = json.loads(args.payload.read_text(encoding="utf-8"))
    if args.event_id:
        payload["event_id"] = args.event_id
    body = json.dumps(payload).encode()
    ts = int(time.time())
    headers = {"Content-Type": "application/json", "X-Timestamp": str(ts), "X-Signature": sign(secret, ts, body)}

    base = args.url.rstrip("/")
    r = requests.post(f"{base}/webhook", data=body, headers=headers, timeout=90)  # 90s: Render cold start
    print(r.status_code, r.text)
    if r.status_code not in (200, 202):
        return 1

    status_url = base + r.json()["status_url"]
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        job = requests.get(status_url, timeout=30).json()
        if job["status"] in ("done", "failed"):
            print(json.dumps(job, indent=2))
            return 0 if job["status"] == "done" else 1
        time.sleep(2)
    print("timed out waiting for the job", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
