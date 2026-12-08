"""
The agent's brain, step by step:

  1. GATHER   pull token, info, holders and price history from CoinGecko
  2. VERIFY   read the mint account on Solana and compare
  3. RECORD   turn every number into a cited Fact in the ledger
  4. JUDGE    run plain, readable rules over the facts to raise red flags
  5. SCORE    add the flag weights into a 0 to 100 risk score

No AI is involved in steps 1 to 5. The rules are ordinary Python you can
read and argue with. The AI (optional) only writes the summary, in memo.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .coingecko import CoinGecko
from .ledger import Ledger, Source, fmt_int, fmt_pct, fmt_usd, utc_now
from . import solana_rpc


@dataclass
class Flag:
    code: str            # stable id, e.g. "MINT_AUTHORITY_ACTIVE"
    severity: str        # "HIGH", "MEDIUM", "LOW" or "INFO"
    title: str
    detail: str          # one sentence, numbers cited as [F#]
    weight: int          # points added to the risk score
    facts: List[str]     # fact ids this flag relies on


@dataclass
class Report:
    mint: str
    name: str = ""
    symbol: str = ""
    generated_at: str = field(default_factory=utc_now)
    score: Optional[int] = None
    tier: str = "UNKNOWN"
    coverage: float = 0.0        # share of checks that had data (0 to 1)
    flags: List[Flag] = field(default_factory=list)
    ledger: Ledger = field(default_factory=Ledger)
    memo: str = ""
    memo_mode: str = "template"  # "template" or "ai"
    grounding: Dict[str, Any] = field(default_factory=dict)
    sample_data: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mint": self.mint,
            "name": self.name,
            "symbol": self.symbol,
            "generated_at": self.generated_at,
            "score": self.score,
            "tier": self.tier,
            "coverage": round(self.coverage, 2),
            "flags": [asdict(f) for f in self.flags],
            "memo": self.memo,
            "memo_mode": self.memo_mode,
            "grounding": self.grounding,
            "sample_data": self.sample_data,
            **self.ledger.to_dict(),
            "attribution": "Market and onchain data provided by CoinGecko (https://www.coingecko.com/en/api)",
        }


# ----------------------------------------------------------------- helpers

def _f(x: Any) -> Optional[float]:
    try:
        if x is None or x == "":
            return None
        return float(x)
    except (TypeError, ValueError):
        return None


def _age_hours(iso: Optional[str]) -> Optional[float]:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - t).total_seconds() / 3600
    except ValueError:
        return None


def _yes_no(flag: Any) -> Optional[bool]:
    """CoinGecko returns "yes"/"no"/"unknown" for authority flags."""
    if isinstance(flag, bool):
        return flag
    if isinstance(flag, str):
        s = flag.strip().lower()
        if s == "yes":
            return True
        if s == "no":
            return False
    return None


# --------------------------------------------------------- step 1-3: facts

def record_token(ledger: Ledger, src: Source, payload: Dict[str, Any], report: Report) -> Optional[str]:
    """Facts from /tokens/{mint}?include=top_pools. Returns the top pool address."""
    attrs = ((payload or {}).get("data") or {}).get("attributes") or {}
    report.name = attrs.get("name") or ""
    report.symbol = attrs.get("symbol") or ""

    price = _f(attrs.get("price_usd"))
    if price is not None:
        ledger.add_fact("price_usd", "Price", price, fmt_usd(price), src)
    mcap = _f(attrs.get("market_cap_usd"))
    fdv = _f(attrs.get("fdv_usd"))
    if mcap:
        ledger.add_fact("market_cap_usd", "Market cap", mcap, fmt_usd(mcap), src)
    if fdv:
        ledger.add_fact("fdv_usd", "Fully diluted value", fdv, fmt_usd(fdv), src)
    reserve = _f(attrs.get("total_reserve_in_usd"))
    if reserve is not None:
        ledger.add_fact("liquidity_usd", "Total DEX liquidity", reserve, fmt_usd(reserve), src)
    vol = _f((attrs.get("volume_usd") or {}).get("h24"))
    if vol is not None:
        ledger.add_fact("volume_24h_usd", "24h volume", vol, fmt_usd(vol), src)
    supply = _f(attrs.get("normalized_total_supply"))
    if supply is not None:
        ledger.add_fact("cg_supply", "Total supply (CoinGecko)", supply, fmt_int(supply), src)

    base_value = mcap or fdv
    if reserve is not None and base_value:
        ratio = reserve / base_value * 100
        ledger.add_fact("liq_to_mcap_pct", "Liquidity as % of market cap", ratio, fmt_pct(ratio), src)

    # Top pool details live in "included"
    pool_ids = [p.get("id", "") for p in
                (((payload.get("data") or {}).get("relationships") or {})
                 .get("top_pools") or {}).get("data") or []]
    top_pool = None
    for item in payload.get("included") or []:
        if item.get("type") == "pool" and (not pool_ids or item.get("id") == pool_ids[0]):
            top_pool = item.get("attributes") or {}
            break
    if not top_pool:
        return None

    pool_addr = top_pool.get("address")
    ledger.add_fact("top_pool", "Top pool", top_pool.get("name") or pool_addr,
                    top_pool.get("name") or pool_addr, src)
    age = _age_hours(top_pool.get("pool_created_at"))
    if age is not None:
        days = age / 24
        ledger.add_fact("pool_age_days", "Top pool age", days, f"{days:.1f} days", src)
    tx = ((top_pool.get("transactions") or {}).get("h24") or {})
    buys, sells = tx.get("buys"), tx.get("sells")
    if buys is not None and sells is not None:
        ledger.add_fact("buys_24h", "24h buys (top pool)", buys, fmt_int(buys), src)
        ledger.add_fact("sells_24h", "24h sells (top pool)", sells, fmt_int(sells), src)
    chg = _f((top_pool.get("price_change_percentage") or {}).get("h24"))
    if chg is not None:
        ledger.add_fact("price_change_24h_pct", "24h price change", chg, fmt_pct(chg), src)
    sus = top_pool.get("community_sus_report")
    if isinstance(sus, (int, float)) and sus > 0:
        ledger.add_fact("community_sus_reports", "Community suspicious reports", sus, fmt_int(sus), src)
    return pool_addr


def record_info(ledger: Ledger, src: Source, payload: Dict[str, Any]) -> None:
    """Facts from /tokens/{mint}/info."""
    attrs = ((payload or {}).get("data") or {}).get("attributes") or {}
    holders = attrs.get("holders") or {}
    count = holders.get("count")
    if count is not None:
        ledger.add_fact("holder_count", "Holder count", count, fmt_int(count), src)
    dist = holders.get("distribution_percentage") or {}
    top10 = _f(dist.get("top_10"))
    if top10 is not None:
        ledger.add_fact("top10_pct", "Top 10 holders share", top10, fmt_pct(top10), src)

    for key, label in (("mint_authority", "Mint authority (CoinGecko)"),
                       ("freeze_authority", "Freeze authority (CoinGecko)")):
        val = _yes_no(attrs.get(key))
        if val is not None:
            ledger.add_fact(f"cg_{key}", label, val, "active" if val else "renounced", src)

    honeypot = attrs.get("is_honeypot")
    if isinstance(honeypot, str) and honeypot.lower() in ("yes", "no"):
        ledger.add_fact("honeypot", "Honeypot check (CoinGecko)", honeypot.lower() == "yes",
                        honeypot.lower(), src)

    dev = _f(attrs.get("developer_holding_percentage"))
    if dev is not None:
        ledger.add_fact("dev_holding_pct", "Developer wallet holding", dev, fmt_pct(dev), src)
    gt = _f(attrs.get("gt_score"))
    if gt is not None:
        ledger.add_fact("gt_score", "GeckoTerminal trust score (0-100)", gt, f"{gt:.1f}", src)
    cats = attrs.get("categories") or []
    if cats:
        ledger.add_fact("categories", "Categories", cats, ", ".join(cats), src)
    lp = attrs.get("launchpad_details") or {}
    if lp.get("completed") is not None:
        ledger.add_fact("launchpad_graduated", "Graduated from launchpad", bool(lp.get("completed")),
                        "yes" if lp.get("completed") else "no", src)


def record_holders(ledger: Ledger, src: Source, payload: Dict[str, Any]) -> None:
    """Facts from /tokens/{mint}/top_holders."""
    holders = (((payload or {}).get("data") or {}).get("attributes") or {}).get("holders") or []
    if not holders:
        return
    first = holders[0]
    pct = _f(first.get("percentage"))
    if pct is not None:
        label = first.get("label") or "unlabeled wallet"
        ledger.add_fact("largest_holder_pct", "Largest single holder", pct, fmt_pct(pct), src)
        ledger.add_fact("largest_holder_label", "Largest holder label", label, label, src)
        ledger.add_fact("largest_holder_address", "Largest holder address",
                        first.get("address", ""), first.get("address", ""), src)


def record_ohlcv(ledger: Ledger, src: Source, payload: Dict[str, Any]) -> None:
    """Facts from /pools/{pool}/ohlcv/day (candles are [ts, open, high, low, close, volume])."""
    candles = ((((payload or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list")) or []
    candles = [c for c in candles if isinstance(c, list) and len(c) >= 5]
    if len(candles) < 2:
        return
    highs = [_f(c[2]) for c in candles if _f(c[2]) is not None]
    closes = sorted(candles, key=lambda c: c[0])
    last_close = _f(closes[-1][4])
    if not highs or not last_close:
        return
    peak = max(highs)
    drawdown = (1 - last_close / peak) * 100 if peak else 0
    ledger.add_fact("days_of_history", "Days of price history", len(candles), fmt_int(len(candles)), src)
    ledger.add_fact("peak_price_usd", "Highest price in window", peak, fmt_usd(peak), src)
    ledger.add_fact("drawdown_pct", "Drop from window high", drawdown, fmt_pct(drawdown), src)


def record_chain(ledger: Ledger, src: Source, info: Dict[str, Any]) -> None:
    """Facts from the Solana mint account."""
    program = info.get("_program", "")
    is_2022 = program == solana_rpc.TOKEN_2022_PROGRAM
    ledger.add_fact("token_program", "Token program", "Token-2022" if is_2022 else "SPL Token",
                    "Token-2022" if is_2022 else "SPL Token", src)
    mint_auth = info.get("mintAuthority")
    freeze_auth = info.get("freezeAuthority")
    ledger.add_fact("chain_mint_authority", "Mint authority (on chain)", bool(mint_auth),
                    "active" if mint_auth else "renounced", src)
    ledger.add_fact("chain_freeze_authority", "Freeze authority (on chain)", bool(freeze_auth),
                    "active" if freeze_auth else "renounced", src)
    decimals = info.get("decimals")
    raw_supply = _f(info.get("supply"))
    if raw_supply is not None and isinstance(decimals, int):
        supply = raw_supply / (10 ** decimals)
        ledger.add_fact("chain_supply", "Total supply (on chain)", supply, fmt_int(supply), src)

    for ext in info.get("extensions") or []:
        name = ext.get("extension")
        state = ext.get("state") or {}
        if name == "permanentDelegate" and state.get("delegate"):
            ledger.add_fact("ext_permanent_delegate", "Token-2022 permanent delegate", True, "set", src)
        elif name == "transferHook" and state.get("programId"):
            ledger.add_fact("ext_transfer_hook", "Token-2022 transfer hook", True, "set", src)
        elif name == "transferFeeConfig":
            fee = (state.get("newerTransferFee") or {}).get("transferFeeBasisPoints")
            if fee is not None:
                pct = float(fee) / 100
                ledger.add_fact("ext_transfer_fee_pct", "Token-2022 transfer fee", pct, fmt_pct(pct), src)
        elif name == "defaultAccountState" and str(state.get("accountState", "")).lower() == "frozen":
            ledger.add_fact("ext_default_frozen", "Token-2022 new accounts start frozen", True, "yes", src)
        elif name == "nonTransferable":
            ledger.add_fact("ext_non_transferable", "Token-2022 non-transferable", True, "yes", src)
        elif name == "pausableConfig" and state.get("authority"):
            ledger.add_fact("ext_pausable", "Token-2022 pausable", True, "yes", src)


# ------------------------------------------------------------ step 4: rules

def judge(ledger: Ledger) -> List[Flag]:
    """Plain rules. Each one cites the facts it used."""
    flags: List[Flag] = []
    g = ledger.get

    def add(code, severity, title, detail, weight, *keys):
        ids = [g(k).id for k in keys if g(k)]
        flags.append(Flag(code, severity, title, detail, weight, ids))

    def cite(key):
        fact = g(key)
        return f"{fact.display} [{fact.id}]" if fact else "n/a"

    # Authorities: trust the chain first, fall back to CoinGecko's flag.
    for kind, weight in (("mint", 25), ("freeze", 20)):
        chain, cg = g(f"chain_{kind}_authority"), g(f"cg_{kind}_authority")
        active = chain.value if chain else (cg.value if cg else None)
        if active:
            what = "mint more tokens" if kind == "mint" else "freeze holders' tokens"
            ref = chain or cg
            add(f"{kind.upper()}_AUTHORITY_ACTIVE", "HIGH", f"{kind.title()} authority is still active",
                f"A single key can still {what}: {kind} authority is {ref.display} [{ref.id}].",
                weight, ref.key)
        if chain and cg and chain.value != cg.value:
            add(f"{kind.upper()}_AUTHORITY_MISMATCH", "INFO", f"{kind.title()} authority: sources disagree",
                f"CoinGecko says {cg.display} [{cg.id}] but the chain says {chain.display} [{chain.id}]. "
                f"The chain read is newer and wins.", 0, cg.key, chain.key)

    # Token-2022 extensions that let the issuer take or lock tokens
    if g("ext_permanent_delegate"):
        add("PERMANENT_DELEGATE", "HIGH", "Issuer can move anyone's tokens",
            f"Token-2022 permanent delegate is {cite('ext_permanent_delegate')}: that key can transfer or burn tokens from any holder.",
            30, "ext_permanent_delegate")
    if g("ext_default_frozen"):
        add("DEFAULT_FROZEN", "HIGH", "New holder accounts start frozen",
            f"New token accounts start frozen {cite('ext_default_frozen')}, so buyers may be unable to sell.",
            20, "ext_default_frozen")
    if g("ext_pausable"):
        add("PAUSABLE", "HIGH", "Transfers can be paused",
            f"The Token-2022 pausable extension is {cite('ext_pausable')}.", 20, "ext_pausable")
    if g("ext_non_transferable"):
        add("NON_TRANSFERABLE", "HIGH", "Token cannot be transferred",
            f"The mint is non-transferable {cite('ext_non_transferable')}.", 25, "ext_non_transferable")
    if g("ext_transfer_hook"):
        add("TRANSFER_HOOK", "MEDIUM", "Custom code runs on every transfer",
            f"A Token-2022 transfer hook is {cite('ext_transfer_hook')}; it can block or tax sells.",
            10, "ext_transfer_hook")
    fee = ledger.value("ext_transfer_fee_pct")
    if fee is not None and fee > 0:
        add("TRANSFER_FEE", "MEDIUM" if fee >= 5 else "LOW", "Transfer fee on every move",
            f"Every transfer pays a fee of {cite('ext_transfer_fee_pct')}.", 10 if fee >= 5 else 3,
            "ext_transfer_fee_pct")

    if ledger.value("honeypot") is True:
        add("HONEYPOT", "HIGH", "Flagged as a honeypot",
            f"CoinGecko's honeypot check says {cite('honeypot')}.", 30, "honeypot")

    # Holder concentration
    top10 = ledger.value("top10_pct")
    if top10 is not None:
        if top10 >= 50:
            add("TOP10_CONCENTRATION", "HIGH", "Top 10 wallets hold most of the supply",
                f"The top 10 holders own {cite('top10_pct')} of supply.", 20, "top10_pct")
        elif top10 >= 30:
            add("TOP10_CONCENTRATION", "MEDIUM", "Top 10 wallets hold a large share",
                f"The top 10 holders own {cite('top10_pct')} of supply.", 10, "top10_pct")
    largest = ledger.value("largest_holder_pct")
    if largest is not None and largest >= 15:
        add("WHALE", "MEDIUM", "One wallet holds a big slice",
            f"The largest holder ({cite('largest_holder_label')}) has {cite('largest_holder_pct')}. "
            f"Check whether it is a pool or locker before reading this as a whale.",
            10, "largest_holder_pct", "largest_holder_label")
    dev = ledger.value("dev_holding_pct")
    if dev is not None and dev >= 5:
        add("DEV_HOLDING", "MEDIUM" if dev >= 10 else "LOW", "Developer still holds supply",
            f"The developer wallet holds {cite('dev_holding_pct')}.", 10 if dev >= 10 else 4, "dev_holding_pct")

    # Liquidity
    liq = ledger.value("liquidity_usd")
    if liq is not None:
        if liq < 10_000:
            add("THIN_LIQUIDITY", "HIGH", "Very thin liquidity",
                f"Total DEX liquidity is only {cite('liquidity_usd')}.", 15, "liquidity_usd")
        elif liq < 50_000:
            add("THIN_LIQUIDITY", "MEDIUM", "Thin liquidity",
                f"Total DEX liquidity is {cite('liquidity_usd')}.", 8, "liquidity_usd")
    ratio = ledger.value("liq_to_mcap_pct")
    if ratio is not None and ratio < 5:
        add("LOW_LIQ_RATIO", "MEDIUM" if ratio < 2 else "LOW", "Market cap is far bigger than liquidity",
            f"Liquidity is {cite('liq_to_mcap_pct')} of market cap, so the quoted cap can't be sold into.",
            8 if ratio < 2 else 4, "liq_to_mcap_pct")

    # Age and trading pattern
    age = ledger.value("pool_age_days")
    if age is not None:
        if age < 1:
            add("NEW_POOL", "MEDIUM", "Pool is less than a day old",
                f"The top pool is {cite('pool_age_days')} old.", 10, "pool_age_days")
        elif age < 7:
            add("NEW_POOL", "LOW", "Pool is less than a week old",
                f"The top pool is {cite('pool_age_days')} old.", 5, "pool_age_days")
    buys, sells = ledger.value("buys_24h"), ledger.value("sells_24h")
    if buys is not None and sells is not None and buys > 0 and sells / buys >= 2:
        add("SELL_PRESSURE", "MEDIUM", "Sellers outnumber buyers",
            f"In 24h the top pool saw {cite('sells_24h')} sells against {cite('buys_24h')} buys.",
            8, "sells_24h", "buys_24h")
    dd = ledger.value("drawdown_pct")
    if dd is not None and dd >= 80:
        add("CRASHED", "MEDIUM", "Price has collapsed from its high",
            f"Price is down {cite('drawdown_pct')} from the window high of {cite('peak_price_usd')}.",
            10, "drawdown_pct", "peak_price_usd")
    gt = ledger.value("gt_score")
    if gt is not None and gt < 30:
        add("LOW_GT_SCORE", "LOW", "Low GeckoTerminal trust score",
            f"CoinGecko's GT score is {cite('gt_score')} out of 100.", 6, "gt_score")
    sus = ledger.value("community_sus_reports")
    if sus:
        add("COMMUNITY_REPORTS", "LOW", "Community suspicious reports",
            f"The top pool has {cite('community_sus_reports')} community suspicious reports.", 3,
            "community_sus_reports")

    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "INFO": 3}
    flags.sort(key=lambda f: (order[f.severity], -f.weight))
    return flags


# The checks the score depends on. Coverage = how many we could actually run.
CORE_CHECKS = [
    ("authority", ("chain_mint_authority", "cg_mint_authority")),
    ("holders", ("top10_pct",)),
    ("liquidity", ("liquidity_usd",)),
    ("pool_age", ("pool_age_days",)),
    ("trading", ("buys_24h",)),
    ("history", ("drawdown_pct",)),
    ("whale", ("largest_holder_pct",)),
]


def score(report: Report) -> None:
    ledger = report.ledger
    have = sum(1 for _, keys in CORE_CHECKS if any(ledger.get(k) for k in keys))
    report.coverage = have / len(CORE_CHECKS)
    if have < 3:
        report.score, report.tier = None, "UNKNOWN"   # not enough data to judge
        return
    total = min(100, sum(f.weight for f in report.flags))
    report.score = total
    report.tier = "HIGH" if total >= 60 else "ELEVATED" if total >= 30 else "LOW"


# ---------------------------------------------------------- the full run

MINT_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")  # base58 Solana address


def valid_mint(mint: str) -> bool:
    return bool(MINT_RE.match((mint or "").strip()))


def scan(mint: str, cg: Optional[CoinGecko] = None, rpc_url: str = "",
         use_chain: bool = True) -> Report:
    mint = mint.strip()
    if not valid_mint(mint):
        raise ValueError("That doesn't look like a Solana mint address (base58, 32-44 characters).")
    cg = cg or CoinGecko()
    report = Report(mint=mint)
    ledger = report.ledger

    payload, src = cg.token(ledger, mint)
    top_pool = record_token(ledger, src, payload, report)

    info, src = cg.token_info(ledger, mint)
    if info:
        record_info(ledger, src, info)

    holders, src = cg.top_holders(ledger, mint)
    if holders:
        record_holders(ledger, src, holders)

    if top_pool:
        candles, src = cg.pool_ohlcv_daily(ledger, top_pool)
        if candles:
            record_ohlcv(ledger, src, candles)

    if use_chain:
        chain, src = solana_rpc.get_mint_account(ledger, mint, rpc_url)
        if chain:
            record_chain(ledger, src, chain)

    report.flags = judge(ledger)
    score(report)
    return report
