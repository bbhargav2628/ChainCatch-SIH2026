# ChainCatch: SIH 2026 Prototype

<div align="center">
  <a href="https://chain-catch-sih-2026.vercel.app">
    <img src="https://img.shields.io/badge/🔴_LIVE_DEMO-Click_Here-blue?style=for-the-badge" alt="Live Demo" />
  </a>
  <p><i>Team CryptoKnights | Smart India Hackathon 2026 · Problem Statement 26183 (Ministry of Home Affairs)</i></p>
</div>

**Problem Statement 26183 (Blockchain & Cybersecurity):** Investigators handling crypto-fraud complaints need an accessible way to trace illicit fund flows across hops and chains, detect coordinated wallet clusters, and identify likely Virtual Asset Service Provider (VASP) / exchange off-ramps for lawful follow-up.

ChainCatch solves this with an **offline-first DEMO MODE** (zero setup, deterministic traces) and an optional **LIVE MODE** powered by Etherscan API V2 and TRONSCAN.

## Live Deployment

- **Frontend (web app):** hosted on Vercel — **[Open the live web application](https://chain-catch-sih-2026.vercel.app)**
- **Backend (API):** hosted on Render (`https://chaincatch-backend.onrender.com`)

> **Note on Render Free Tier:** The backend spins down after inactivity; the very first API call may take ~30–60 seconds to wake the instance. Subsequent requests are fast.

---

## Local Project Structure

```text
ChainCatch-SIH2026-main/
  .github/workflows/
    ci.yml                 GitHub Actions CI (runs pytest on main)
  backend/
    requirements.txt
    .env.example           copy to .env and fill in your keys
    .gitignore
    app/
      main.py              FastAPI routes (analyze / demo-cases / status / report)
      engine.py            tracing layout, VASP/entity matching, explainable risk scoring
      dataset.py           3 pre-indexed demo cases, synthetic VASP registry, & public attribution registry
      store.py             SQLite persistence for generated case reports (cache/analyses.db)
      report.py            PDF investigation report generator (ReportLab)
      config.py            LIVE MODE, rate-limit, and CORS settings (.env loader)
      cache.py             TTL file cache for live lookups
      live_tracing.py      bounded, value-prioritized bidirectional tracing over REAL transactions
      blockchain/
        base.py            shared exceptions, address validation, NormalizedTx
        etherscan.py       Etherscan API V2 adapter (Ethereum)
        tronscan.py        TRONSCAN adapter (TRON)
    tests/
      test_api.py
      test_engine_and_store.py
      test_adapters_and_live.py
  frontend/
    index.html             the entire UI (React, vendored locally — no CDN, no build step)
    vendor/                react.js, react-dom.js, babel.js (bundled, offline)
```

## 1. Run the backend locally

```bash
cd backend
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

Keep this terminal running. To confirm the server is up, open http://127.0.0.1:8000/api/health. You should see `{"status":"ok","mode":"DEMO"}`.

## 2. Run the frontend locally

Open a second terminal and run:

```bash
cd frontend
python3 -m http.server 8080
```

Then open **http://127.0.0.1:8080/index.html** in your browser.

The frontend is a single static HTML file, with React and Babel vendored locally in `vendor/`. In most browsers you can also just double-click `index.html`. The `http.server` step is the safer route, since some browsers block `fetch()` calls from a `file://` page.

## 3. Try the demo (DEMO MODE: always works, no setup)

- Click one of the 3 demo case cards, **or** type any wallet address and click **ANALYZE WALLET**. Unknown addresses get a deterministic synthetic trace: the same input always produces the same result, and no network is needed.
- Explore the transaction graph: scroll to zoom, drag to pan, filter by asset or minimum amount, highlight nodes by address/label, export the graph as SVG, and click nodes or edges for details.
- Expand the risk score to see the weighted signal breakdown.
- Click **GENERATE INVESTIGATION REPORT** to download a PDF (persisted in SQLite so report links survive server restarts).

### Sample wallets

| Case | Wallet | Flow |
|---|---|---|
| 1 | `0x7a3fdemo1suspectwallet0000000000000001` | ETH multi-hop -> VASP-IND-04 |
| 2 | `0x9f1edemo2suspectwallet0000000000000002` | ETH -> Bridge -> TRON -> VASP-IND-07 |
| 3 | `0x5c6edemo3suspectwallet0000000000000003` | High-risk 4-wallet cluster -> VASP-IND-11 |

Any other string (for example `0xdeadbeef1234`) produces a synthetic deterministic trace.

## 4. Set up LIVE MODE (optional: real Etherscan / TRONSCAN data)

```bash
cd backend
cp .env.example .env
```

Edit `.env`:

```
ETHERSCAN_API_KEY=your_key_here
TRONSCAN_API_KEY=                # optional — TRONSCAN works keyless at a lower rate limit
MAX_HOPS=4
MAX_WALLETS=100
MAX_TRANSACTIONS_PER_WALLET=100
CACHE_TTL_SECONDS=300
REQUEST_TIMEOUT_SECONDS=10
MIN_NATIVE_AMOUNT=0.001
MIN_TOKEN_AMOUNT=1.0
LIVE_RATE_LIMIT_PER_MIN=20
ALLOWED_ORIGINS=https://chain-catch-sih-2026.vercel.app,http://127.0.0.1:8080,http://localhost:8080,null
```

**Getting an Etherscan API key**

1. Sign up at https://etherscan.io/register
2. Create a key at https://etherscan.io/apidashboard
3. That one key works across Etherscan's unified **API V2**, the endpoint this project calls: `https://api.etherscan.io/v2/api?chainid=1&...`. The old per-chain V1 endpoints (`api.etherscan.io/api` with no `chainid`) were deprecated on 15 Aug 2025, and this adapter already targets the current V2 format.

**Getting a TRONSCAN key (optional)**

See https://docs.tronscan.org/. You don't need a key to try LIVE MODE on TRON; having one just raises the rate limit.

After editing `.env`, restart the backend with `uvicorn app.main:app --port 8000`.

In the UI, click the **LIVE** toggle in the top bar, pick a chain (`Ethereum` or `TRON`), choose a trace direction (`Outgoing`, `Incoming`, or `Both`), optionally set an incident start date, paste a real wallet address, and click **ANALYZE WALLET**. The **Blockchain API Status** panel shows key status and loaded registries before you run anything.

If a live call fails for any reason (no key, rate limit, timeout, invalid address, or no transactions), you'll see a **LIVE DATA UNAVAILABLE** banner with the reason and a **Switch to Demo Case** button. The app never crashes, and DEMO MODE is always one click away.

## 5. Running Tests

```bash
cd backend
pip install -r requirements.txt pytest
python -m pytest -v
```

All external Etherscan and TRONSCAN HTTP calls are mocked in `backend/tests/`, so the suite runs completely offline. GitHub Actions CI runs `python -m pytest -v` on every push and pull request to `main`.

## Notes

- **Dataset separation & VASP extensibility:** All DEMO MODE addresses, transaction hashes, and `VASP_REGISTRY` entries are **synthetic** and labelled *"Demo VASP Intelligence Dataset"*. LIVE MODE checks a separate `PUBLIC_ENTITY_REGISTRY` in `dataset.py` (containing known Ethereum and TRON exchange hot wallets, cross-chain bridges, and DEX/mixer contracts). Additional FIU-IND or threat-intelligence address lists can be plugged directly into `PUBLIC_ENTITY_REGISTRY` using the same `{vasp_id, name, chain, category, classification}` schema.
- **Explainable risk scoring:** Risk scoring in both modes is a transparent weighted sum over 7 explainable signals, never a random number. See `engine.py::score_risk` and `dataset.py::RISK_WEIGHTS` for DEMO, and `live_tracing.py::_derive_signals` for LIVE.
- **Live tracing guardrails:** LIVE MODE tracing is bounded (`MAX_HOPS`, `MAX_WALLETS`, `MAX_TRANSACTIONS_PER_WALLET`), filters dust spam (`MIN_NATIVE_AMOUNT`, `MIN_TOKEN_AMOUNT`), prioritizes larger-value flows, caches responses (`CACHE_TTL_SECONDS`), and applies per-IP rate limiting (`LIVE_RATE_LIMIT_PER_MIN`).
