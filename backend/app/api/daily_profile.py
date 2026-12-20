from typing import List, Dict, Any
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.models.instrument import Instrument
from app.schemas.daily_profile import DailyProfileResponse
from app.services.daily_profile.daily_profile_engine import DailyProfileEngine
from app.services.daily_profile.profile_monitor_worker import get_daily_profile_worker
from app.services.market_data.catalog import DEFAULT_WATCHLIST

router = APIRouter(prefix="/profiles", tags=["Daily Session Profiles (Asia-London-NY)"])

@router.get("/daily/{symbol}", response_model=DailyProfileResponse)
async def get_daily_profile_for_symbol(
    symbol: str,
    timeframe: str = Query("15m", description="Intraday timeframe to evaluate daily profile"),
    db: AsyncSession = Depends(get_db),
):
    """
    Evaluates the ICT/SMC Daily Session Profile for a symbol across Asia, London, and New York.
    Detects the 8 session behaviours from the daily profile playbook:
    1. NY Reversal Bearish
    2–3. NY Manipulation Bearish
    4–5. NY Manipulation Bullish
    6. NY Reversal Bullish
    7. London Manipulation → NY Continuation Bullish
    8. London Manipulation → NY Continuation Bearish
    """
    engine = DailyProfileEngine(db)
    return await engine.get_daily_profile_for_symbol(symbol=symbol.upper(), timeframe=timeframe)

@router.get("/daily", response_model=List[DailyProfileResponse])
async def get_active_watchlist_profiles(
    timeframe: str = Query("15m", description="Intraday timeframe"),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns daily session profiles for all active watchlist instruments (default: XAUUSD, XAGUSD).
    """
    stmt = select(Instrument).where(Instrument.is_active == True)
    res = await db.execute(stmt)
    active_instruments = res.scalars().all()

    symbols = [inst.symbol for inst in active_instruments] if active_instruments else list(DEFAULT_WATCHLIST)
    engine = DailyProfileEngine(db)

    results = []
    for sym in symbols:
        p = await engine.get_daily_profile_for_symbol(symbol=sym, timeframe=timeframe)
        results.append(p)
    return results


@router.get("/monitor/status")
async def get_profile_monitor_status() -> Dict[str, Any]:
    """Health / status of the background daily-profile signal monitor."""
    return get_daily_profile_worker().status


@router.post("/monitor/scan")
async def trigger_profile_monitor_scan() -> Dict[str, Any]:
    """Manually run one watchlist profile scan + signal dispatch cycle."""
    return await get_daily_profile_worker().scan_once()
