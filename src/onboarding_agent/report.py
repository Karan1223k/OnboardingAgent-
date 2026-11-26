"""A one-page HTML report per client: what the agent did, what it asked, what was checked.

This is what a person reads before approving the load, and what you'd send the client
("12 rows had unreadable phone numbers; 30 duplicate customers were merged; status was missing").
"""

from __future__ import annotations

from html import escape
from pathlib import Path

from onboarding_agent.common import read_json

CSS = """
body{font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#1f2328}
h1{font-size:1.5rem;margin-bottom:.2rem} h2{font-size:1.1rem;margin-top:2rem;border-bottom:1px solid #d0d7de;padding-bottom:.3rem}
table{border-collapse:collapse;width:100%;font-size:14px} td,th{border-bottom:1px solid #eaeef2;padding:.35rem .5rem;text-align:left;vertical-align:top}
th{background:#f6f8fa} .muted{color:#656d76} code{background:#f6f8fa;padding:.1rem .3rem;border-radius:4px}
.badge{display:inline-block;padding:.2rem .6rem;border-radius:1rem;font-weight:600}
.ok{background:#dafbe1;color:#116329} .bad{background:#ffebe9;color:#a40e26} .warn{background:#fff8c5;color:#7d4e00}
@media (prefers-color-scheme: dark){body{background:#0d1117;color:#e6edf3} th,code{background:#161b22} td,th{border-color:#30363d}}
"""


def _rows(items, cols):
    head = "".join(f"<th>{escape(c)}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in items)
    return f"<table><tr>{head}</tr>{body}</table>" if items else "<p class='muted'>None.</p>"


def build_report(run_dir: Path, client: str) -> Path:
    log = read_json(run_dir / "run_log.json") if (run_dir / "run_log.json").exists() else {"status": "recipe"}
    plan = read_json(run_dir / "plan.json") if (run_dir / "plan.json").exists() else {}
    answers = read_json(run_dir / "answers.json") if (run_dir / "answers.json").exists() else []
    acc = read_json(run_dir / "accounting.json") if (run_dir / "accounting.json").exists() else {}
    val = read_json(run_dir / "validation.json") if (run_dir / "validation.json").exists() else {"issues": []}
    attempts = read_json(run_dir / "attempts.json") if (run_dir / "attempts.json").exists() else []

    status = log.get("status", "")
    cls = "ok" if status == "passed" else "bad"
    parts = [f"<h1>Data onboarding report: {escape(client)}</h1>",
             f"<p><span class='badge {cls}'>{escape(status.replace('_', ' '))}</span> "
             f"<span class='muted'>· {log.get('attempts', '?')} attempt(s) · {log.get('usage', {}).get('api_calls', 0)} AI calls"
             f" · {log.get('seconds', '?')} s</span></p>"]

    parts.append("<h2>Rows</h2>")
    parts.append(_rows([[escape(t), a["rows_in"], a["rows_out"],
                         escape(", ".join(f"{k}: {v}" for k, v in a.get("dropped", {}).items() if v) or "none"),
                         escape(", ".join(f"{k}: {v}" for k, v in (a.get("unparsed") or {}).items() if str(v) not in ("0", "")) or "none")]
                        for t, a in acc.items()], ["table", "rows in", "rows loaded", "dropped (reason)", "values left empty (couldn't convert)"]))

    parts.append("<h2>Questions for the human</h2>")
    parts.append(_rows([[escape(a["question"] or ""), escape(a["answer"]),
                         "accepted gap" if a.get("waive") else ""] for a in answers], ["question", "answer", ""]))

    if plan.get("warnings"):
        parts.append("<h2>Warnings</h2><ul>" + "".join(f"<li>{escape(w)}</li>" for w in plan["warnings"]) + "</ul>")

    parts.append("<h2>Checks</h2>")
    parts.append(_rows([[f"<span class='badge {'bad' if i['severity'] == 'error' else 'warn'}'>{i['severity']}</span>",
                         f"<code>{escape(i['table'])}.{escape(i['column'])}</code>", escape(i["check"]), i["count"],
                         escape(i["message"]), escape(", ".join(map(str, i["examples"][:3])))] for i in val["issues"]],
                       ["", "column", "check", "rows", "detail", "examples"]))

    if plan.get("mapping"):
        parts.append("<h2>Column mapping</h2>")
        parts.append(_rows([[f"<code>{escape(t)}.{escape(f)}</code>", escape(", ".join(e["columns"]) or "— not in file —"),
                             f"{e.get('confidence', 0):.2f}", escape(e.get("reason", ""))]
                            for t, fs in plan["mapping"].items() for f, e in fs.items()],
                           ["our field", "client column", "confidence", "why"]))

    if attempts:
        parts.append("<h2>Attempts</h2>")
        parts.append(_rows([[a["attempt"], "passed" if a.get("passed") else ("ran, checks failed" if a.get("ran") else "crashed"),
                             f"<pre style='white-space:pre-wrap;margin:0'>{escape((a.get('error') or a.get('validation') or '')[:600])}</pre>"]
                            for a in attempts], ["#", "result", "details"]))

    html = f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>" \
           f"<title>Onboarding report: {escape(client)}</title><style>{CSS}</style></head><body>{''.join(parts)}</body></html>"
    out = run_dir / "report.html"
    out.write_text(html)
    return out
