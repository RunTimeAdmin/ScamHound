"""
Settings for Long Tail. Everything comes from environment variables, which
you normally put in longtail/.env (copy .env.example to .env first).
"""

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:  # python-dotenv is optional
    pass


def _get(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


# CoinGecko: the hackathon Analyst key is a "pro" key. A free Demo key works
# too (set COINGECKO_PLAN=demo), but top-holder data needs a paid plan.
COINGECKO_API_KEY = _get("COINGECKO_API_KEY")
COINGECKO_PLAN = _get("COINGECKO_PLAN", "pro").lower()

# Solana: the public RPC works for light use. A Helius or other RPC URL is
# more reliable if you have one.
SOLANA_RPC_URL = _get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

# Optional AI narrator. Without a key the agent writes a plain template memo.
ANTHROPIC_API_KEY = _get("ANTHROPIC_API_KEY")
LONGTAIL_MODEL = _get("LONGTAIL_MODEL", "claude-opus-5-5")

# Optional alerts for watch mode.
TELEGRAM_BOT_TOKEN = _get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _get("TELEGRAM_CHAT_ID")
DISCORD_WEBHOOK_URL = _get("DISCORD_WEBHOOK_URL")

# Web app
LONGTAIL_PORT = int(_get("LONGTAIL_PORT", "8010"))
CACHE_SECONDS = int(_get("LONGTAIL_CACHE_SECONDS", "120"))
