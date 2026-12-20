"""
Background worker: continuously evaluates Asia / London / New York daily
profiles for every active watchlist symbol and dispatches BUY/SELL signals.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.instrument import Instrument
from app.services.daily_profile.daily_profile_engine import DailyProfileEngine
from app.services.market_data.catalog import DEFAULT_WATCHLIST
from app.services.notifications.notification_service import NotificationService
from app.schemas.notification import NotificationRuleConfig

logger = logging.getLogger("forex_ai.daily_profile_worker")


class DailyProfileMonitorWorker:
    """
    Polls active instruments (default XAUUSD / XAGUSD) every cycle,
    detects the 8 Asia–London–NY session behaviours, and pushes signals.
    """

    def __init__(self, check_interval_seconds: int = 60, timeframe: str = "15m"):
        self.check_interval_seconds = check_interval_seconds
        self.timeframe = timeframe
        self._is_running = False
        self._task: Optional[asyncio.Task] = None
        self._last_signal_keys: Set[str] = set()
        self._last_check_utc: Optional[datetime] = None
        self._total_signals_dispatched = 0

    async def start(self) -> None:
        if self._is_running:
            logger.warning("DailyProfileMonitorWorker is already running.")
            return
        self._is_running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info(
            "DailyProfileMonitorWorker started (%ss cycle, tf=%s).",
            self.check_interval_seconds,
            self.timeframe,
        )

    async def stop(self) -> None:
        self._is_running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("DailyProfileMonitorWorker stopped.")

    async def _run_loop(self) -> None:
        await asyncio.sleep(8)  # let ingestion warm up
        while self._is_running:
            try:
                await self.scan_once()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("DailyProfileMonitorWorker cycle error: %s", e, exc_info=True)
            try:
                await asyncio.sleep(self.check_interval_seconds)
            except asyncio.CancelledError:
                break

    async def scan_once(self) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        self._last_check_utc = now
        dispatched = []
        profiles_scanned = 0

        async with async_session_factory() as db:
            stmt = select(Instrument).where(Instrument.is_active == True)
            res = await db.execute(stmt)
            instruments = list(res.scalars().all())

            if not instruments:
                # Ensure default metals are seeded so monitoring never goes empty
                from app.services.market_data.catalog import CATALOG_BY_SYMBOL

                for sym in DEFAULT_WATCHLIST:
                    info = CATALOG_BY_SYMBOL.get(sym)
                    if not info:
                        continue
                    inst = Instrument(
                        symbol=sym,
                        base_asset=info["base_asset"],
                        quote_asset=info["quote_asset"],
                        pip_size=info["pip_size"],
                        is_active=True,
                    )
                    db.add(inst)
                    instruments.append(inst)
                await db.commit()
                for inst in instruments:
                    await db.refresh(inst)

            symbols = [i.symbol for i in instruments]
            engine = DailyProfileEngine(db)
            notif = NotificationService(db)
            # Whitelist = all currently active watchlist symbols (user can add more)
            cfg = NotificationRuleConfig(
                notify_on_signal=True,
                cooldown_minutes=30,
                symbols_whitelist=symbols,
            )

            for sym in symbols:
                try:
                    profile = await engine.get_daily_profile_for_symbol(
                        symbol=sym, timeframe=self.timeframe
                    )
                    profiles_scanned += 1
                except Exception as e:
                    logger.warning("Profile eval failed for %s: %s", sym, e)
                    continue

                signal = profile.signal
                if not signal or signal.action not in ("BUY", "SELL"):
                    continue

                day_key = now.strftime("%Y-%m-%d")
                signal_key = f"{sym}:{profile.profile_type.value}:{signal.action}:{day_key}"
                if signal_key in self._last_signal_keys:
                    continue

                alert = {
                    "symbol": sym,
                    "timeframe": self.timeframe,
                    "state": "VALID_SETUP",
                    "title": f"{signal.action}: {sym} — {profile.profile_title}",
                    "summary": profile.summary,
                    "trade_setup": {
                        "action": signal.action,
                        "grade": signal.grade,
                        "entry_price": signal.entry_price,
                        "stop_loss": signal.stop_loss,
                        "take_profit_1": signal.take_profit_1,
                        "take_profit_2": signal.take_profit_2,
                        "risk_reward": signal.risk_reward,
                        "confidence": signal.confidence,
                        "trigger_rule": signal.trigger_rule,
                        "invalidation": signal.invalidation,
                        "profile_type": profile.profile_type.value,
                        "profile_phase": profile.profile_phase.value,
                        "current_session": profile.current_session,
                    },
                }

                try:
                    result = await notif.evaluate_and_dispatch(alert, user_id=1, config=cfg)
                    if result:
                        self._last_signal_keys.add(signal_key)
                        self._total_signals_dispatched += 1
                        dispatched.append(
                            {
                                "symbol": sym,
                                "action": signal.action,
                                "profile": profile.profile_type.value,
                            }
                        )
                        logger.info(
                            "Dispatched daily-profile signal %s %s (%s)",
                            signal.action,
                            sym,
                            profile.profile_type.value,
                        )
                except Exception as e:
                    logger.error("Failed to dispatch signal for %s: %s", sym, e)

        # Cap in-memory dedup set
        if len(self._last_signal_keys) > 200:
            self._last_signal_keys = set(list(self._last_signal_keys)[-100:])

        return {
            "status": "OK",
            "timestamp": now.isoformat(),
            "profiles_scanned": profiles_scanned,
            "signals_dispatched": dispatched,
            "total_lifetime_dispatched": self._total_signals_dispatched,
        }

    @property
    def status(self) -> Dict[str, Any]:
        return {
            "is_running": self._is_running,
            "check_interval_seconds": self.check_interval_seconds,
            "timeframe": self.timeframe,
            "last_check_utc": self._last_check_utc.isoformat() if self._last_check_utc else None,
            "total_signals_dispatched": self._total_signals_dispatched,
            "tracked_signal_keys": len(self._last_signal_keys),
        }


_worker: Optional[DailyProfileMonitorWorker] = None


def get_daily_profile_worker() -> DailyProfileMonitorWorker:
    global _worker
    if _worker is None:
        _worker = DailyProfileMonitorWorker()
    return _worker
