"""Settings from the environment (and a local .env, if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    webhook_secret: str
    drive_webhook_url: str
    drive_webhook_token: str
    anthropic_api_key: str
    claude_model: str = "claude-opus-5-5"
    local_output_dir: str = "out"       # where PDFs go when Drive isn't configured
    max_body_bytes: int = 1_000_000
    max_skew_seconds: int = 300

    @property
    def ai_enabled(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def drive_enabled(self) -> bool:
        return bool(self.drive_webhook_url and self.drive_webhook_token)


def _env(name: str, default: str = "") -> str:
    """Env var with surrounding whitespace and quotes removed (common copy-paste accidents in dashboards)."""
    return os.environ.get(name, default).strip().strip("'\"").strip()


def load_settings() -> Settings:
    load_dotenv()
    secret = _env("WEBHOOK_SECRET")
    if not secret:
        raise RuntimeError("WEBHOOK_SECRET is not set")
    return Settings(
        webhook_secret=secret,
        drive_webhook_url=_env("DRIVE_WEBHOOK_URL"),
        drive_webhook_token=_env("DRIVE_WEBHOOK_TOKEN"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        claude_model=_env("CLAUDE_MODEL", "claude-opus-5-5"),
        local_output_dir=_env("LOCAL_OUTPUT_DIR", "out"),
    )
