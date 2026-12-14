"""Small, consistent matplotlib charts rendered to base64 PNG for embedding in the PDF."""

from __future__ import annotations

import base64
import io

import matplotlib

matplotlib.use("Agg")  # no display on servers
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

_GREY = "#6B7280"


def _style(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#D1D5DB")
    ax.tick_params(colors=_GREY, labelsize=8)
    ax.grid(axis="x", color="#E5E7EB", linewidth=0.6)
    ax.set_axisbelow(True)


def _to_b64(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def hbar(labels: list[str], values: list[float], accent: str, value_fmt: str = "{:,.0f}", max_bars: int = 10) -> str:
    """Horizontal bar chart, largest first, values labelled at the bar ends."""
    pairs = sorted(zip(labels, values), key=lambda p: p[1], reverse=True)[:max_bars]
    labels, values = [p[0] for p in pairs][::-1], [p[1] for p in pairs][::-1]
    fig, ax = plt.subplots(figsize=(6.4, 0.38 * len(labels) + 0.6))
    bars = ax.barh(labels, values, color=accent, height=0.6)
    top = max(values) if values else 1
    for bar, v in zip(bars, values):
        ax.text(bar.get_width() + top * 0.01, bar.get_y() + bar.get_height() / 2, value_fmt.format(v),
                va="center", fontsize=8, color="#111827")
    ax.set_xlim(0, top * 1.15 if top > 0 else 1)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:,.0f}"))
    _style(ax)
    return _to_b64(fig)
