"""
Background worker: monitors ALL active/added instruments for RBP
(Rejected Breakout & Pullback) setups and dispatches FCM + Telegram Bot alerts:
  1. When an HTF Key Level (QM, V_SHAPE, A_SHAPE, RBS, SBR) is REJECTED (WRW / DRD / 4R4)
  2. When a Breakout (BO) forms, reminding the user which model (WRW, DRD, or 4R4) formed it.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.instrument import Instrument
from app.services.market_data.catalog import CATALOG_BY_SYMBOL, DEFAULT_WATCHLIST
from app.services.notifications.notification_service import NotificationService
from app.services.notifications.telegram_service import TelegramNotifier
from app.services.rbp.rbp_engine import RBPEngine

logger = logging.getLogger("forex_ai.rbp_monitor")


class RBPMonitorWorker:
    def __init__(self, check_interval_seconds: int = 60):
        self.check_interval_seconds = check_interval_seconds
        self._is_running = False
        self._task: Optional[asyncio.Task] = None
        self._sent_keys: Set[str] = set()
        self._last_check_utc: Optional[datetime] = None
        self._total_alerts_dispatched = 0

    async def start(self) -> None:
        if self._is_running:
            return
        self._is_running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("RBPMonitorWorker started (%ss cycle).", self.check_interval_seconds)

    async def stop(self) -> None:
        self._is_running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("RBPMonitorWorker stopped.")

    async def _run_loop(self) -> None:
        await asyncio.sleep(10)
        while self._is_running:
            try:
                await self.scan_once()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("RBPMonitorWorker cycle error: %s", e, exc_info=True)
            try:
                await asyncio.sleep(self.check_interval_seconds)
            except asyncio.CancelledError:
                break

    async def scan_once(self) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        self._last_check_utc = now
        dispatched = []
        symbols_scanned = 0

        async with async_session_factory() as db:
            stmt = select(Instrument).where(Instrument.rbp_active == True)
            res = await db.execute(stmt)
            instruments = list(res.scalars().all())

            if not instruments:
                for sym in DEFAULT_WATCHLIST:
                    info = CATALOG_BY_SYMBOL.get(sym)
                    if not info:
                        continue
                    existing_res = await db.execute(select(Instrument).where(Instrument.symbol == sym))
                    inst = existing_res.scalar_one_or_none()
                    if inst is None:
                        inst = Instrument(
                            symbol=sym,
                            base_asset=info["base_asset"],
                            quote_asset=info["quote_asset"],
                            pip_size=info["pip_size"],
                            is_active=True,
                            rbp_active=True,
                        )
                        db.add(inst)
                    else:
                        inst.rbp_active = True
                    instruments.append(inst)
                await db.commit()

            rbp_engine = RBPEngine(db)
            notif_svc = NotificationService(db)

            for inst in instruments:
                sym = inst.symbol
                symbols_scanned += 1
                try:
                    analysis = await rbp_engine.analyze_symbol(sym)
                except Exception as e:
                    logger.warning("RBP scan failed for %s: %s", sym, e)
                    continue

                for v in analysis.variants:
                    # Stage 1: Key Level Rejected (after candle rejection, not unconfirmed)
                    if v.rejection_detected and v.rejected_key_level and v.rejection_direction:
                        rej_key = (
                            f"REJ:{sym}:{v.variant.value}:{v.rejection_direction}:"
                            f"{v.rejected_key_level.level_type.value}:{round(v.rejected_key_level.price, 2)}"
                        )
                        if rej_key not in self._sent_keys:
                            rec = await notif_svc.dispatch_rbp_alert(
                                symbol=sym,
                                stage="KEY_LEVEL_REJECTED",
                                variant=v.variant.value,
                                direction=v.rejection_direction,
                                key_level_type=v.rejected_key_level.level_type.value,
                                key_level_price=v.rejected_key_level.price,
                                ltf_bo_options=v.ltf_bo_options,
                            )
                            self._sent_keys.add(rej_key)
                            if rec:
                                self._total_alerts_dispatched += 1
                                dispatched.append(
                                    {
                                        "symbol": sym,
                                        "stage": "KEY_LEVEL_REJECTED",
                                        "variant": v.variant.value,
                                    }
                                )

                    # Stage 2: BO Formed -> Remind user which model (WRW / DRD / 4R4) formed BO
                    if v.confirmed_bo and v.confirmed_bo.confirmed and v.rejected_key_level:
                        bo_tf = f"{v.confirmed_bo.timeframe.upper()} BO"
                        bo_key = (
                            f"BO:{sym}:{v.variant.value}:{bo_tf}:"
                            f"{v.rejection_direction}:{round(v.confirmed_bo.bo_level or 0, 2)}"
                        )
                        if bo_key not in self._sent_keys:
                            rec = await notif_svc.dispatch_rbp_alert(
                                symbol=sym,
                                stage="BO_FORMED",
                                variant=v.variant.value,
                                direction=v.rejection_direction or "BULLISH",
                                key_level_type=v.rejected_key_level.level_type.value,
                                key_level_price=v.rejected_key_level.price,
                                bo_timeframe=bo_tf,
                                bo_level=v.confirmed_bo.bo_level,
                            )
                            self._sent_keys.add(bo_key)
                            if rec:
                                self._total_alerts_dispatched += 1
                                dispatched.append(
                                    {
                                        "symbol": sym,
                                        "stage": "BO_FORMED",
                                        "variant": v.variant.value,
                                        "bo_timeframe": bo_tf,
                                    }
                                )

        if len(self._sent_keys) > 1000:
            self._sent_keys.clear()

        return {
            "symbols_scanned": symbols_scanned,
            "dispatched_count": len(dispatched),
            "dispatched": dispatched,
            "checked_at_utc": now.isoformat(),
        }

    @property
    def status(self) -> Dict[str, Any]:
        return {
            "is_running": self._is_running,
            "check_interval_seconds": self.check_interval_seconds,
            "last_check_utc": self._last_check_utc.isoformat() if self._last_check_utc else None,
            "total_alerts_dispatched": self._total_alerts_dispatched,
            "telegram_configured": TelegramNotifier.is_configured(),
        }


_rbp_worker: Optional[RBPMonitorWorker] = None


def get_rbp_worker() -> RBPMonitorWorker:
    global _rbp_worker
    if _rbp_worker is None:
        _rbp_worker = RBPMonitorWorker()
    return _rbp_worker
