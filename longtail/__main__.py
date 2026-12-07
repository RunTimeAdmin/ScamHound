"""
Command line entry point.

  python -m longtail scan <MINT>            one report in the terminal
  python -m longtail scan <MINT> --json     the same report as JSON
  python -m longtail scan --sample          demo on CoinGecko docs data, no key needed
  python -m longtail watch <MINT> [<MINT>…] re-check every N minutes, alert on change
  python -m longtail serve                  web page at http://localhost:8010
"""

import argparse
import json
import logging
import sys

from . import config
from .ledger import short_endpoint


def _print_report(report) -> None:
    led = report.ledger
    if report.sample_data:
        print("*** SAMPLE DATA (CoinGecko docs examples, not a live reading) ***\n")
    print(report.memo)
    print("\nGrounding check:", "PASSED" if report.grounding.get("ok") else "FAILED",
          f"({report.grounding.get('numbers_checked', 0)} numbers checked, memo by {report.memo_mode})")
    if report.grounding.get("ai_rejected"):
        print("  The AI memo was rejected for unsupported numbers:",
              report.grounding["ai_rejected"].get("unsupported"))
    print("\nEvidence:")
    for f in led.facts:
        src = led.source(f.source_id)
        print(f"  [{f.id}] {f.label}: {f.display}   <- {src.provider} {short_endpoint(src.endpoint)}")
    print("\nData provided by CoinGecko: https://www.coingecko.com/en/api")


def main(argv=None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="longtail", description="ScamHound Long Tail due-diligence agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="scan one token")
    p_scan.add_argument("mint", nargs="?", help="Solana token mint address")
    p_scan.add_argument("--sample", action="store_true", help="use CoinGecko docs sample data (no key)")
    p_scan.add_argument("--json", action="store_true", help="print JSON")
    p_scan.add_argument("--no-ai", action="store_true", help="skip the AI memo even if a key is set")
    p_scan.add_argument("--no-chain", action="store_true", help="skip the direct Solana check")

    p_watch = sub.add_parser("watch", help="re-check tokens on a timer and alert on changes")
    p_watch.add_argument("mints", nargs="+")
    p_watch.add_argument("--every", type=int, default=15, help="minutes between checks (default 15)")
    p_watch.add_argument("--once", action="store_true", help="run one round and exit")

    p_serve = sub.add_parser("serve", help="start the web page")
    p_serve.add_argument("--port", type=int, default=config.LONGTAIL_PORT)
    p_serve.add_argument("--host", default="127.0.0.1")

    args = parser.parse_args(argv)

    if args.cmd == "scan":
        from .analyze import scan
        from .memo import write_memo
        if args.sample:
            from .sample import sample_scan
            report = sample_scan()
        else:
            if not args.mint:
                parser.error("give a mint address, or use --sample")
            if not config.COINGECKO_API_KEY:
                print("No COINGECKO_API_KEY set. Copy longtail/.env.example to longtail/.env "
                      "and add your key, or try: python -m longtail scan --sample", file=sys.stderr)
                return 2
            try:
                report = scan(args.mint, use_chain=not args.no_chain)
            except Exception as exc:
                print(f"Scan failed: {exc}", file=sys.stderr)
                return 1
        write_memo(report, use_ai=not args.no_ai)
        if args.json:
            print(json.dumps(report.to_dict(), indent=2, default=str))
        else:
            _print_report(report)
        return 0

    if args.cmd == "watch":
        from .watch import watch
        return watch(args.mints, every_minutes=args.every, once=args.once)

    if args.cmd == "serve":
        import uvicorn
        from .web import app
        print(f"ScamHound Long Tail on http://{args.host}:{args.port}")
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
