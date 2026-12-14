"""Google Drive upload through an Apps Script web app (apps_script/Code.gs).

No Google Cloud project or service-account key: the script runs as the Drive owner and
only accepts requests carrying the shared token.
"""

from __future__ import annotations

import base64
import json

import requests


class DriveError(RuntimeError):
    pass


class DriveUploader:
    def __init__(self, webhook_url: str, token: str, session: requests.Session | None = None, timeout: int = 90):
        self.url = webhook_url
        self.token = token
        self.http = session or requests.Session()
        self.timeout = timeout

    def upload(self, folder: list[str], filename: str, pdf: bytes) -> dict:
        """Store `pdf` at <root>/<folder...>/<filename>. Returns {file_id, url, existed}."""
        payload = {
            "token": self.token,
            "folder": folder,
            "filename": filename,
            "mime_type": "application/pdf",
            "data_b64": base64.b64encode(pdf).decode(),
        }
        # Apps Script replies with a 302 to the result; requests follows it with a GET, which is what it expects.
        resp = self.http.post(self.url, data=json.dumps(payload),
                              headers={"Content-Type": "application/json"}, timeout=self.timeout)
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as e:
            raise DriveError(f"Drive script returned non-JSON (is the web app deployed for 'Anyone'?): {resp.text[:200]}") from e
        if not data.get("ok"):
            raise DriveError(f"Drive script error: {data.get('error', data)}")
        return {"file_id": data["fileId"], "url": data["url"], "existed": bool(data.get("existed"))}
