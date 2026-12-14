from app import dataset, engine, store


def test_score_risk_thresholds_and_bounds():
    low = engine.score_risk({})
    assert low["score"] == 0
    assert low["level"] == "LOW"

    high = engine.score_risk({k: 2.0 for k in dataset.RISK_WEIGHTS})
    assert high["score"] == 100
    assert high["level"] == "HIGH"
    assert high["confidence"] <= 97


def test_compute_layout_bidirectional():
    nodes = [{"id": "S"}, {"id": "W0"}, {"id": "D1"}]
    edges = [
        {"source": "S", "target": "W0"},
        {"source": "W0", "target": "D1"},
    ]
    positions, hops = engine.compute_layout(nodes, edges, "W0")
    assert positions["S"]["x"] < positions["W0"]["x"] < positions["D1"]["x"]
    assert hops == 1


def test_generate_synthetic_case_is_deterministic():
    c1 = engine.generate_synthetic_case("0xdeadbeef123456")
    c2 = engine.generate_synthetic_case("0xdeadbeef123456")
    assert c1["primary_chain"] == c2["primary_chain"]
    assert len(c1["nodes"]) == len(c2["nodes"])
    assert len(c1["edges"]) == len(c2["edges"])


def test_lookup_vasp_and_public_entity():
    assert dataset.lookup_vasp("0xVASPIND04DEMOENDPOINT000000000000000001", "ethereum")["vasp_id"] == "VASP-IND-04"
    assert dataset.lookup_vasp("TVaspInd07DemoEndpoint00000000000000002", "tron")["vasp_id"] == "VASP-IND-07"
    assert dataset.lookup_public_entity("0x28c6c06298d514db089934071355e5743bf21d60", "ethereum")["vasp_id"] == "BINANCE-14"


def test_sqlite_store_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "test_analyses.db")
    payload = {"case_id": "NCRP-2026-999999", "mode": "demo"}
    store.save_analysis("NCRP-2026-999999", payload)
    assert store.get_analysis("NCRP-2026-999999") == payload
    assert store.get_analysis("NCRP-2026-000000") is None
