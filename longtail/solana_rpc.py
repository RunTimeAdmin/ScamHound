"""
Direct Solana check.

CoinGecko already reports mint and freeze authority. We read the mint
account straight from Solana too, for two reasons:
  1. Verification: if CoinGecko and the chain disagree, we say so.
  2. Token-2022 extensions (permanent delegate, transfer hooks, transfer
     fees, pausable, default-frozen accounts) live only on chain, and some
     of them let a creator take or freeze holders' tokens.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

import requests

from . import config
from .ledger import Ledger, Source

PROVIDER = "Solana RPC"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


def _public_rpc_label(url: str) -> str:
    # Never show an RPC URL that may contain an api key (Helius puts it in
    # the query string). Show the host only.
    try:
        from urllib.parse import urlparse
        return f"https://{urlparse(url).hostname}"
    except Exception:
        return "solana-rpc"


def get_mint_account(ledger: Ledger, mint: str, rpc_url: str = "",
                     session: Optional[requests.Session] = None
                     ) -> Tuple[Optional[Dict[str, Any]], Source]:
    """Return (parsed mint info dict or None, Source)."""
    rpc_url = rpc_url or config.SOLANA_RPC_URL
    http = session or requests
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getAccountInfo",
        "params": [mint, {"encoding": "jsonParsed", "commitment": "confirmed"}],
    }
    label = _public_rpc_label(rpc_url)
    endpoint = f"POST getAccountInfo({mint[:6]}…, jsonParsed)"
    try:
        resp = http.post(rpc_url, json=body, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # network, HTTP or JSON error
        src = ledger.add_source(PROVIDER, endpoint, label, ok=False,
                                note=f"{exc.__class__.__name__}")
        return None, src

    value = (payload.get("result") or {}).get("value")
    if not value:
        src = ledger.add_source(PROVIDER, endpoint, label, ok=False,
                                note="account not found")
        return None, src

    data = value.get("data") or {}
    parsed = data.get("parsed") if isinstance(data, dict) else None
    if not parsed or parsed.get("type") != "mint":
        src = ledger.add_source(PROVIDER, endpoint, label, ok=False,
                                note="not an SPL token mint")
        return None, src

    info = dict(parsed.get("info") or {})
    info["_program"] = value.get("owner", "")
    src = ledger.add_source(PROVIDER, endpoint, label)
    return info, src
