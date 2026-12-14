"""Render a payload file straight to a local PDF: no server, no Drive. Handy for template work.

    python scripts/render_sample.py samples/sales_summary.json            # template summary
    python scripts/render_sample.py samples/sales_summary.json --ai       # Claude summary
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from reporter.pipeline import build_pdf, filename_for  # noqa: E402
from reporter.schema import Envelope  # noqa: E402


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("payload", type=Path)
    ap.add_argument("--ai", action="store_true", help="write the summary with Claude")
    ap.add_argument("--out-dir", type=Path, default=Path("out"))
    args = ap.parse_args()

    env = Envelope.model_validate(json.loads(args.payload.read_text(encoding="utf-8")))
    summarizer = None
    if args.ai:
        from reporter.ai_summary import ClaudeSummarizer
        summarizer = ClaudeSummarizer()
    pdf, source = build_pdf(env, summarizer)
    args.out_dir.mkdir(exist_ok=True)
    path = args.out_dir / filename_for(env)
    path.write_bytes(pdf)
    print(f"wrote {path} ({len(pdf):,} bytes, summary={source})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
