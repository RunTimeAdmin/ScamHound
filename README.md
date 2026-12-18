# ScamHound 🐕

Rug-risk checks for Solana tokens that show where every number came from. Each figure in a report carries a tag like `[F14]` that points to the API call behind it. The mint account gets read straight from Solana, so mint authority, freeze authority and Token-2022 extensions such as a permanent delegate come from the chain, not from an aggregator.

An AI can write the summary, but it never picks the numbers. A grounding check re-reads the AI draft and throws it out if it holds one figure that isn't in the evidence, or a number with no citation. The tests feed it "This token will 10x to $5.00 soon [F1]" and it falls back to the template memo. When too few checks have data, the score says UNKNOWN instead of safe.

A run on the built-in sample (CoinGecko's documentation example, no key needed):

```
$ python -m longtail scan --sample
*** SAMPLE DATA (CoinGecko docs examples, not a live reading) ***

Wojak (WOJAK): Low risk on the checks we could run (score 20/100, 71% of checks had data).
...
Red flags:
- MEDIUM: Top 10 wallets hold a large share. The top 10 holders own 32.95% [F14] of supply.
- MEDIUM: Developer still holds supply. The developer wallet holds 10.72% [F17].
...
Grounding check: PASSED (11 numbers checked, memo by template)

Evidence:
  ...
  [F14] Top 10 holders share: 32.95%   <- CoinGecko API (docs example) GET /onchain/networks/solana/tokens/8J69…pump/info
  [F17] Developer wallet holding: 10.72%   <- CoinGecko API (docs example) GET /onchain/networks/solana/tokens/8J69…pump/info
```

That agent lives in [`longtail/`](longtail/README.md). It was built for the CoinGecko x Superteam Long Tail hackathon and needs only a CoinGecko API key. The original app in `scamhound/` watches new tokens from Bags.fm, pump.fun, LetsBonk and Moonshot, scores them with Claude or DeepSeek, then applies rule-based weights and a floor when diligence data is missing. It serves a live dashboard, a tiered API and an embeddable risk badge. Both are screens, not audits, and neither is financial advice.

```bash
pip install -r longtail/requirements.txt
python -m longtail scan --sample          # no key needed
```

## Features

- **Multi-LLM Scoring** — Choose between Anthropic Claude or DeepSeek for AI risk analysis
- **Multi-Platform Feeds** — Monitor tokens from Bags.fm, pump.fun, LetsBonk, Moonshot
- **Real-Time Dashboard** — WebSocket-powered live scoring with search, filter, and pagination
- **Tiered API Access** — Free/Builder/Pro tiers with rate limiting and daily call caps
- **Score History & Re-Scoring** — 24-hour automatic re-scoring with visual score timeline
- **Creator Leaderboard** — Reputation ranking of token creators by average risk score
- **Pro Watchlist** — Custom token watchlists for Pro-tier API key users
- **Batch Scanning** — Scan up to 50 tokens in a single API call (Builder+ tier)
- **Embeddable Widget** — Drop-in risk badge for external sites
- **External Verification Links** — Quick links to Solscan, Birdeye, DexScreener, BubbleMaps
- **Twitter Alerts** — Automated high-risk token alerts (when auto-scan enabled)

## Quick Start

### Prerequisites
- Python 3.10+
- API keys: Helius, Birdeye, and one LLM provider (Anthropic or DeepSeek)

### Setup
```bash
git clone https://github.com/RunTimeAdmin/ScamHound.git
cd ScamHound/scamhound
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or: venv\Scripts\activate  # Windows
pip install -r ../requirements.txt
cp .env.example .env
# Edit .env with your API keys
python main.py
```

Dashboard available at http://localhost:8000

## Configuration

Configuration is read from `.env` and optionally overridden by `scamhound/config.json` (written from the settings page). See `.env.example` for the complete reference.

### Key Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_PROVIDER` | `anthropic` | AI provider: "anthropic" or "deepseek" |
| `ANTHROPIC_MODEL` | `claude-sonnet-4-20250514` | Anthropic model name override |
| `DEEPSEEK_MODEL` | `deepseek-chat` | DeepSeek model name override |
| `LLM_MAX_RETRIES` | `2` | Retries before fallback `UNSCORED` |
| `LLM_RETRY_BACKOFF_SECONDS` | `1.0` | Base backoff between LLM retry attempts |
| `AUTO_SCAN_ENABLED` | `false` | Enable background auto-polling for new tokens |
| `POLL_INTERVAL_SECONDS` | `60` | Seconds between auto-scan cycles |
| `PUMPFUN_ENABLED` | `false` | Enable pump.fun token feed (`ENABLE_PUMPFUN` also accepted) |
| `RISK_ALERT_THRESHOLD` | `65` | Minimum risk score to trigger alerts |
| `SCAMHOUND_SOAK_MODE` | `false` | Disable API usage charging during score soak period |
| `PORT` | `8000` | Dashboard server port |

### Soak Monitoring

Use `SCAMHOUND_SOAK_MODE=true` during score validation windows to avoid billing
while observing model quality. Monitor summary metrics with:

- `GET /api/soak/audit`
- `GET /api/_legacy/soak/audit`
- `GET /api/soak/audit/samples` (manual spot-check sample set)

Generate a local soak report from SQLite:

```bash
python scamhound/soak_report.py --summary-limit 200 --sample-limit 50
```

## Architecture

```
┌─────────────────────────────────────────────────┐
│                 Platform Router                   │
│  (Bags.fm │ pump.fun │ LetsBonk │ Moonshot)     │
└─────────────────┬───────────────────────────────┘
                  │ new tokens
                  ▼
┌─────────────────────────────────────────────────┐
│              Enrichment Layer                     │
│  Helius (on-chain) │ Birdeye (market) │ BMaps   │
└─────────────────┬───────────────────────────────┘
                  │ enriched data
                  ▼
┌─────────────────────────────────────────────────┐
│            AI Scoring Engine                      │
│     Claude / DeepSeek → Risk Score 0-100         │
└─────────────────┬───────────────────────────────┘
                  │ scored tokens
                  ▼
┌─────────────────────────────────────────────────┐
│           Delivery Layer                         │
│  Dashboard │ API │ WebSocket │ Twitter │ Widget  │
└─────────────────────────────────────────────────┘
```

## API Tiers

| Tier | Daily Calls | Features |
|------|-------------|----------|
| Free | 50 | Manual scan, dashboard access |
| Builder | 500 | + Batch scan, search/filter API |
| Pro | 5000 | + Watchlist, score history, priority support |

## Production Deployment

See `deploy/README.md` for full instructions. Quick summary:

```bash
# On VPS (Ubuntu 22.04)
cd /opt/scamhound
git pull
systemctl restart scamhound
journalctl -u scamhound --no-pager -n 10
```

## FAQ

**Why isn't auto-scanning running?**
Set `AUTO_SCAN_ENABLED=true` in your `.env`. It defaults to false to prevent accidental API credit usage.

**How do I switch to DeepSeek (cheaper)?**
Set `LLM_PROVIDER=deepseek` and `DEEPSEEK_API_KEY=your_key` in `.env`.

**Why did a token's score change?**
ScamHound re-scores tokens every 24 hours. Check the score history chart on the token detail page.

## License

MIT
