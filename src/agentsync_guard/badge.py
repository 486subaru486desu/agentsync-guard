"""Generate self-contained flat SVG status badges for repository READMEs."""

from __future__ import annotations

import html
from pathlib import Path

from agentsync_guard.models import AuditReport


def render_badge_svg(
    report: AuditReport,
    *,
    label: str = "privacy guard",
) -> str:
    """Render a shields.io-style flat SVG badge reflecting ``report.verdict``."""
    status = report.verdict
    color = {
        "PASS": "#3fb950",
        "WARN": "#d29922",
        "FAIL": "#f85149",
    }[status]

    label_text = html.escape(label)
    status_text = html.escape(status)
    left_w = max(60, len(label) * 7 + 16)
    right_w = max(48, len(status) * 8 + 18)
    total_w = left_w + right_w
    left_cx = left_w / 2
    right_cx = left_w + right_w / 2

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20" '
        f'role="img" aria-label="{label_text}: {status_text}">\n'
        f"  <title>{label_text}: {status_text}</title>\n"
        f'  <clipPath id="r">\n'
        f'    <rect width="{total_w}" height="20" rx="3" fill="#fff"/>\n'
        f"  </clipPath>\n"
        f'  <g clip-path="url(#r)">\n'
        f'    <rect width="{left_w}" height="20" fill="#555"/>\n'
        f'    <rect x="{left_w}" width="{right_w}" height="20" fill="{color}"/>\n'
        f"  </g>\n"
        f'  <g fill="#fff" text-anchor="middle" '
        f'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" '
        f'text-rendering="geometricPrecision" font-size="11">\n'
        f'    <text x="{left_cx:.1f}" y="14">{label_text}</text>\n'
        f'    <text x="{right_cx:.1f}" y="14" font-weight="700">{status_text}</text>\n'
        f"  </g>\n"
        f"</svg>\n"
    )


def write_badge_svg(report: AuditReport, path: Path, *, label: str = "privacy guard") -> None:
    """Write the SVG privacy badge to ``path`` using UTF-8."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(render_badge_svg(report, label=label))
