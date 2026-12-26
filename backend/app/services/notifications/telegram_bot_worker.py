"""
Background worker: updates Telegram Bot slash commands (`setMyCommands`) to match
the current platform (RBP, Daily Profile, CME FedWatch + Forex Factory, Sessions)
and responds to incoming commands via long-polling `getUpdates`.
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import select

from app.core.config import settings
from app.core.database import async_session_factory
from app.models.instrument import Instrument
from app.services.daily_profile.daily_profile_engine import DailyProfileEngine
from app.services.daily_profile.profile_monitor_worker import get_daily_profile_worker
from app.services.market_data.catalog import DEFAULT_WATCHLIST
from app.services.news.economic_calendar_service import EconomicCalendarService
from app.services.news.fedwatch_service import FedWatchService
from app.services.rbp.rbp_engine import RBPEngine
from app.services.rbp.rbp_monitor_worker import get_rbp_worker

logger = logging.getLogger("forex_ai.telegram_bot")

BOT_COMMANDS = [
    {"command": "rbp", "description": "Scan RBP (WRW / DRD / 4R4) across active pairs"},
    {"command": "profile", "description": "Asia · London · NY Daily Profile signals"},
    {"command": "news", "description": "CME FedWatch + Forex Factory (USD/CAD/AUD)"},
    {"command": "session", "description": "Active Market Session & London/NY Overlap"},
    {"command": "gold", "description": "XAUUSD Daily Profile & RBP snapshot"},
    {"command": "silver", "description": "XAGUSD Daily Profile & RBP snapshot"},
    {"command": "pairs", "description": "List Markets & RBP monitored instruments"},
    {"command": "status", "description": "Backend, RBP & Daily Profile monitor status"},
]


class TelegramBotCommandWorker:
    def __init__(self, poll_timeout: int = 25):
        self.poll_timeout = poll_timeout
        self._is_running = False
        self._task: Optional[asyncio.Task] = None
        self._offset: int = 0

    @staticmethod
    def _token() -> str:
        return (settings.TELEGRAM_BOT_TOKEN or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()

    @staticmethod
    def _allowed_chat_ids() -> List[str]:
        raw = (settings.TELEGRAM_CHAT_ID or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
        return [c.strip() for c in raw.split(",") if c.strip()]

    async def sync_commands(self) -> bool:
        token = self._token()
        if not token:
            return False
        url = f"https://api.telegram.org/bot{token}/setMyCommands"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json={"commands": BOT_COMMANDS})
                if resp.status_code == 200:
                    logger.info("Synced %d Telegram bot commands.", len(BOT_COMMANDS))
                    return True
                logger.warning("setMyCommands failed (%s): %s", resp.status_code, resp.text)
        except Exception as e:
            logger.warning("Failed to sync Telegram commands: %s", e)
        return False

    async def start(self) -> None:
        if self._is_running:
            return
        if not self._token():
            logger.info("TelegramBotCommandWorker skipped (TELEGRAM_BOT_TOKEN not set).")
            return
        self._is_running = True
        await self.sync_commands()
        self._task = asyncio.create_task(self._poll_loop())
        logger.info("TelegramBotCommandWorker started.")

    async def stop(self) -> None:
        self._is_running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("TelegramBotCommandWorker stopped.")

    async def _reply(self, chat_id: str, html_text: str, thread_id: Optional[int] = None) -> None:
        token = self._token()
        if not token:
            return
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": html_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if thread_id is not None and chat_id.startswith("-"):
            payload["message_thread_id"] = thread_id
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(url, json=payload)
        except Exception as e:
            logger.warning("Telegram command reply failed: %s", e)

    async def _poll_loop(self) -> None:
        token = self._token()
        url = f"https://api.telegram.org/bot{token}/getUpdates"
        while self._is_running:
            try:
                async with httpx.AsyncClient(timeout=self.poll_timeout + 10) as client:
                    resp = await client.get(
                        url,
                        params={
                            "offset": self._offset,
                            "timeout": self.poll_timeout,
                            "allowed_updates": '["message"]',
                        },
                    )
                if resp.status_code == 200:
                    data = resp.json()
                    for upd in data.get("result", []):
                        self._offset = max(self._offset, int(upd["update_id"]) + 1)
                        msg = upd.get("message") or {}
                        text = (msg.get("text") or "").strip()
                        chat_id = str((msg.get("chat") or {}).get("id", ""))
                        thread_id = msg.get("message_thread_id")
                        if not text.startswith("/") or not chat_id:
                            continue
                        allowed = self._allowed_chat_ids()
                        if allowed and chat_id not in allowed:
                            continue
                        reply = await self.handle_command(text)
                        if reply:
                            await self._reply(chat_id, reply, thread_id=thread_id)
                else:
                    await asyncio.sleep(5)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug("Telegram polling notice: %s", e)
                await asyncio.sleep(5)

    async def handle_command(self, raw_text: str) -> str:
        cmd_part = raw_text.split()[0].lower()
        cmd = cmd_part.split("@")[0].lstrip("/")
        args = raw_text.split()[1:]

        if cmd in ("start", "help"):
            lines = ["<b>ForexAI Command Menu</b>", "━━━━━━━━━━━━━━━"]
            for c in BOT_COMMANDS:
                lines.append(f"/{c['command']} — {html.escape(c['description'])}")
            return "\n".join(lines)

        if cmd == "session":
            from app.api.sessions import _build_session_state

            st = _build_session_state()
            active = [s.upper().replace("_", " ") for s in st.get("active_sessions", [])]
            judas_on = "ACTIVE (00:00-05:00 NY)" if st.get("judas_swing_window_active") else "Waiting (00:00-05:00 NY)"
            overlap = st.get("overlap_name") or "No"
            win = st.get("session_windows", {})
            lon = win.get("london", {})
            ny = win.get("new_york", {})
            return (
                f"🏛 <b>MARKET SESSION (NY CLOCK)</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<b>NY Time:</b> <code>{html.escape(str(st.get('ny_time', '')))}</code>\n"
                f"<b>Active:</b> {html.escape(', '.join(active) if active else 'OFF HOURS')}\n"
                f"<b>Judas Swing:</b> {html.escape(judas_on)}\n"
                f"<b>London (03:00-08:00 NY):</b> {lon.get('start_utc', '--')}–{lon.get('end_utc', '--')} UTC\n"
                f"<b>New York (07:00-16:00 NY):</b> {ny.get('start_utc', '--')}–{ny.get('end_utc', '--')} UTC\n"
                f"<b>Overlap:</b> {html.escape(str(overlap))}"
            )

        if cmd == "status":
            rbp_st = get_rbp_worker().status
            dp_st = get_daily_profile_worker().status
            return (
                f"⚡ <b>SYSTEM STATUS</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<b>RBP Monitor:</b> {'RUNNING' if rbp_st['is_running'] else 'STOPPED'} "
                f"(Alerts: {rbp_st['total_alerts_dispatched']})\n"
                f"<b>Daily Profile Monitor:</b> {'RUNNING' if dp_st['is_running'] else 'STOPPED'} "
                f"(Signals: {dp_st['total_signals_dispatched']})\n"
                f"<b>Telegram:</b> {'CONFIGURED' if rbp_st['telegram_configured'] else 'NOT SET'}"
            )

        if cmd == "pairs":
            async with async_session_factory() as db:
                res = await db.execute(select(Instrument).order_by(Instrument.symbol))
                all_inst = list(res.scalars().all())
            mkt = [i.symbol for i in all_inst if i.is_active] or list(DEFAULT_WATCHLIST)
            rbp = [i.symbol for i in all_inst if i.rbp_active] or list(DEFAULT_WATCHLIST)
            return (
                f"📊 <b>MONITORED INSTRUMENTS</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<b>Markets / Daily Profile:</b> <code>{html.escape(', '.join(mkt))}</code>\n"
                f"<b>RBP Scanner:</b> <code>{html.escape(', '.join(rbp))}</code>"
            )

        if cmd == "news":
            fw = await FedWatchService.get_live_fedwatch()
            cal = EconomicCalendarService()
            events = await cal.get_all_events_async()
            trio = [e for e in events if (e.currency or "").upper() in ("USD", "CAD", "AUD")]
            top_ev = trio[0] if trio else (events[0] if events else None)
            comp = FedWatchService.compare_with_event(fw, top_ev)
            ev_line = (
                f"<b>Next Event:</b> {html.escape(top_ev.currency)} · {html.escape(top_ev.title)} "
                f"(Fcst: {top_ev.raw_forecast or top_ev.forecast or '--'} | Prev: {top_ev.raw_previous or top_ev.previous or '--'})"
                if top_ev
                else "<b>Next Event:</b> None loaded"
            )
            return (
                f"📰 <b>CME FEDWATCH &amp; FOREX FACTORY</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<b>CME Left ({html.escape(str(fw.get('left_label')))}):</b> <code>{fw.get('left_pct')}%</code>\n"
                f"<b>CME Right ({html.escape(str(fw.get('right_label')))}):</b> <code>{fw.get('right_pct')}%</code>\n"
                f"{ev_line}\n"
                f"<b>Verdict:</b> {html.escape(str(comp.get('verdict', '')))}"
            )

        if cmd in ("gold", "silver"):
            sym = "XAUUSD" if cmd == "gold" else "XAGUSD"
            return await self._format_symbol_snapshot(sym)

        if cmd == "profile":
            sym = args[0].upper() if args else None
            async with async_session_factory() as db:
                if sym:
                    syms = [sym]
                else:
                    res = await db.execute(select(Instrument).where(Instrument.is_active == True))
                    syms = [i.symbol for i in res.scalars().all()] or list(DEFAULT_WATCHLIST)
                engine = DailyProfileEngine(db)
                blocks = ["📈 <b>DAILY SESSION PROFILES</b>", "━━━━━━━━━━━━━━━"]
                for s in syms[:6]:
                    p = await engine.get_daily_profile_for_symbol(s, timeframe="15m")
                    sig_txt = (
                        f"{p.signal.action} @ {p.signal.entry_price} (SL {p.signal.stop_loss} | TP1 {p.signal.take_profit_1})"
                        if p.signal
                        else p.profile_title
                    )
                    blocks.append(f"<b>{html.escape(s)}:</b> {html.escape(sig_txt)}")
                return "\n".join(blocks)

        if cmd == "rbp":
            sym = args[0].upper() if args else None
            async with async_session_factory() as db:
                if sym:
                    syms = [sym]
                else:
                    res = await db.execute(select(Instrument).where(Instrument.rbp_active == True))
                    syms = [i.symbol for i in res.scalars().all()] or list(DEFAULT_WATCHLIST)
                engine = RBPEngine(db)
                blocks = ["🔔 <b>RBP SCANNER (WRW · DRD · 4R4)</b>", "━━━━━━━━━━━━━━━"]
                for s in syms[:8]:
                    r = await engine.analyze_symbol(s)
                    hits = []
                    for v in r.variants:
                        if v.confirmed_bo:
                            hits.append(f"{v.variant.value}✅ {v.confirmed_bo.timeframe.upper()} BO")
                        elif v.rejection_detected:
                            hits.append(f"{v.variant.value}🔔 Rej ({v.rejection_direction})")
                    summary = " | ".join(hits) if hits else "Monitoring"
                    blocks.append(f"<b>{html.escape(s)}:</b> {html.escape(summary)}")
                return "\n".join(blocks)

        return "Unknown command. Tap Menu or send /help for available commands."

    async def _format_symbol_snapshot(self, sym: str) -> str:
        async with async_session_factory() as db:
            dp = await DailyProfileEngine(db).get_daily_profile_for_symbol(sym, timeframe="15m")
            rbp = await RBPEngine(db).analyze_symbol(sym)
        dp_line = (
            f"{dp.signal.action} @ {dp.signal.entry_price} | SL {dp.signal.stop_loss} | TP1 {dp.signal.take_profit_1}"
            if dp.signal
            else dp.profile_title
        )
        rbp_hits = [
            f"{v.variant.value}: {v.status}"
            for v in rbp.variants
            if v.rejection_detected or v.confirmed_bo
        ]
        rbp_line = ", ".join(rbp_hits) if rbp_hits else "Monitoring WRW / DRD / 4R4"
        return (
            f"🪙 <b>{html.escape(sym)} SNAPSHOT</b> (<code>{dp.current_price}</code>)\n"
            f"━━━━━━━━━━━━━━━\n"
            f"<b>Session:</b> {html.escape(dp.current_session)}\n"
            f"<b>Daily Profile:</b> {html.escape(dp_line)}\n"
            f"<b>RBP:</b> {html.escape(rbp_line)}"
        )


_tg_bot_worker: Optional[TelegramBotCommandWorker] = None


def get_telegram_bot_worker() -> TelegramBotCommandWorker:
    global _tg_bot_worker
    if _tg_bot_worker is None:
        _tg_bot_worker = TelegramBotCommandWorker()
    return _tg_bot_worker
