import asyncio
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.instrument import Instrument
from app.schemas.rbp import RBPAnalysisResponse
from app.services.market_data.catalog import CATALOG_BY_SYMBOL, DEFAULT_WATCHLIST, DERIV_CATALOG
from app.services.rbp.rbp_engine import RBPEngine
from app.services.rbp.rbp_monitor_worker import get_rbp_worker

router = APIRouter(prefix="/rbp", tags=["RBP (Rejected Breakout & Pullback)"])


@router.get("/monitor/status")
async def get_rbp_monitor_status() -> Dict[str, Any]:
    """Returns live status of the RBP FCM + Telegram monitor worker."""
    return get_rbp_worker().status


@router.post("/monitor/scan")
async def trigger_rbp_monitor_scan() -> Dict[str, Any]:
    """Triggers an immediate RBP scan across all added/active RBP instruments."""
    return await get_rbp_worker().scan_once()


@router.get("/instruments")
async def list_rbp_instruments(
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Lists instruments enabled specifically for the RBP screen & monitor."""
    stmt = select(Instrument).where(Instrument.rbp_active == True).order_by(Instrument.symbol)
    res = await db.execute(stmt)
    items = list(res.scalars().all())
    if not items:
        return [{"symbol": sym, "rbp_active": True} for sym in DEFAULT_WATCHLIST]
    return [
        {
            "id": inst.id,
            "symbol": inst.symbol,
            "base_asset": inst.base_asset,
            "quote_asset": inst.quote_asset,
            "pip_size": float(inst.pip_size),
            "rbp_active": inst.rbp_active,
        }
        for inst in items
    ]


@router.get("/catalog")
async def get_rbp_catalog(
    category: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Returns the instrument catalog with activation status reflecting rbp_active
    (independent from the Markets screen watchlist).
    """
    stmt = select(Instrument)
    res = await db.execute(stmt)
    db_instruments = {inst.symbol: inst for inst in res.scalars().all()}

    catalog_items = []
    for item in DERIV_CATALOG:
        if category and item["market"] != category and item["submarket"] != category:
            continue
        sym = item["symbol"]
        db_inst = db_instruments.get(sym)
        is_rbp_active = db_inst.rbp_active if db_inst else item.get("default_active", False)
        catalog_items.append({
            **item,
            "is_active": is_rbp_active,
            "is_configured": db_inst is not None,
        })

    return {
        "total_instruments": len(catalog_items),
        "items": catalog_items,
    }


@router.post("/instruments/{symbol}/toggle")
async def toggle_rbp_instrument(
    symbol: str,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Toggles an instrument for RBP monitoring independently of the Markets watchlist.
    """
    sym = symbol.upper()
    res = await db.execute(select(Instrument).where(Instrument.symbol == sym))
    inst = res.scalar_one_or_none()

    if inst:
        inst.rbp_active = not inst.rbp_active
        await db.commit()
        await db.refresh(inst)
        if inst.rbp_active:
            asyncio.create_task(get_rbp_worker().scan_once())
        return {"symbol": inst.symbol, "rbp_active": inst.rbp_active, "is_active": inst.rbp_active}

    info = CATALOG_BY_SYMBOL.get(sym)
    if not info:
        raise HTTPException(status_code=404, detail=f"Instrument '{sym}' not found in catalog.")

    inst = Instrument(
        symbol=sym,
        base_asset=info["base_asset"],
        quote_asset=info["quote_asset"],
        pip_size=info["pip_size"],
        is_active=False,
        rbp_active=True,
    )
    db.add(inst)
    await db.commit()
    await db.refresh(inst)
    asyncio.create_task(get_rbp_worker().scan_once())
    return {"symbol": inst.symbol, "rbp_active": inst.rbp_active, "is_active": inst.rbp_active}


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
    """Returns RBP analysis for all active RBP instruments."""
    stmt = select(Instrument).where(Instrument.rbp_active == True)
    res = await db.execute(stmt)
    active = res.scalars().all()
    symbols = [inst.symbol for inst in active] if active else list(DEFAULT_WATCHLIST)

    engine = RBPEngine(db)
    return [await engine.analyze_symbol(sym) for sym in symbols]
