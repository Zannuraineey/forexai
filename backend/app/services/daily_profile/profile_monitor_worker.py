"""
Background worker: continuously evaluates Asia / London / New York daily
profiles for every active watchlist symbol and dispatches BUY/SELL signals.
"""
from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from zoneinfo import ZoneInfo

from sqlalchemy import select

NY_TZ = ZoneInfo("America/New_York")

from app.core.database import async_session_factory
from app.models.instrument import Instrument
from app.schemas.daily_profile import ProfilePhase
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
        self._last_alarm_keys: Set[str] = set()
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

            # Check session-open / Judas Swing alarms in America/New_York time
            await self._maybe_dispatch_session_alarm(now, symbols, notif)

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
                day_key = now.strftime("%Y-%m-%d")

                # Stage 1: Notify as soon as a Judas False Move / Sweep forms (before MSS + FVG/OB entry)
                if profile.profile_phase == ProfilePhase.MANIPULATION and (not signal or signal.action not in ("BUY", "SELL")):
                    fm_key = f"FM:{sym}:{profile.profile_type.value}:{day_key}"
                    if fm_key not in self._last_signal_keys:
                        sweep_p = (
                            profile.judas_low
                            if "BULLISH" in profile.profile_type.value
                            else profile.judas_high
                        )
                        try:
                            fm_res = await notif.dispatch_judas_false_move_alert(
                                symbol=sym,
                                profile_type=profile.profile_type.value,
                                profile_title=profile.profile_title,
                                summary=profile.summary,
                                current_session=profile.current_session,
                                midnight_open=profile.midnight_open,
                                sweep_price=sweep_p,
                            )
                            if fm_res:
                                self._last_signal_keys.add(fm_key)
                        except Exception as e:
                            logger.warning("Failed to dispatch Judas False Move for %s: %s", sym, e)
                    continue

                if not signal or signal.action not in ("BUY", "SELL"):
                    continue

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

        # Cap in-memory dedup sets
        if len(self._last_signal_keys) > 200:
            self._last_signal_keys = set(list(self._last_signal_keys)[-100:])
        if len(self._last_alarm_keys) > 100:
            self._last_alarm_keys = set(list(self._last_alarm_keys)[-50:])

        return {
            "status": "OK",
            "timestamp": now.isoformat(),
            "profiles_scanned": profiles_scanned,
            "signals_dispatched": dispatched,
            "total_lifetime_dispatched": self._total_signals_dispatched,
        }

    async def _maybe_dispatch_session_alarm(
        self,
        now_utc: datetime,
        symbols: List[str],
        notif: NotificationService,
    ) -> None:
        now_ny = now_utc.astimezone(NY_TZ)
        if now_ny.weekday() >= 5 or now_ny.minute >= 5:
            return
        alarm_map = {
            0: (
                "JUDAS_WINDOW_OPEN",
                "⏰ JUDAS SWING WINDOW OPEN (00:00 NY)",
                f"NY Midnight Open (00:00 NY) is live. Monitoring {', '.join(symbols)} for 00:00–05:00 NY Judas Swing.",
                "Judas Swing Window (00:00–05:00 NY)",
            ),
            3: (
                "LONDON_OPEN",
                "⏰ LONDON SESSION OPEN (03:00 NY)",
                f"London Open (03:00 NY) — Peak Judas Swing window (03:00–05:00 NY) on {', '.join(symbols)}. Watch for 00:00 NY sweep + MSS.",
                "London Open · Peak Judas Swing (03:00–05:00 NY)",
            ),
            7: (
                "NEW_YORK_OPEN",
                "⏰ NEW YORK SESSION OPEN (07:00 NY)",
                f"New York Open & London Overlap (07:00–11:00 NY) active for {', '.join(symbols)}. Watch for NY Reversal / Continuation + 15m/5m MSS.",
                "New York Session & Overlap (07:00–16:00 NY)",
            ),
        }
        if now_ny.hour not in alarm_map:
            return

        code, title, body, label = alarm_map[now_ny.hour]
        alarm_key = f"{code}:{now_ny.strftime('%Y-%m-%d')}"
        if alarm_key in self._last_alarm_keys:
            return

        tg_html = (
            f"⏰ <b>{html.escape(title.replace('⏰ ', ''))}</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"<b>Window:</b> {html.escape(label)}\n"
            f"<b>NY Time:</b> <code>{now_ny.strftime('%Y-%m-%d %H:%M %Z')}</code>\n"
            f"<b>UTC Time:</b> <code>{now_utc.strftime('%H:%M UTC')}</code>\n"
            f"<b>Watchlist:</b> <code>{html.escape(', '.join(symbols))}</code>\n"
            f"<i>Check Analysis chart for 00:00 NY Open, Sweep &amp; MSS levels.</i>"
        )
        try:
            await notif.dispatch_session_alarm(
                alarm_key=alarm_key,
                title=title,
                body=body,
                tg_html=tg_html,
                symbols=symbols,
            )
            self._last_alarm_keys.add(alarm_key)
        except Exception as e:
            logger.warning("Session alarm dispatch failed (%s): %s", alarm_key, e)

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
