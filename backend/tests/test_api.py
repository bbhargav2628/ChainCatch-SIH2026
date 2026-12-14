from fastapi.testclient import TestClient

from app import config, main, store


def test_health_status_and_demo_cases():
    client = TestClient(main.app)
    assert client.get("/").json()["status"] == "ok"
    assert client.get("/api/health").json()["status"] == "ok"
    status = client.get("/api/status").json()
    assert status["public_entity_registry"]["loaded"] is True
    assert len(client.get("/api/demo-cases").json()["cases"]) == 3


def test_analyze_demo_multi_asset_and_pdf_report(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "api_test.db")
    client = TestClient(main.app)

    r = client.get("/api/analyze", params={"wallet": "0x9f1edemo2suspectwallet0000000000000002", "mode": "demo"})
    assert r.status_code == 200
    data = r.json()
    assert "ETH" in data["summary"]["totals_by_asset"]
    assert "USDT" in data["summary"]["totals_by_asset"]

    pdf = client.get(f"/api/report/{data['case_id']}")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert len(pdf.content) > 1000

    assert client.get("/api/report/NCRP-2026-DOESNOTEXIST").status_code == 404


def test_live_rate_limit(monkeypatch):
    main._LIVE_RATE_BUCKETS.clear()
    monkeypatch.setattr(config, "LIVE_RATE_LIMIT_PER_MIN", 2)
    client = TestClient(main.app)

    # First two hit validation (missing chain -> 400), third hits rate limit (429)
    assert client.get("/api/analyze", params={"wallet": "0x1111", "mode": "live"}).status_code == 400
    assert client.get("/api/analyze", params={"wallet": "0x1111", "mode": "live"}).status_code == 400
    r3 = client.get("/api/analyze", params={"wallet": "0x1111", "mode": "live"})
    assert r3.status_code == 429
    assert r3.json()["detail"]["code"] == "rate_limited"
