"""Tests for the Long Tail agent (longtail/). No network: HTTP is faked."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from longtail import analyze, memo, solana_rpc, watch  # noqa: E402
from longtail.coingecko import CoinGecko  # noqa: E402
from longtail.sample import SampleCoinGecko, sample_scan, SAMPLE_MINT  # noqa: E402

FIX = ROOT / "longtail" / "fixtures"
HOLDERS = Path(__file__).parent / "longtail_fixtures" / "top_holders_docs_example.json"
SECRET = "CG-TESTKEY-should-never-appear"


class FakeResp:
    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data
        self.headers = {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    """Answers CoinGecko paths from fixtures; records headers it was sent."""

    def __init__(self, holders_status=200):
        self.holders_status = holders_status
        self.seen_headers = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.seen_headers.append(headers)
        if url.endswith("/info"):
            return FakeResp(200, json.loads((FIX / "sample_info.json").read_text()))
        if url.endswith("/top_holders"):
            if self.holders_status != 200:
                return FakeResp(self.holders_status)
            return FakeResp(200, json.loads(HOLDERS.read_text()))
        if "/ohlcv/day" in url:
            # peak 1.0 then collapse to 0.1: a 90% drawdown
            return FakeResp(200, {"data": {"attributes": {"ohlcv_list": [
                [3, 0.2, 0.2, 0.1, 0.1, 10], [2, 0.9, 1.0, 0.5, 0.6, 10], [1, 0.5, 0.9, 0.4, 0.8, 10]]}}})
        return FakeResp(200, json.loads((FIX / "sample_token.json").read_text()))


def chain_info(mint_auth=None, freeze_auth=None, extensions=None, program=solana_rpc.TOKEN_PROGRAM):
    info = {"mintAuthority": mint_auth, "freezeAuthority": freeze_auth,
            "supply": "999846202569505", "decimals": 6, "isInitialized": True}
    if extensions:
        info["extensions"] = extensions
    return info, program


class FakeRPC:
    def __init__(self, info, program):
        self.info, self.program = info, program

    def post(self, url, json=None, timeout=None):
        return FakeResp(200, {"result": {"value": {"owner": self.program, "data": {
            "parsed": {"type": "mint", "info": self.info}}}}})


def run(monkeypatch, holders_status=200, **chain):
    info, program = chain_info(**chain)
    monkeypatch.setattr(solana_rpc, "requests", FakeRPC(info, program))
    session = FakeSession(holders_status)
    cg = CoinGecko(api_key=SECRET, plan="pro", session=session)
    report = analyze.scan(SAMPLE_MINT, cg=cg)
    return report, session


# ------------------------------------------------------------------ tests

def test_rejects_bad_mint():
    with pytest.raises(ValueError):
        analyze.scan("../../etc/passwd", cg=SampleCoinGecko())


def test_api_key_sent_in_header_but_never_recorded(monkeypatch):
    report, session = run(monkeypatch)
    assert session.seen_headers[0]["x-cg-pro-api-key"] == SECRET
    dumped = json.dumps(report.to_dict(), default=str)
    assert SECRET not in dumped


def test_every_flag_cites_existing_facts(monkeypatch):
    report, _ = run(monkeypatch)
    ids = {f.id for f in report.ledger.facts}
    assert report.flags
    for flag in report.flags:
        assert flag.facts and set(flag.facts) <= ids


def test_clean_token_scores_low_and_concentration_flags(monkeypatch):
    report, _ = run(monkeypatch)
    codes = {f.code for f in report.flags}
    assert "TOP10_CONCENTRATION" in codes          # 32.95% top 10
    assert "WHALE" in codes                        # 31% largest holder in fixture
    assert "CRASHED" in codes                      # 90% drawdown in fake candles
    assert "MINT_AUTHORITY_ACTIVE" not in codes
    assert report.coverage == 1.0


def test_chain_beats_coingecko_on_authority(monkeypatch):
    report, _ = run(monkeypatch, mint_auth="Auth1111111111111111111111111111111111111111")
    codes = {f.code for f in report.flags}
    assert "MINT_AUTHORITY_ACTIVE" in codes
    assert "MINT_AUTHORITY_MISMATCH" in codes      # CoinGecko said renounced


def test_token2022_permanent_delegate_is_high(monkeypatch):
    ext = [{"extension": "permanentDelegate", "state": {"delegate": "Del11111111111111111111111111111111111111111"}},
           {"extension": "transferFeeConfig", "state": {"newerTransferFee": {"transferFeeBasisPoints": 1000}}}]
    report, _ = run(monkeypatch, extensions=ext, program=solana_rpc.TOKEN_2022_PROGRAM)
    by_code = {f.code: f for f in report.flags}
    assert by_code["PERMANENT_DELEGATE"].severity == "HIGH"
    assert by_code["TRANSFER_FEE"].severity == "MEDIUM"
    assert report.ledger.value("ext_transfer_fee_pct") == 10.0
    assert report.tier in ("ELEVATED", "HIGH")


def test_missing_holders_plan_is_recorded_not_fatal(monkeypatch):
    report, _ = run(monkeypatch, holders_status=401)
    failed = [s for s in report.ledger.sources if not s.ok]
    assert failed and "plan" in failed[0].note
    assert report.score is not None


def test_template_memo_is_grounded(monkeypatch):
    report, _ = run(monkeypatch)
    memo.write_memo(report, use_ai=False)
    assert report.grounding["ok"], report.grounding
    assert report.grounding["numbers_checked"] > 5


def test_grounding_catches_invented_number(monkeypatch):
    report, _ = run(monkeypatch)
    top10 = report.ledger.get("top10_pct")
    good = f"The top 10 holders own {top10.display} [{top10.id}] of supply."
    assert memo.check_grounding(good, report)["ok"]
    invented = f"The top 10 holders own 61.20% [{top10.id}] of supply."
    res = memo.check_grounding(invented, report)
    assert not res["ok"] and "61.20%" in res["unsupported"]


def test_grounding_catches_uncited_and_fake_tags(monkeypatch):
    report, _ = run(monkeypatch)
    top10 = report.ledger.get("top10_pct")
    assert memo.check_grounding(f"Top holders own {top10.display} of supply.", report)["uncited"]
    assert memo.check_grounding("Liquidity is fine [F999].", report)["bad_citations"] == ["F999"]


def test_ai_memo_rejected_falls_back_to_template(monkeypatch):
    report, _ = run(monkeypatch)
    monkeypatch.setattr(memo.config, "ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(memo, "ai_memo", lambda r: "This token will 10x to $5.00 soon [F1].")
    memo.write_memo(report)
    assert report.memo_mode == "template"
    assert report.grounding["ai_rejected"]["unsupported"]


def test_ai_memo_accepted_when_grounded(monkeypatch):
    report, _ = run(monkeypatch)
    f = report.ledger.get("liquidity_usd")
    text = f"Liquidity is {f.display} [{f.id}]. This is an automated risk screen, not financial advice."
    monkeypatch.setattr(memo.config, "ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(memo, "ai_memo", lambda r: text)
    memo.write_memo(report)
    assert report.memo_mode == "ai" and report.memo == text


def test_sample_mode_is_labelled():
    report = memo.write_memo(sample_scan(), use_ai=False)
    assert report.sample_data and report.name == "Wojak"
    assert all("docs example" in s.provider for s in report.ledger.sources)


def test_watch_alerts_only_on_change():
    old = {"tier": "LOW", "score": 10, "high_flags": [], "flag_titles": {}}
    new = {"tier": "HIGH", "score": 70, "high_flags": ["MINT_AUTHORITY_ACTIVE"],
           "flag_titles": {"MINT_AUTHORITY_ACTIVE": "Mint authority is still active"}}
    assert watch.changes({}, new) == []            # first sighting = baseline
    assert watch.changes(new, new) == []
    msgs = watch.changes(old, new)
    assert any("LOW -> HIGH" in m for m in msgs)
    assert any("Mint authority" in m for m in msgs)


def test_web_sample_page_and_bad_input():
    from fastapi.testclient import TestClient
    from longtail.web import app
    client = TestClient(app)
    page = client.get("/report?sample=1").text
    assert "SAMPLE DATA" in page and "CoinGecko" in page and "Grounding check passed" in page
    assert "Not a Solana mint" in client.get("/report?mint=%3Cscript%3E").text
    assert "<script>" not in client.get("/report?mint=%3Cscript%3E").text
