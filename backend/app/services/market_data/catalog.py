from typing import List, Dict, Any, Optional

# ---------------------------------------------------------------------------
# DERIV INSTRUMENT CATALOG
# ---------------------------------------------------------------------------
# Default watchlist: XAUUSD (Gold) and XAGUSD (Silver) only.
# All other instruments are available for the user to add via the app.
# ---------------------------------------------------------------------------

DERIV_CATALOG: List[Dict[str, Any]] = [

    # --- METALS (default watchlist) ---
    {
        "symbol": "XAUUSD",
        "deriv_symbol": "frxXAUUSD",
        "display_name": "Gold / USD",
        "market": "commodities",
        "submarket": "metals",
        "base_asset": "XAU",
        "quote_asset": "USD",
        "pip_size": 0.01,
        "default_active": True,   # ← watchlist default
    },
    {
        "symbol": "XAGUSD",
        "deriv_symbol": "frxXAGUSD",
        "display_name": "Silver / USD",
        "market": "commodities",
        "submarket": "metals",
        "base_asset": "XAG",
        "quote_asset": "USD",
        "pip_size": 0.0001,
        "default_active": True,   # ← watchlist default
    },
    {
        "symbol": "XPTUSD",
        "deriv_symbol": "frxXPTUSD",
        "display_name": "Platinum / USD",
        "market": "commodities",
        "submarket": "metals",
        "base_asset": "XPT",
        "quote_asset": "USD",
        "pip_size": 0.01,
        "default_active": False,
    },
    {
        "symbol": "XPDUSD",
        "deriv_symbol": "frxXPDUSD",
        "display_name": "Palladium / USD",
        "market": "commodities",
        "submarket": "metals",
        "base_asset": "XPD",
        "quote_asset": "USD",
        "pip_size": 0.01,
        "default_active": False,
    },

    # --- FOREX: MAJOR PAIRS ---
    {"symbol": "EURUSD", "deriv_symbol": "frxEURUSD", "display_name": "EUR / USD", "market": "forex", "submarket": "major_pairs", "base_asset": "EUR", "quote_asset": "USD", "pip_size": 0.0001, "default_active": False},
    {"symbol": "GBPUSD", "deriv_symbol": "frxGBPUSD", "display_name": "GBP / USD", "market": "forex", "submarket": "major_pairs", "base_asset": "GBP", "quote_asset": "USD", "pip_size": 0.0001, "default_active": False},
    {"symbol": "USDJPY", "deriv_symbol": "frxUSDJPY", "display_name": "USD / JPY", "market": "forex", "submarket": "major_pairs", "base_asset": "USD", "quote_asset": "JPY", "pip_size": 0.01,   "default_active": False},
    {"symbol": "AUDUSD", "deriv_symbol": "frxAUDUSD", "display_name": "AUD / USD", "market": "forex", "submarket": "major_pairs", "base_asset": "AUD", "quote_asset": "USD", "pip_size": 0.0001, "default_active": False},
    {"symbol": "USDCHF", "deriv_symbol": "frxUSDCHF", "display_name": "USD / CHF", "market": "forex", "submarket": "major_pairs", "base_asset": "USD", "quote_asset": "CHF", "pip_size": 0.0001, "default_active": False},
    {"symbol": "USDCAD", "deriv_symbol": "frxUSDCAD", "display_name": "USD / CAD", "market": "forex", "submarket": "major_pairs", "base_asset": "USD", "quote_asset": "CAD", "pip_size": 0.0001, "default_active": False},
    {"symbol": "AUDJPY", "deriv_symbol": "frxAUDJPY", "display_name": "AUD / JPY", "market": "forex", "submarket": "major_pairs", "base_asset": "AUD", "quote_asset": "JPY", "pip_size": 0.01,   "default_active": False},
    {"symbol": "EURJPY", "deriv_symbol": "frxEURJPY", "display_name": "EUR / JPY", "market": "forex", "submarket": "major_pairs", "base_asset": "EUR", "quote_asset": "JPY", "pip_size": 0.01,   "default_active": False},
    {"symbol": "GBPJPY", "deriv_symbol": "frxGBPJPY", "display_name": "GBP / JPY", "market": "forex", "submarket": "major_pairs", "base_asset": "GBP", "quote_asset": "JPY", "pip_size": 0.01,   "default_active": False},

    # --- VOLATILITY (RANDOM) INDICES — 2-second ticks ---
    {"symbol": "R_10",   "deriv_symbol": "R_10",   "display_name": "Volatility 10 Index",       "market": "synthetic_index", "submarket": "volatility", "base_asset": "VOL",   "quote_asset": "USD", "pip_size": 0.001,  "default_active": False},
    {"symbol": "R_25",   "deriv_symbol": "R_25",   "display_name": "Volatility 25 Index",       "market": "synthetic_index", "submarket": "volatility", "base_asset": "VOL",   "quote_asset": "USD", "pip_size": 0.001,  "default_active": False},
    {"symbol": "R_50",   "deriv_symbol": "R_50",   "display_name": "Volatility 50 Index",       "market": "synthetic_index", "submarket": "volatility", "base_asset": "VOL",   "quote_asset": "USD", "pip_size": 0.0001, "default_active": False},
    {"symbol": "R_75",   "deriv_symbol": "R_75",   "display_name": "Volatility 75 Index",       "market": "synthetic_index", "submarket": "volatility", "base_asset": "VOL",   "quote_asset": "USD", "pip_size": 0.0001, "default_active": False},
    {"symbol": "R_100",  "deriv_symbol": "R_100",  "display_name": "Volatility 100 Index",      "market": "synthetic_index", "submarket": "volatility", "base_asset": "VOL",   "quote_asset": "USD", "pip_size": 0.01,   "default_active": False},

    # --- VOLATILITY (1-SECOND) INDICES ---
    {"symbol": "1HZ10V",  "deriv_symbol": "1HZ10V",  "display_name": "Volatility 10 (1s) Index",  "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.01,  "default_active": False},
    {"symbol": "1HZ15V",  "deriv_symbol": "1HZ15V",  "display_name": "Volatility 15 (1s) Index",  "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.001, "default_active": False},
    {"symbol": "1HZ25V",  "deriv_symbol": "1HZ25V",  "display_name": "Volatility 25 (1s) Index",  "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.01,  "default_active": False},
    {"symbol": "1HZ30V",  "deriv_symbol": "1HZ30V",  "display_name": "Volatility 30 (1s) Index",  "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.001, "default_active": False},
    {"symbol": "1HZ50V",  "deriv_symbol": "1HZ50V",  "display_name": "Volatility 50 (1s) Index",  "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.01,  "default_active": False},
    {"symbol": "1HZ75V",  "deriv_symbol": "1HZ75V",  "display_name": "Volatility 75 (1s) Index",  "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.01,  "default_active": False},
    {"symbol": "1HZ90V",  "deriv_symbol": "1HZ90V",  "display_name": "Volatility 90 (1s) Index",  "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.001, "default_active": False},
    {"symbol": "1HZ100V", "deriv_symbol": "1HZ100V", "display_name": "Volatility 100 (1s) Index", "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.01,  "default_active": False},
    {"symbol": "1HZ150V", "deriv_symbol": "1HZ150V", "display_name": "Volatility 150 (1s) Index", "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.01,  "default_active": False},
    {"symbol": "1HZ250V", "deriv_symbol": "1HZ250V", "display_name": "Volatility 250 (1s) Index", "market": "synthetic_index", "submarket": "volatility_1s", "base_asset": "VOL1S", "quote_asset": "USD", "pip_size": 0.01,  "default_active": False},

    # --- JUMP INDICES ---
    {"symbol": "JD10",  "deriv_symbol": "JD10",  "display_name": "Jump 10 Index",  "market": "synthetic_index", "submarket": "jump", "base_asset": "JUMP", "quote_asset": "USD", "pip_size": 0.01, "default_active": False},
    {"symbol": "JD25",  "deriv_symbol": "JD25",  "display_name": "Jump 25 Index",  "market": "synthetic_index", "submarket": "jump", "base_asset": "JUMP", "quote_asset": "USD", "pip_size": 0.01, "default_active": False},
    {"symbol": "JD50",  "deriv_symbol": "JD50",  "display_name": "Jump 50 Index",  "market": "synthetic_index", "submarket": "jump", "base_asset": "JUMP", "quote_asset": "USD", "pip_size": 0.01, "default_active": False},
    {"symbol": "JD75",  "deriv_symbol": "JD75",  "display_name": "Jump 75 Index",  "market": "synthetic_index", "submarket": "jump", "base_asset": "JUMP", "quote_asset": "USD", "pip_size": 0.01, "default_active": False},
    {"symbol": "JD100", "deriv_symbol": "JD100", "display_name": "Jump 100 Index", "market": "synthetic_index", "submarket": "jump", "base_asset": "JUMP", "quote_asset": "USD", "pip_size": 0.01, "default_active": False},

    # --- STEP INDICES (5 instruments — was missing stpRNG2–5) ---
    {"symbol": "STPRNG",  "deriv_symbol": "stpRNG",  "display_name": "Step Index 100", "market": "synthetic_index", "submarket": "step", "base_asset": "STEP", "quote_asset": "USD", "pip_size": 0.1,  "default_active": False},
    {"symbol": "STPRNG2", "deriv_symbol": "stpRNG2", "display_name": "Step Index 200", "market": "synthetic_index", "submarket": "step", "base_asset": "STEP", "quote_asset": "USD", "pip_size": 0.1,  "default_active": False},
    {"symbol": "STPRNG3", "deriv_symbol": "stpRNG3", "display_name": "Step Index 300", "market": "synthetic_index", "submarket": "step", "base_asset": "STEP", "quote_asset": "USD", "pip_size": 0.1,  "default_active": False},
    {"symbol": "STPRNG4", "deriv_symbol": "stpRNG4", "display_name": "Step Index 400", "market": "synthetic_index", "submarket": "step", "base_asset": "STEP", "quote_asset": "USD", "pip_size": 0.1,  "default_active": False},
    {"symbol": "STPRNG5", "deriv_symbol": "stpRNG5", "display_name": "Step Index 500", "market": "synthetic_index", "submarket": "step", "base_asset": "STEP", "quote_asset": "USD", "pip_size": 0.1,  "default_active": False},

    # --- CRYPTOCURRENCY ---
    {"symbol": "BTCUSD", "deriv_symbol": "cryBTCUSD", "display_name": "Bitcoin / USD",  "market": "cryptocurrency", "submarket": "crypto", "base_asset": "BTC", "quote_asset": "USD", "pip_size": 0.01, "default_active": False},
    {"symbol": "ETHUSD", "deriv_symbol": "cryETHUSD", "display_name": "Ethereum / USD", "market": "cryptocurrency", "submarket": "crypto", "base_asset": "ETH", "quote_asset": "USD", "pip_size": 0.01, "default_active": False},
]

CATALOG_BY_SYMBOL: Dict[str, Dict[str, Any]] = {item["symbol"]: item for item in DERIV_CATALOG}
DERIV_TO_STANDARD_MAP: Dict[str, str] = {item["deriv_symbol"]: item["symbol"] for item in DERIV_CATALOG}
STANDARD_TO_DERIV_MAP: Dict[str, str] = {item["symbol"]: item["deriv_symbol"] for item in DERIV_CATALOG}

# Symbols that are active by default (the watchlist seed)
DEFAULT_WATCHLIST: List[str] = [
    item["symbol"] for item in DERIV_CATALOG if item.get("default_active")
]
