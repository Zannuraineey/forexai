from typing import Any, Dict, List
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.instrument import Instrument
from app.schemas.rbp import RBPAnalysisResponse
from app.services.market_data.catalog import DEFAULT_WATCHLIST
from app.services.rbp.rbp_engine import RBPEngine
from app.services.rbp.rbp_monitor_worker import get_rbp_worker

router = APIRouter(prefix="/rbp", tags=["RBP (Rejected Breakout & Pullback)"])


@router.get("/monitor/status")
async def get_rbp_monitor_status() -> Dict[str, Any]:
    """Returns live status of the RBP FCM + Telegram monitor worker."""
    return get_rbp_worker().status


@router.post("/monitor/scan")
async def trigger_rbp_monitor_scan() -> Dict[str, Any]:
    """Triggers an immediate RBP scan across all added/active instruments."""
    return await get_rbp_worker().scan_once()


@router.get("/{symbol}", response_model=RBPAnalysisResponse)
async def get_rbp_for_symbol(
    symbol: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Evaluates RBP (Rejected Breakout & Pullback) setups for a symbol:
      - WRW (Weekly Rejected Weekly) + 1D BO
      - DRD (Daily Rejected Daily) + 4H BO or 2H BO
      - 4R4 (4H Rejected 4H) + 1H BO or 15m BO
    against MSNR Key Levels: QM, V_SHAPE, A_SHAPE, RBS, SBR.
    """
    engine = RBPEngine(db)
    return await engine.analyze_symbol(symbol=symbol.upper())


@router.get("", response_model=List[RBPAnalysisResponse])
async def get_rbp_watchlist(
    db: AsyncSession = Depends(get_db),
):
    """Returns RBP analysis for all active watchlist instruments."""
    stmt = select(Instrument).where(Instrument.is_active == True)
    res = await db.execute(stmt)
    active = res.scalars().all()
    symbols = [inst.symbol for inst in active] if active else list(DEFAULT_WATCHLIST)

    engine = RBPEngine(db)
    return [await engine.analyze_symbol(sym) for sym in symbols]
