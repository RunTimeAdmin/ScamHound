"""
Watch mode: the agent working on its own.

Every N minutes it re-scans each token, compares with the last result it
saved, and sends an alert only when something changed: the risk tier moved,
or a new HIGH flag appeared (for example a dev wallet dumping, liquidity
pulled, or a mint authority that shows up on chain). Alerts go to Telegram
or Discord if configured, otherwise they print in the terminal.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List

import requests

from . import config
from .analyze import scan, valid_mint
from .memo import write_memo

STATE_FILE = Path(__file__).parent / "watch_state.json"


def _load_state() -> Dict[str, dict]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(state: Dict[str, dict]) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def changes(old: dict, new: dict) -> List[str]:
    """What is worth telling a human about, comparing two snapshots."""
    out = []
    if not old:
        return out  # first look: just record a baseline
    if old.get("tier") != new.get("tier"):
        out.append(f"Risk tier {old.get('tier')} -> {new.get('tier')} (score {old.get('score')} -> {new.get('score')})")
    added = sorted(set(new.get("high_flags", [])) - set(old.get("high_flags", [])))
    for code in added:
        out.append(f"New HIGH flag: {new['flag_titles'].get(code, code)}")
    cleared = sorted(set(old.get("high_flags", [])) - set(new.get("high_flags", [])))
    for code in cleared:
        out.append(f"HIGH flag cleared: {code}")
    return out


def snapshot(report) -> dict:
    return {
        "name": report.name, "symbol": report.symbol,
        "score": report.score, "tier": report.tier,
        "high_flags": [f.code for f in report.flags if f.severity == "HIGH"],
        "flag_titles": {f.code: f.title for f in report.flags},
        "at": report.generated_at,
    }


def send_alert(text: str) -> None:
    sent = False
    if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID:
        try:
            requests.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
                          json={"chat_id": config.TELEGRAM_CHAT_ID, "text": text,
                                "disable_web_page_preview": True}, timeout=15)
            sent = True
        except requests.RequestException:
            pass
    if config.DISCORD_WEBHOOK_URL:
        try:
            requests.post(config.DISCORD_WEBHOOK_URL, json={"content": text[:1900]}, timeout=15)
            sent = True
        except requests.RequestException:
            pass
    if not sent:
        print("\n=== ALERT ===\n" + text + "\n=============")


def run_once(mints: List[str], state: Dict[str, dict]) -> Dict[str, dict]:
    for mint in mints:
        try:
            report = write_memo(scan(mint), use_ai=False)
        except Exception as exc:
            print(f"[watch] {mint[:6]}… scan failed: {exc}")
            continue
        new = snapshot(report)
        diff = changes(state.get(mint, {}), new)
        label = f"{report.name or mint[:6]} ({report.symbol})"
        print(f"[watch] {report.generated_at} {label}: {report.tier} score={report.score}"
              + (f"  CHANGES: {len(diff)}" if diff else ""))
        if diff:
            send_alert(f"ScamHound Long Tail: {label}\n" + "\n".join(f"- {d}" for d in diff) +
                       f"\nMint: {mint}\nData: CoinGecko API")
        state[mint] = new
    return state


def watch(mints: List[str], every_minutes: int = 15, once: bool = False) -> int:
    bad = [m for m in mints if not valid_mint(m)]
    if bad:
        print("Not valid Solana mint addresses:", ", ".join(bad))
        return 2
    every_minutes = max(1, every_minutes)
    state = _load_state()
    while True:
        state = run_once(mints, state)
        _save_state(state)
        if once:
            return 0
        time.sleep(every_minutes * 60)
