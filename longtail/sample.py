"""
Sample mode: run the agent on CoinGecko's own documentation examples, so a
judge (or you) can see the full output with no API key. Reports made this
way are marked sample_data=True and the UI shows a SAMPLE DATA banner.
"""

import json
from pathlib import Path

from .ledger import Ledger

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_MINT = "8J69rbLTzWWgUJziFY8jeu5tDwEPBwUz4pKBMr5rpump"
DOCS = "https://docs.coingecko.com/reference/"


class SampleCoinGecko:
    """Same methods as CoinGecko, but reads the saved docs examples."""

    def _load(self, ledger: Ledger, name: str, endpoint: str, doc_page: str):
        data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        src = ledger.add_source("CoinGecko API (docs example)", endpoint, DOCS + doc_page,
                                note="sample data, not live")
        return data, src

    def token(self, ledger, mint):
        return self._load(ledger, "sample_token.json",
                          f"GET /onchain/networks/solana/tokens/{mint}", "token-data-contract-address")

    def token_info(self, ledger, mint):
        return self._load(ledger, "sample_info.json",
                          f"GET /onchain/networks/solana/tokens/{mint}/info", "token-info-contract-address")

    def top_holders(self, ledger, mint):
        src = ledger.add_source("CoinGecko API (docs example)",
                                f"GET /onchain/networks/solana/tokens/{mint}/top_holders",
                                DOCS + "top-token-holders-token-address", ok=False,
                                note="not included in sample mode")
        return None, src

    def pool_ohlcv_daily(self, ledger, pool, days=30):
        src = ledger.add_source("CoinGecko API (docs example)",
                                f"GET /onchain/networks/solana/pools/{pool}/ohlcv/day",
                                DOCS + "pool-ohlcv-contract-address", ok=False,
                                note="not included in sample mode")
        return None, src


def sample_scan():
    from .analyze import scan
    report = scan(SAMPLE_MINT, cg=SampleCoinGecko(), use_chain=False)
    report.sample_data = True
    return report
