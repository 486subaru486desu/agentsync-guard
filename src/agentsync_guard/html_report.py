"""Self-contained offline HTML report exporter for ``AuditReport``."""

from __future__ import annotations

import html
from pathlib import Path

from agentsync_guard import __version__
from agentsync_guard.models import AuditReport


def render_html_report(report: AuditReport) -> str:
    """Render a zero-dependency, XSS-safe, dark/light-aware HTML report."""
    esc = html.escape
    verdict_class = {
        "PASS": "pass",
        "WARN": "warn",
        "FAIL": "fail",
    }[report.verdict]

    rows_html: list[str] = []
    for item in report.findings:
        sev = item.severity.value
        rows_html.append(
            f'<tr data-sev="{esc(sev)}">'
            f'<td><span class="badge {esc(sev)}">{esc(sev.upper())}</span></td>'
            f"<td>{esc(item.category)}</td>"
            f"<td><code>{esc(item.rule)}</code></td>"
            f"<td><code>{esc(item.location)}</code></td>"
            f"<td><code>{esc(item.excerpt)}</code></td>"
            f"<td>{esc(item.recommendation)}</td>"
            "</tr>"
        )

    table_section = (
        """
      <div class="filters" role="group" aria-label="Filter findings by severity">
        <button class="filter active" data-filter="all">All</button>
        <button class="filter" data-filter="high">High</button>
        <button class="filter" data-filter="medium">Medium</button>
        <button class="filter" data-filter="low">Low</button>
      </div>
      <div class="table-wrap">
        <table id="findings">
          <thead>
            <tr>
              <th>Severity</th>
              <th>Category</th>
              <th>Rule</th>
              <th>Location</th>
              <th>Match (redacted)</th>
              <th>Recommendation</th>
            </tr>
          </thead>
          <tbody>
"""
        + "\n".join(rows_html)
        + """
          </tbody>
        </table>
      </div>
"""
        if report.findings
        else '<p class="empty">No findings detected. Repository looks clean!</p>'
    )

    suggestions_html = ""
    if report.suggestions:
        items = "".join(f"<li><code>{esc(step)}</code></li>" for step in report.suggestions)
        suggestions_html = (
            f'<section class="card"><h2>Recommended Next Steps</h2><ul>{items}</ul></section>'
        )

    suppressed_chip = (
        f'<div class="stat"><span>Baseline suppressed</span>'
        f"<strong>{report.suppressed_count}</strong></div>"
        if report.suppressed_count
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>agentsync-guard audit report</title>
  <style>
    :root {{
      --bg: #f6f8fa; --surface: #ffffff; --border: #d0d7de;
      --text: #1f2328; --muted: #59636e;
      --pass: #1a7f37; --warn: #9a6700; --fail: #cf222e; --accent: #0969da;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #0d1117; --surface: #161b22; --border: #30363d;
        --text: #e6edf3; --muted: #8b949e;
        --pass: #3fb950; --warn: #d29922; --fail: #f85149; --accent: #58a6ff;
      }}
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 24px; background: var(--bg); color: var(--text);
      font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    .wrap {{ max-width: 1120px; margin: 0 auto; }}
    header {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 12px; margin-bottom: 18px;
    }}
    h1 {{ margin: 0; font-size: 20px; }}
    h2 {{ margin: 0 0 10px; font-size: 16px; }}
    .verdict {{
      padding: 6px 14px; border-radius: 999px; font-weight: 700; color: #fff; font-size: 13px;
    }}
    .verdict.pass {{ background: var(--pass); }}
    .verdict.warn {{ background: var(--warn); }}
    .verdict.fail {{ background: var(--fail); }}
    .meta {{ color: var(--muted); font-size: 12.5px; margin-bottom: 16px; word-break: break-all; }}
    .stats {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
      gap: 10px; margin-bottom: 18px;
    }}
    .stat, .card {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 8px; padding: 12px 14px;
    }}
    .stat span {{ display: block; color: var(--muted); font-size: 12px; }}
    .stat strong {{ font-size: 22px; }}
    .stat.high strong {{ color: var(--fail); }}
    .stat.medium strong {{ color: var(--warn); }}
    .stat.low strong {{ color: var(--accent); }}
    .filters {{ display: flex; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }}
    .filter {{
      border: 1px solid var(--border); background: var(--surface); color: var(--text);
      padding: 4px 12px; border-radius: 6px; cursor: pointer; font-size: 13px;
    }}
    .filter.active {{ border-color: var(--accent); color: var(--accent); font-weight: 600; }}
    .table-wrap {{
      overflow-x: auto; background: var(--surface);
      border: 1px solid var(--border); border-radius: 8px; margin-bottom: 18px;
    }}
    table {{ width: 100%; border-collapse: collapse; min-width: 720px; }}
    th, td {{
      padding: 10px 12px; border-bottom: 1px solid var(--border);
      text-align: left; vertical-align: top;
    }}
    th {{ font-size: 12px; color: var(--muted); text-transform: uppercase; }}
    tr:last-child td {{ border-bottom: none; }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Consolas, Menlo, monospace;
      font-size: 12.5px; word-break: break-word;
    }}
    .badge {{
      display: inline-block; padding: 2px 8px; border-radius: 999px;
      font-size: 11px; font-weight: 700; color: #fff;
    }}
    .badge.high {{ background: var(--fail); }}
    .badge.medium {{ background: var(--warn); }}
    .badge.low {{ background: var(--accent); }}
    .empty {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 8px; padding: 20px; color: var(--pass); font-weight: 600;
    }}
    .card {{ margin-bottom: 18px; }}
    .card ul {{ margin: 0; padding-left: 18px; }}
    .card li {{ margin-bottom: 6px; }}
    footer {{ color: var(--muted); font-size: 12px; text-align: center; margin-top: 20px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>agentsync-guard audit report</h1>
      <span class="verdict {verdict_class}">{esc(report.verdict)}</span>
    </header>
    <div class="meta">
      Root: <code>{esc(report.root)}</code> &middot; Mode: <code>{esc(report.mode)}</code>
    </div>
    <section class="stats">
      <div class="stat"><span>Files scanned</span><strong>{len(report.scanned_files)}</strong></div>
      <div class="stat"><span>Commits scanned</span><strong>{report.scanned_commits}</strong></div>
      <div class="stat high"><span>High</span><strong>{report.high_count}</strong></div>
      <div class="stat medium"><span>Medium</span><strong>{report.medium_count}</strong></div>
      <div class="stat low"><span>Low</span><strong>{report.low_count}</strong></div>
      {suppressed_chip}
    </section>
    {table_section}
    {suggestions_html}
    <footer>
      Generated offline by agentsync-guard v{esc(__version__)} (all secret values redacted).
    </footer>
  </div>
  <script>
    document.querySelectorAll('.filter').forEach((btn) => {{
      btn.addEventListener('click', () => {{
        document.querySelectorAll('.filter').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        const level = btn.dataset.filter;
        document.querySelectorAll('#findings tbody tr').forEach((row) => {{
          row.style.display = (level === 'all' || row.dataset.sev === level) ? '' : 'none';
        }});
      }});
    }});
  </script>
</body>
</html>
"""


def write_html_report(report: AuditReport, path: Path) -> None:
    """Write the offline HTML audit report to ``path`` using UTF-8."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(render_html_report(report))
