"""
LIVE MODE settings, loaded from backend/.env (see .env.example).
None of these values are ever sent to the React frontend.
"""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass  # python-dotenv not installed — fall back to real environment variables only


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


ETHERSCAN_API_KEY = os.getenv("ETHERSCAN_API_KEY", "").strip()
TRONSCAN_API_KEY = os.getenv("TRONSCAN_API_KEY", "").strip()

MAX_HOPS = _int_env("MAX_HOPS", 4)
MAX_WALLETS = _int_env("MAX_WALLETS", 100)
MAX_TRANSACTIONS_PER_WALLET = _int_env("MAX_TRANSACTIONS_PER_WALLET", 100)
CACHE_TTL_SECONDS = _int_env("CACHE_TTL_SECONDS", 300)
REQUEST_TIMEOUT_SECONDS = _int_env("REQUEST_TIMEOUT_SECONDS", 10)
MIN_NATIVE_AMOUNT = _float_env("MIN_NATIVE_AMOUNT", 0.001)
MIN_TOKEN_AMOUNT = _float_env("MIN_TOKEN_AMOUNT", 1.0)
LIVE_RATE_LIMIT_PER_MIN = _int_env("LIVE_RATE_LIMIT_PER_MIN", 20)

_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "https://chain-catch-sih-2026.vercel.app,http://127.0.0.1:8080,http://localhost:8080,null",
).strip()
ALLOWED_ORIGINS = ["*"] if _raw_origins == "*" else [o.strip() for o in _raw_origins.split(",") if o.strip()]
