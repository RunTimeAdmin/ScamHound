"""
The evidence ledger.

Every number the agent shows is stored here as a Fact, and every Fact points
to the Source (the API call) it came from. The memo can only talk about
Facts in this ledger, which is what keeps the agent "grounded": nothing in
the report is invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Source:
    id: str            # short id like "S1"
    provider: str      # "CoinGecko API" or "Solana RPC"
    endpoint: str      # human readable endpoint, e.g. GET /onchain/.../info
    url: str           # public URL with NO api key in it
    fetched_at: str    # UTC timestamp
    ok: bool = True
    note: str = ""     # e.g. "needs Analyst plan" when a call was skipped


@dataclass
class Fact:
    id: str            # short id like "F7", used as a citation tag [F7]
    key: str           # machine key, e.g. "top10_pct"
    label: str         # human label, e.g. "Top 10 holders share"
    value: Any         # raw value (number, bool or text)
    display: str       # formatted value shown to people, e.g. "32.95%"
    source_id: str     # which Source this came from


@dataclass
class Ledger:
    sources: List[Source] = field(default_factory=list)
    facts: List[Fact] = field(default_factory=list)

    def add_source(self, provider: str, endpoint: str, url: str,
                   ok: bool = True, note: str = "") -> Source:
        src = Source(
            id=f"S{len(self.sources) + 1}",
            provider=provider,
            endpoint=endpoint,
            url=url,
            fetched_at=utc_now(),
            ok=ok,
            note=note,
        )
        self.sources.append(src)
        return src

    def add_fact(self, key: str, label: str, value: Any, display: str,
                 source: Source) -> Fact:
        # One fact per key: a later value for the same key replaces nothing,
        # we keep the first one so citations stay stable.
        existing = self.get(key)
        if existing:
            return existing
        fact = Fact(
            id=f"F{len(self.facts) + 1}",
            key=key,
            label=label,
            value=value,
            display=display,
            source_id=source.id,
        )
        self.facts.append(fact)
        return fact

    def get(self, key: str) -> Optional[Fact]:
        for fact in self.facts:
            if fact.key == key:
                return fact
        return None

    def value(self, key: str, default: Any = None) -> Any:
        fact = self.get(key)
        return fact.value if fact else default

    def source(self, source_id: str) -> Optional[Source]:
        for src in self.sources:
            if src.id == source_id:
                return src
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sources": [asdict(s) for s in self.sources],
            "facts": [asdict(f) for f in self.facts],
        }


# ---------- formatting helpers (used everywhere so numbers look the same) ----

def fmt_usd(x: float) -> str:
    x = float(x)
    if abs(x) >= 1_000_000_000:
        return f"${x / 1_000_000_000:.2f}B"
    if abs(x) >= 1_000_000:
        return f"${x / 1_000_000:.2f}M"
    if abs(x) >= 1_000:
        return f"${x / 1_000:.1f}K"
    if abs(x) >= 1:
        return f"${x:,.2f}"
    # tiny token prices: keep 4 significant digits
    return f"${x:.4g}"


def fmt_pct(x: float) -> str:
    return f"{float(x):.2f}%"


def fmt_int(x: float) -> str:
    return f"{int(x):,}"


_ADDR = __import__("re").compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")


def short_endpoint(endpoint: str) -> str:
    """Shorten long addresses inside an endpoint for display: 8J69…pump."""
    return _ADDR.sub(lambda m: m.group(0)[:4] + "…" + m.group(0)[-4:], endpoint)
