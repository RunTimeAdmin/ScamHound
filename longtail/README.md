# ScamHound Long Tail

**A due-diligence agent for Solana tokens that shows its work.** Paste a mint address. It pulls market, liquidity, holder and pool data from the CoinGecko API, reads the mint account straight from Solana to verify it, runs plain rules to raise red flags, and writes a short memo in which every number is tagged with the API call it came from.

If an AI writes the memo, a grounding check re-reads it and throws it out if it contains a single figure that isn't in the evidence table. The AI picks the words. It never gets to pick the numbers.

Built for the CoinGecko x Superteam **Long Tail** hackathon, AI Agents track (Dec 1 to 15, 2026).

![Report](docs/report-sample.png)
![Evidence table](docs/evidence-sample.png)

*Screenshots above use the built-in sample data (CoinGecko's documentation examples) and say so on the page.*

## What's new (built from Dec 1, 2026)

ScamHound existed before the hackathon. Everything in this `longtail/` folder is new and separate: it doesn't import or change the original app in `../scamhound/`. New in this folder:

- A CoinGecko onchain client that records every call in an evidence ledger
- A direct Solana mint-account check, including Token-2022 extensions
- A rule engine where every flag cites its facts
- A grounding check that rejects AI text with unsupported or uncited numbers
- Watch mode with Telegram or Discord alerts
- A one-page web report, a JSON API and a CLI
- Tests in `../tests/test_longtail.py`

## Quick start (about 5 minutes)

You need Python 3.10 or newer.

**Windows:** double-click `longtail\run_windows.bat`. It sets everything up and opens the page. Then put your key in `longtail\.env` and restart it.

**Mac or Linux:**

```bash
cd ScamHound                          # the repo root
python -m venv longtail/.venv
source longtail/.venv/bin/activate    # Windows: longtail\.venv\Scripts\activate
pip install -r longtail/requirements.txt
cp longtail/.env.example longtail/.env   # then edit it and add COINGECKO_API_KEY
```

No key yet? See the whole thing work on sample data:

```bash
python -m longtail scan --sample
```

With a key:

```bash
python -m longtail scan <MINT_ADDRESS>          # report in the terminal
python -m longtail scan <MINT_ADDRESS> --json   # same report as JSON
python -m longtail serve                        # web page at http://127.0.0.1:8010
python -m longtail watch <MINT> <MINT> --every 15   # re-check every 15 min, alert on change
```

Run the tests:

```bash
python -m pytest tests/test_longtail.py -q
```

## How it works

```
mint ──► 1 GATHER   CoinGecko: token, info, top holders, 30d candles
         2 VERIFY   Solana RPC: mint account (authorities, supply, Token-2022 extensions)
         3 RECORD   every number becomes a Fact [F#] tied to a Source [S#]
         4 JUDGE    plain Python rules raise flags, each citing its facts
         5 SCORE    flag weights add up to 0-100; too little data = UNKNOWN, not "safe"
         6 EXPLAIN  template memo, or an AI memo that must pass the grounding check
         7 WATCH    (optional) repeat on a timer, alert only when something changes
```

Steps 1 to 5 use no AI. The rules live in `analyze.py` and you can read every one.

### The grounding check

`memo.py` pulls every number out of the memo text and checks three things:

1. Each number matches a value in the evidence ledger (1% rounding tolerance).
2. Each sentence that states a number carries a citation tag like `[F14]`.
3. Each tag points to a fact that exists.

Fail any one and the AI draft is discarded, the template memo is shown, and the page says what was rejected. The tests include an AI memo claiming a token "will 10x to $5.00", which gets rejected.

## How CoinGecko API is used

All calls use the `solana` network on CoinGecko's onchain endpoints:

| Endpoint | What the agent takes from it |
|---|---|
| `GET /onchain/networks/solana/tokens/{mint}?include=top_pools` | price, market cap, FDV, total liquidity, 24h volume, top pool age, 24h buys and sells, community suspicious reports |
| `GET /onchain/networks/solana/tokens/{mint}/info` | holder count, top-10 share, mint and freeze authority flags, honeypot flag, developer holding %, GT score, categories, launchpad status |
| `GET /onchain/networks/solana/tokens/{mint}/top_holders` | the largest wallet and its label (Analyst plan and up; skipped cleanly on lower plans) |
| `GET /onchain/networks/solana/pools/{pool}/ohlcv/day` | 30 daily candles, for the drop from the window high |

Four calls per scan, cached for 2 minutes in the web app. The key is sent in a header and never appears in reports, logs or the evidence links. Data is attributed to CoinGecko on every page and in every CLI report, per the [attribution guide](https://brand.coingecko.com/resources/attribution-guide).

## How Solana is used

The agent reads each token's mint account directly from Solana (`getAccountInfo`, `jsonParsed`) and doesn't take CoinGecko's word for the scariest checks:

- **Mint and freeze authority.** Chain data wins. If CoinGecko and the chain disagree, the report says so.
- **Token-2022 extensions** that only show up on chain: permanent delegate (the issuer can move anyone's tokens), default-frozen accounts, pausable transfers, non-transferable mints, transfer hooks and transfer fees.
- **Supply**, compared against CoinGecko's figure.

Set `SOLANA_RPC_URL` to a Helius (or other) RPC for heavier use. Only the host name is ever shown in reports.

## Limits, honestly

- It's a screen, not an audit. A clean report means the checks that had data found nothing, and the coverage figure tells you how many had data.
- "Largest holder" is often a pool or locker. The flag says to check before calling it a whale.
- Rule thresholds are judgment calls, written in one place (`judge()` in `analyze.py`) so you can change them.
- Token names and descriptions come from the token's creator, so the AI prompt treats them as data. The grounding check limits what a hostile name could make the memo say about numbers, and the score and flags never come from the AI.

Not financial advice. Do your own research.

## Files

| File | What it does |
|---|---|
| `analyze.py` | gather, verify, record, judge, score |
| `coingecko.py` | CoinGecko client that logs every call |
| `solana_rpc.py` | direct mint-account read |
| `ledger.py` | facts, sources and number formatting |
| `memo.py` | template memo, AI memo, grounding check |
| `watch.py` | timed re-checks and alerts |
| `web.py` | web page and `/api/scan/{mint}` |
| `sample.py`, `fixtures/` | no-key demo on CoinGecko docs examples |
