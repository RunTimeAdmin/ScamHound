"""
Small CoinGecko API client.

Each call records a Source in the ledger (with a key-free URL), so every
number the agent reports can be traced back to the exact endpoint.

Endpoints used (all on the "solana" network):
  GET /onchain/networks/solana/tokens/{mint}?include=top_pools  price, FDV, market cap, liquidity, volume, top pool
  GET /onchain/networks/solana/tokens/{mint}/info                holders, mint/freeze flags, GT score, dev holding
  GET /onchain/networks/solana/tokens/{mint}/top_holders         largest wallets (Analyst plan and up)
  GET /onchain/networks/solana/pools/{pool}/ohlcv/day            30 days of daily candles for the top pool
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional, Tuple

import requests

from . import config
from .ledger import Ledger, Source

log = logging.getLogger("longtail.coingecko")

PRO_BASE = "https://pro-api.coingecko.com/api/v3"
DEMO_BASE = "https://api.coingecko.com/api/v3"
PROVIDER = "CoinGecko API"


class CoinGeckoError(Exception):
    pass


class CoinGecko:
    def __init__(self, api_key: str = "", plan: str = "pro",
                 session: Optional[requests.Session] = None):
        self.api_key = api_key or config.COINGECKO_API_KEY
        self.plan = (plan or config.COINGECKO_PLAN or "pro").lower()
        self.base = DEMO_BASE if self.plan == "demo" else PRO_BASE
        self.session = session or requests.Session()

    def _headers(self) -> Dict[str, str]:
        headers = {"accept": "application/json",
                   "user-agent": "scamhound-longtail/0.1"}
        if self.api_key:
            name = "x-cg-demo-api-key" if self.plan == "demo" else "x-cg-pro-api-key"
            headers[name] = self.api_key
        return headers

    def get(self, ledger: Ledger, path: str, params: Optional[Dict[str, Any]] = None,
            optional: bool = False) -> Tuple[Optional[Dict[str, Any]], Source]:
        """
        GET a CoinGecko endpoint. Returns (json or None, Source).

        optional=True means "it's fine if this fails" (for example top_holders
        on a plan that doesn't include it). The failure is recorded in the
        ledger instead of raising.
        """
        url = self.base + path
        query = "&".join(f"{k}={v}" for k, v in (params or {}).items())
        public_url = url + (f"?{query}" if query else "")  # never contains the key

        last_error = ""
        for attempt in range(3):
            try:
                resp = self.session.get(url, params=params, headers=self._headers(), timeout=20)
            except requests.RequestException as exc:
                last_error = f"network error: {exc.__class__.__name__}"
                time.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = f"HTTP {resp.status_code}"
                wait = float(resp.headers.get("Retry-After") or 2 * (attempt + 1))
                time.sleep(min(wait, 10))
                continue
            if resp.status_code != 200:
                last_error = f"HTTP {resp.status_code}"
                break
            try:
                data = resp.json()
            except ValueError:
                last_error = "invalid JSON"
                break
            src = ledger.add_source(PROVIDER, f"GET {path}", public_url)
            return data, src

        note = last_error
        if last_error in ("HTTP 401", "HTTP 403"):
            note = f"{last_error}: this endpoint may need a higher CoinGecko plan"
        src = ledger.add_source(PROVIDER, f"GET {path}", public_url, ok=False, note=note)
        if optional:
            log.info("optional call failed: %s %s", path, note)
            return None, src
        raise CoinGeckoError(f"{path}: {note}")

    # ---- the four calls the agent makes ----

    def token(self, ledger: Ledger, mint: str):
        return self.get(ledger, f"/onchain/networks/solana/tokens/{mint}",
                        {"include": "top_pools"})

    def token_info(self, ledger: Ledger, mint: str):
        return self.get(ledger, f"/onchain/networks/solana/tokens/{mint}/info", optional=True)

    def top_holders(self, ledger: Ledger, mint: str):
        return self.get(ledger, f"/onchain/networks/solana/tokens/{mint}/top_holders",
                        {"holders": 10}, optional=True)

    def pool_ohlcv_daily(self, ledger: Ledger, pool: str, days: int = 30):
        return self.get(ledger, f"/onchain/networks/solana/pools/{pool}/ohlcv/day",
                        {"aggregate": 1, "limit": days}, optional=True)
