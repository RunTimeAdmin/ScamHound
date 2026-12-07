"""
A one-page web app: paste a mint, get the memo, the red flags and the full
evidence table with links to each source.

  python -m longtail serve      then open http://localhost:8010
"""

from __future__ import annotations

import html
import time
from typing import Dict, Tuple

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from . import config
from .analyze import Report, scan, valid_mint
from .ledger import short_endpoint
from .memo import write_memo
from .sample import sample_scan

app = FastAPI(title="ScamHound Long Tail", docs_url=None, redoc_url=None)
_cache: Dict[str, Tuple[float, Report]] = {}


def get_report(mint: str, sample: bool = False) -> Report:
    if sample:
        return write_memo(sample_scan(), use_ai=False)
    if not valid_mint(mint):
        raise HTTPException(400, "Not a Solana mint address (base58, 32-44 characters).")
    if not config.COINGECKO_API_KEY:
        raise HTTPException(503, "COINGECKO_API_KEY is not set. Try the sample report instead.")
    hit = _cache.get(mint)
    if hit and time.time() - hit[0] < config.CACHE_SECONDS:
        return hit[1]
    try:
        report = write_memo(scan(mint))
    except Exception as exc:
        raise HTTPException(502, f"Scan failed: {exc}")
    _cache[mint] = (time.time(), report)
    return report


@app.get("/api/scan/{mint}")
def api_scan(mint: str, sample: bool = False):
    return JSONResponse(get_report(mint, sample).to_dict())


# ------------------------------------------------------------------- HTML

CSS = """
:root{--bg:#0e1116;--panel:#161b22;--line:#2a313c;--text:#e6edf3;--mute:#8b949e;
--high:#f85149;--med:#d29922;--low:#3fb950;--info:#58a6ff;--accent:#8bc53f}
*{box-sizing:border-box}body{margin:0;font:15px/1.55 system-ui,-apple-system,Segoe UI,sans-serif;
background:var(--bg);color:var(--text)}a{color:var(--info)}
main{max-width:980px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 10px;color:var(--mute);
text-transform:uppercase;letter-spacing:.06em}
.sub{color:var(--mute);margin:0 0 20px}
form{display:flex;gap:8px;flex-wrap:wrap}input{flex:1;min-width:260px;padding:11px 12px;border-radius:8px;
border:1px solid var(--line);background:var(--panel);color:var(--text);font:14px ui-monospace,monospace}
button,.btn{padding:11px 16px;border-radius:8px;border:0;background:var(--accent);color:#0e1116;
font-weight:600;cursor:pointer;text-decoration:none}
.btn.ghost{background:transparent;border:1px solid var(--line);color:var(--text)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px 20px}
.head{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
.score{font-size:40px;font-weight:700;line-height:1}.tier{font-weight:700;letter-spacing:.04em}
.HIGH{color:var(--high)}.ELEVATED,.MEDIUM{color:var(--med)}.LOW{color:var(--low)}.UNKNOWN,.INFO{color:var(--info)}
.mono{font:12.5px ui-monospace,monospace;color:var(--mute);word-break:break-all}
.banner{margin-top:14px;background:#3b2e00;border:1px solid var(--med);color:#f2cc60;padding:10px 14px;border-radius:8px;margin-bottom:14px}
pre.memo{white-space:pre-wrap;font:15px/1.6 system-ui,sans-serif;margin:0}
.flag{border-left:3px solid var(--line);padding:6px 12px;margin:8px 0}
.flag.HIGH{border-color:var(--high)}.flag.MEDIUM{border-color:var(--med)}.flag.LOW{border-color:var(--low)}
.flag.INFO{border-color:var(--info)}.flag b{color:var(--text)}.flag p{margin:2px 0 0;color:var(--text)}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:7px 8px;border-bottom:1px solid var(--line);
text-align:left;vertical-align:top}th{color:var(--mute);font-weight:500}
.ok{color:var(--low)}.bad{color:var(--high)}
footer{margin-top:34px;color:var(--mute);font-size:13px}
"""


def _e(x) -> str:
    return html.escape(str(x))


def _cite_links(text: str) -> str:
    """Turn [F3] into a link to the evidence row."""
    import re
    return re.sub(r"\[(F\d+)\]", r'<a href="#\1">[\1]</a>', _e(text))


def page(body: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ScamHound Long Tail</title><style>{CSS}</style></head><body><main>
<h1>ScamHound Long Tail</h1>
<p class="sub">A due-diligence agent for Solana tokens. Every number links to the API call it came from.</p>
<form action="/report" method="get"><input name="mint" placeholder="Paste a Solana token mint address" required
pattern="[1-9A-HJ-NP-Za-km-z]{{32,44}}"><button>Check token</button>
<a class="btn ghost" href="/report?sample=1">See a sample</a></form>
{body}
<footer>Market and onchain data provided by <a href="https://www.coingecko.com/en/api">CoinGecko</a>.
Mint accounts read directly from Solana. Automated risk screen, not financial advice.</footer>
</main></body></html>""")


def render(report: Report) -> str:
    led = report.ledger
    score = "?" if report.score is None else report.score
    g = report.grounding or {}
    parts = []
    if report.sample_data:
        parts.append('<div class="banner">SAMPLE DATA: CoinGecko documentation example responses, '
                     'not a live reading of this token.</div>')
    parts.append(f"""<div class="card head"><div class="score {report.tier}">{score}</div>
<div><div class="tier {report.tier}">{_e(report.tier)} RISK</div>
<div><b>{_e(report.name)}</b> {_e(report.symbol)}</div><div class="mono">{_e(report.mint)}</div>
<div class="mono">checked {_e(report.generated_at)} · {int(report.coverage*100)}% of checks had data</div></div></div>""")

    gtxt = (f'<span class="ok">Grounding check passed</span>: {g.get("numbers_checked", 0)} numbers in the memo '
            f'all match the evidence table.' if g.get("ok") else
            f'<span class="bad">Grounding check failed</span>: {_e(g.get("unsupported"))}')
    if g.get("ai_rejected"):
        gtxt += (' The AI draft was rejected for numbers not in the evidence '
                 f'({_e(", ".join(g["ai_rejected"].get("unsupported", [])[:5]))}), so the template memo is shown.')
    parts.append(f'<h2>Memo ({_e(report.memo_mode)})</h2><div class="card"><pre class="memo">{_cite_links(report.memo)}</pre>'
                 f'<p class="mono" style="margin-top:12px">{gtxt}</p></div>')

    if report.flags:
        rows = "".join(f'<div class="flag {f.severity}"><b class="{f.severity}">{f.severity}</b> '
                       f'<b>{_e(f.title)}</b> <span class="mono">+{f.weight}</span><p>{_cite_links(f.detail)}</p></div>'
                       for f in report.flags)
        parts.append(f"<h2>Red flags</h2><div class='card'>{rows}</div>")

    frows = []
    for f in led.facts:
        s = led.source(f.source_id)
        frows.append(f'<tr id="{f.id}"><td class="mono">{f.id}</td><td>{_e(f.label)}</td><td><b>{_e(f.display)}</b></td>'
                     f'<td class="mono">{_e(s.provider)}<br><a href="{_e(s.url)}">{_e(short_endpoint(s.endpoint))}</a></td></tr>')
    parts.append("<h2>Evidence</h2><div class='card'><table><tr><th>Tag</th><th>Fact</th><th>Value</th><th>Source</th></tr>"
                 + "".join(frows) + "</table></div>")

    srows = "".join(f'<tr><td class="mono">{s.id}</td><td>{_e(s.provider)}</td><td class="mono">{_e(short_endpoint(s.endpoint))}</td>'
                    f'<td class="{"ok" if s.ok else "bad"}">{"ok" if s.ok else _e(s.note)}</td><td class="mono">{_e(s.fetched_at)}</td></tr>'
                    for s in led.sources)
    parts.append("<h2>Calls made</h2><div class='card'><table><tr><th></th><th>Provider</th><th>Endpoint</th><th>Status</th>"
                 "<th>Fetched</th></tr>" + srows + "</table></div>")
    parts.append(f'<p class="mono">Raw JSON: <a href="/api/scan/{_e(report.mint)}?{"sample=true" if report.sample_data else ""}">'
                 f'/api/scan/{_e(report.mint[:8])}…</a></p>')
    return "".join(parts)


@app.get("/", response_class=HTMLResponse)
def home():
    return page('<div class="card" style="margin-top:22px">Paste a mint above. The agent pulls price, liquidity, '
                'holder and pool data from CoinGecko, reads the mint account on Solana, runs plain rules, '
                'and writes a memo in which every figure is cited.</div>')


@app.get("/report", response_class=HTMLResponse)
def report_page(mint: str = Query(default=""), sample: int = 0):
    try:
        report = get_report(mint.strip(), sample=bool(sample))
    except HTTPException as exc:
        return page(f'<div class="card bad" style="margin-top:22px">{_e(exc.detail)}</div>')
    return page(render(report))
