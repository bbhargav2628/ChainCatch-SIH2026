import httpx
import pytest

from app import cache, config, live_tracing
from app.blockchain import etherscan, tronscan
from app.blockchain.base import (
    InvalidAddressError,
    MissingAPIKeyError,
    RateLimitError,
    UpstreamAPIError,
    UpstreamTimeoutError,
)


class _DummyResp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_etherscan_normal_and_rate_limit(monkeypatch):
    def fake_ok(url, params, timeout):
        if params.get("action") == "txlist":
            return _DummyResp(200, {
                "status": "1",
                "result": [{
                    "hash": "0xtx1",
                    "from": "0x1111111111111111111111111111111111111111",
                    "to": "0x2222222222222222222222222222222222222222",
                    "value": str(2 * 10**18),
                    "timeStamp": "1768380000",
                    "blockNumber": "19000001",
                }],
            })
        return _DummyResp(200, {"status": "0", "message": "No transactions found", "result": []})

    monkeypatch.setattr(httpx, "get", fake_ok)
    txs = etherscan.fetch_transactions("0x1111111111111111111111111111111111111111", "k", 10, 5)
    assert len(txs) == 1
    assert txs[0].amount == 2.0 and txs[0].asset == "ETH"

    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _DummyResp(429, {}))
    with pytest.raises(RateLimitError):
        etherscan.fetch_transactions("0x1111111111111111111111111111111111111111", "k", 10, 5)

    def raise_timeout(*a, **kw):
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(httpx, "get", raise_timeout)
    with pytest.raises(UpstreamTimeoutError):
        etherscan.fetch_transactions("0x1111111111111111111111111111111111111111", "k", 10, 5)


def test_tronscan_error_handling(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _DummyResp(500, {}))
    with pytest.raises(UpstreamAPIError):
        tronscan.fetch_transactions("T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb", None, 10, 5)


def test_live_trace_validation_and_bridge_attribution(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "ETHERSCAN_API_KEY", "test-key")

    with pytest.raises(InvalidAddressError):
        live_tracing.trace_wallet("not-an-address", "ethereum")

    root = "0x1111111111111111111111111111111111111111"
    bridge = "0x3ee18b2214aff97000d974cf647e7c347e8fa585"  # Wormhole Bridge

    def fake_fetch(address, api_key, max_tx, timeout):
        if address.lower() == root:
            from app.blockchain.base import NormalizedTx
            return [
                NormalizedTx("ethereum", "0xdust", root, "0x9999999999999999999999999999999999999999", 0.00001, "ETH", "2026-02-01T10:00:00Z", 1),
                NormalizedTx("ethereum", "0xbridge", root, bridge, 5.5, "ETH", "2026-02-01T10:05:00Z", 2),
            ]
        return []

    monkeypatch.setattr(etherscan, "fetch_transactions", fake_fetch)
    case, meta = live_tracing.trace_wallet(root, "ethereum", direction="outgoing")
    assert meta["data_source"] == "live"
    assert case["cross_chain"] is not None
    assert case["cross_chain"]["bridge_name"] == "Wormhole Token Bridge"
    assert case["signals"]["cross_chain_signals"] == 0.85
    # Dust transfer should have been filtered out
    assert all(e["tx_hash"] != "0xdust" for e in case["edges"])

    monkeypatch.setattr(config, "ETHERSCAN_API_KEY", "")
    with pytest.raises(MissingAPIKeyError):
        live_tracing.trace_wallet(root, "ethereum")
