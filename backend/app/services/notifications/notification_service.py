import glob
import json
import base64
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
import firebase_admin
from firebase_admin import credentials, messaging

from app.models.notification import Notification, Device
from app.models.instrument import Instrument
from app.schemas.notification import (
    DeviceRegistrationRequest,
    DeviceRead,
    NotificationRuleConfig,
    NotificationRead,
)

logger = logging.getLogger("forex_ai.notifications")

def _get_firebase_app():
    """Lazily initializes and caches Firebase Admin app with service account credentials from env or files."""
    if firebase_admin._apps:
        return firebase_admin.get_app()

    # 1. Environment variable: raw JSON string
    env_json = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
    if env_json and env_json.strip():
        try:
            cert_dict = json.loads(env_json)
            cred = credentials.Certificate(cert_dict)
            app = firebase_admin.initialize_app(cred)
            logger.info("Initialized Firebase Admin SDK from FIREBASE_SERVICE_ACCOUNT_JSON environment variable")
            return app
        except Exception as e:
            logger.warning(f"Failed to initialize Firebase from FIREBASE_SERVICE_ACCOUNT_JSON: {e}")

    # 2. Environment variable: base64 encoded JSON (ideal for Railway/Docker without newline issues)
    env_b64 = os.environ.get("FIREBASE_SERVICE_ACCOUNT_BASE64")
    if env_b64 and env_b64.strip():
        try:
            decoded = base64.b64decode(env_b64.strip()).decode("utf-8")
            cert_dict = json.loads(decoded)
            cred = credentials.Certificate(cert_dict)
            app = firebase_admin.initialize_app(cred)
            logger.info("Initialized Firebase Admin SDK from FIREBASE_SERVICE_ACCOUNT_BASE64 environment variable")
            return app
        except Exception as e:
            logger.warning(f"Failed to initialize Firebase from FIREBASE_SERVICE_ACCOUNT_BASE64: {e}")

    # 3. Environment variable: path to service account file
    cred_path = os.environ.get("FIREBASE_SERVICE_ACCOUNT_PATH")
    if cred_path and os.path.exists(cred_path):
        try:
            cred = credentials.Certificate(cred_path)
            app = firebase_admin.initialize_app(cred)
            logger.info(f"Initialized Firebase Admin SDK from FIREBASE_SERVICE_ACCOUNT_PATH: {cred_path}")
            return app
        except Exception as e:
            logger.warning(f"Failed to initialize Firebase from {cred_path}: {e}")

    # 4. Search local files in project root or backend
    search_patterns = [
        "firebase-service-account*.json",
        "serviceAccountKey*.json",
        "forex-ai-*.json",
        "backend/firebase-service-account*.json",
        "../firebase-service-account*.json",
    ]
    for pattern in search_patterns:
        matches = glob.glob(pattern)
        if matches:
            first_match = matches[0]
            try:
                cred = credentials.Certificate(first_match)
                app = firebase_admin.initialize_app(cred)
                logger.info(f"Initialized Firebase Admin SDK from auto-discovered file: {first_match}")
                return app
            except Exception as e:
                logger.warning(f"Failed to initialize Firebase from auto-discovered {first_match}: {e}")

    logger.info("Firebase Admin credentials not found. Notifications will run in SIMULATED mode.")
    return None


class NotificationService:
    """
    Decoupled Notification Layer.
    Adheres strictly to requirement:
    The notification engine is separate from the signal/AI engine.
    """

    # In-memory default rule configuration per user (can be extended to DB)
    DEFAULT_CONFIG = NotificationRuleConfig(
        notify_on_signal=True,
        cooldown_minutes=15,
        symbols_whitelist=["XAUUSD", "XAGUSD"],
    )

    def __init__(self, db: AsyncSession):
        self.db = db

    async def register_device(self, req: DeviceRegistrationRequest) -> DeviceRead:
        """
        Registers or updates an FCM push token for a mobile client.
        """
        stmt = select(Device).where(Device.fcm_token == req.fcm_token)
        res = await self.db.execute(stmt)
        device = res.scalar_one_or_none()

        now = datetime.now(timezone.utc)
        if device:
            device.user_id = req.user_id
            device.device_platform = req.device_platform
            device.last_active = now
        else:
            device = Device(
                user_id=req.user_id,
                fcm_token=req.fcm_token,
                device_platform=req.device_platform,
                last_active=now,
                created_at=now,
            )
            self.db.add(device)

        await self.db.commit()
        await self.db.refresh(device)
        return DeviceRead.model_validate(device)

    async def evaluate_and_dispatch(
        self,
        alert: Any,
        user_id: int = 1,
        config: Optional[NotificationRuleConfig] = None,
    ) -> Optional[NotificationRead]:
        """
        Evaluates whether a market alert satisfies user dispatch rules,
        checks deduplication/cooldown, and pushes to registered devices.
        """
        rule_cfg = config or self.DEFAULT_CONFIG

        if not rule_cfg.notify_on_signal:
            return None

        # Extract fields flexibly from object or dict
        if isinstance(alert, dict):
            symbol = alert.get("symbol", "XAUUSD")
            timeframe = alert.get("timeframe", "15m")
            state_str = str(alert.get("state", "VALID_SETUP"))
            summary = alert.get("summary", "")
            title = alert.get("title")
            trade_setup = alert.get("trade_setup")
            alert_id = alert.get("id")
        else:
            symbol = getattr(alert, "symbol", "XAUUSD")
            timeframe = getattr(alert, "timeframe", "15m")
            raw_state = getattr(alert, "state", "VALID_SETUP")
            state_str = raw_state.value if hasattr(raw_state, "value") else str(raw_state)
            summary = getattr(alert, "summary", "")
            title = getattr(alert, "title", None)
            trade_setup = getattr(alert, "trade_setup", None)
            alert_id = getattr(alert, "id", None)

        # 1. Check State Eligibility (if state is NO_SETUP, ignore)
        if state_str.upper() in ["NO_SETUP", "NONE"]:
            logger.debug(f"Alert {alert_id} with state '{state_str}' not eligible for notification.")
            return None

        # 2. Check Whitelist
        if rule_cfg.symbols_whitelist and symbol.upper() not in [s.upper() for s in rule_cfg.symbols_whitelist]:
            logger.debug(f"Symbol '{symbol}' not in notification whitelist.")
            return None

        # 3. Check Deduplication & Cooldown
        cooldown_threshold = datetime.now(timezone.utc) - timedelta(minutes=rule_cfg.cooldown_minutes)
        dedup_stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= cooldown_threshold,
            )
            .order_by(desc(Notification.created_at))
        )
        recent_res = await self.db.execute(dedup_stmt)
        recent_notifications = recent_res.scalars().all()

        for notif in recent_notifications:
            p = notif.payload or {}
            if (
                p.get("symbol") == symbol
                and p.get("timeframe") == timeframe
                and p.get("state") == state_str
            ):
                logger.info(f"Notification suppressed due to {rule_cfg.cooldown_minutes}m deduplication cooldown for {symbol}.")
                return None

        # 4. Fetch Devices
        dev_stmt = select(Device).where(Device.user_id == user_id)
        dev_res = await self.db.execute(dev_stmt)
        devices = dev_res.scalars().all()

        def _ts_get(obj: Any, key: str, default: Any = "") -> Any:
            if isinstance(obj, dict):
                return obj.get(key, default)
            return getattr(obj, key, default)

        # Format Notification Content
        telegram_html: Optional[str] = None
        if trade_setup:
            action = str(_ts_get(trade_setup, "action", "ALERT")).upper()
            grade = str(_ts_get(trade_setup, "grade", "Grade A"))
            entry_p = _ts_get(trade_setup, "entry_price", "")
            sl_p = _ts_get(trade_setup, "stop_loss", "")
            tp1_p = _ts_get(trade_setup, "take_profit_1", "")
            tp2_p = _ts_get(trade_setup, "take_profit_2", "")
            rr = _ts_get(trade_setup, "risk_reward", "")
            rule = str(_ts_get(trade_setup, "trigger_rule", ""))
            session_lbl = str(_ts_get(trade_setup, "current_session", ""))
            profile_type = str(_ts_get(trade_setup, "profile_type", ""))
            icon = "📈" if action == "BUY" else "📉"

            if not title:
                title = f"{icon} {action} • {symbol} ({grade})"
            else:
                title = f"{icon} {title}"

            body = (
                f"{timeframe.upper()} • {session_lbl or 'SESSION'} | "
                f"Entry: {entry_p} | SL: {sl_p} | TP1: {tp1_p} | TP2: {tp2_p} ({rr}:1 R:R)\n"
                f"{rule or summary}"
            )
            payload = {
                "type": "DAILY_PROFILE_SIGNAL",
                "symbol": symbol,
                "timeframe": timeframe,
                "state": state_str,
                "action": action,
                "entry_price": str(entry_p),
                "stop_loss": str(sl_p),
                "tp1": str(tp1_p),
                "tp2": str(tp2_p),
                "risk_reward": str(rr),
                "profile_type": profile_type,
                "current_session": session_lbl,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            }
            import html as _html
            from zoneinfo import ZoneInfo
            now_utc = datetime.now(timezone.utc)
            now_ny = now_utc.astimezone(ZoneInfo("America/New_York"))
            telegram_html = (
                f"{icon} <b>{_html.escape(action)} SIGNAL • {_html.escape(symbol)}</b> ({_html.escape(grade)})\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<b>Session:</b> {_html.escape(session_lbl or 'LIVE')} ({_html.escape(timeframe.upper())})\n"
                f"<b>Entry:</b> <code>{_html.escape(str(entry_p))}</code>\n"
                f"<b>Stop Loss:</b> <code>{_html.escape(str(sl_p))}</code>\n"
                f"<b>TP1:</b> <code>{_html.escape(str(tp1_p))}</code>\n"
                f"<b>TP2:</b> <code>{_html.escape(str(tp2_p))}</code>  (<b>{_html.escape(str(rr))}:1 R:R</b>)\n"
                f"<b>Confirmation:</b> {_html.escape(rule or summary)}\n"
                f"<i>{now_ny.strftime('%Y-%m-%d %H:%M %Z')} • {now_utc.strftime('%H:%M UTC')}</i>"
            )
        elif not title:
            title = f"SIGNAL: {symbol} ({timeframe})"
            body = summary or f"Signal detected for {symbol} ({timeframe})"
            payload = {
                "type": "MARKET_ALERT",
                "symbol": symbol,
                "timeframe": timeframe,
                "state": state_str,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            }
        else:
            body = summary or title
            payload = {
                "type": "MARKET_ALERT",
                "symbol": symbol,
                "timeframe": timeframe,
                "state": state_str,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            }

        # 5. Dispatch to FCM via Firebase Admin SDK
        fb_app = _get_firebase_app()
        sent_count = 0
        if fb_app and devices:
            is_sell = payload.get("action") == "SELL"
            android_config = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    priority="max",
                    default_vibrate_timings=True,
                    channel_id="forex_ai_alerts",
                    icon="ic_stat_notification",
                    color="#EF4444" if is_sell else "#10B981",
                ),
            )
            for dev in devices:
                try:
                    msg = messaging.Message(
                        notification=messaging.Notification(
                            title=title,
                            body=body,
                        ),
                        data={k: str(v) for k, v in payload.items()},
                        android=android_config,
                        token=dev.fcm_token,
                    )
                    messaging.send(msg)
                    sent_count += 1
                    logger.info(f"FCM high-priority push delivered to device token {dev.fcm_token[:12]}...")
                except Exception as e:
                    logger.warning(f"Failed to deliver FCM push to device {dev.id}: {e}")

        # 6. Dispatch to Telegram if structured signal (routes to Daily Profile & News topic)
        tg_sent = False
        if telegram_html:
            from app.services.notifications.telegram_service import TelegramNotifier
            tg_sent = await TelegramNotifier.send_html(
                telegram_html,
                thread_id=TelegramNotifier.get_profile_thread_id(),
            )
            payload["telegram_sent"] = tg_sent

        status_val = (
            "SENT"
            if ((devices and sent_count > 0) or tg_sent)
            else ("SENT_SIMULATED" if devices else "PENDING_NO_DEVICES")
        )
        now = datetime.now(timezone.utc)

        notification_record = Notification(
            analysis_id=alert_id if isinstance(alert_id, int) else None,
            user_id=user_id,
            channel="fcm+telegram" if tg_sent else "fcm",
            title=title,
            body=body,
            payload=payload,
            sent_at=now if (devices or tg_sent) else None,
            status=status_val,
            created_at=now,
        )
        self.db.add(notification_record)
        await self.db.commit()
        await self.db.refresh(notification_record)

        logger.info(f"Dispatched notification {notification_record.id} for {symbol} to {len(devices)} device(s) ({sent_count} live FCM delivered).")
        return NotificationRead.model_validate(notification_record)

    async def dispatch_trade_lifecycle_update(
        self,
        symbol: str,
        event_type: str,
        price: float,
        timeframe: str = "15m",
        action: Optional[str] = None,
        details: Optional[str] = None,
        analysis_id: Optional[int] = None,
        user_id: int = 1,
    ) -> Optional[NotificationRead]:
        """
        Dispatches real-time actionable trade lifecycle alerts.
        """
        sym = symbol.upper()
        now = datetime.now(timezone.utc)
        ev_upper = event_type.upper()

        if ev_upper == "ENTRY_FILLED":
            title = f"⚡ ORDER FILLED: {sym} [{action or 'LIMIT'}]"
            body = f"{sym} entered at {price:.2f}. Active position tracking initiated."
        elif ev_upper in ["TP1_HIT", "TP1_HIT_MOVE_TO_BE"]:
            title = f"🏆 TP1 HIT: {sym} - MOVE SL TO BREAK-EVEN!"
            body = f"{sym} touched {price:.2f}! Action: Close partial position and immediately move Stop Loss to Break-Even."
        elif ev_upper == "TP2_HIT":
            title = f"🎉 TP2 HIT: {sym} Reached Target Liquidity!"
            body = f"{sym} reached {price:.2f}! Action: Close runner or take target profit."
        elif ev_upper == "TP3_HIT":
            title = f"🚀 TP3 RUNNER HIT: {sym} Max Target Achieved!"
            body = f"{sym} reached extreme target {price:.2f}. Trade fully concluded."
        elif ev_upper == "SL_HIT":
            title = f"🛑 STOP LOSS HIT: {sym} Exited at {price:.2f}"
            body = f"Setup reached stop level {price:.2f}. Trade closed with controlled risk."
        elif ev_upper in ["SETUP_CANCELLED", "FRONT_RUN_CANCELLED"]:
            title = f"⚠️ SETUP CANCELLED: {sym} Front-Run Detected"
            body = f"{sym} moved to target without filling entry limit at {price:.2f}. CANCEL pending order."
        else:
            title = f"Trade Update: {sym} - {event_type}"
            body = details or f"Price update at {price:.2f} for {sym}."

        payload = {
            "type": "TRADE_LIFECYCLE_EVENT",
            "event_type": ev_upper,
            "symbol": sym,
            "timeframe": timeframe,
            "price": f"{price:.5f}",
            "action": str(action or ""),
            "analysis_id": str(analysis_id or ""),
            "timestamp_utc": now.isoformat(),
        }

        # Deduplication check
        cooldown_threshold = now - timedelta(minutes=2)
        dedup_stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= cooldown_threshold,
            )
            .order_by(desc(Notification.created_at))
        )
        recent_res = await self.db.execute(dedup_stmt)
        for notif in recent_res.scalars().all():
            p = notif.payload or {}
            if (
                p.get("type") == "TRADE_LIFECYCLE_EVENT"
                and p.get("symbol") == sym
                and p.get("event_type") == ev_upper
            ):
                logger.info(f"Duplicate lifecycle event {ev_upper} suppressed for {sym}.")
                return None

        # Fetch devices
        dev_stmt = select(Device).where(Device.user_id == user_id)
        dev_res = await self.db.execute(dev_stmt)
        devices = dev_res.scalars().all()

        fb_app = _get_firebase_app()
        sent_count = 0
        if fb_app and devices:
            android_config = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    priority="max",
                    default_vibrate_timings=True,
                    channel_id="forex_ai_alerts",
                    icon="ic_stat_notification",
                    color="#F59E0B" if "TP" in ev_upper else "#EF4444",
                ),
            )
            for dev in devices:
                try:
                    msg = messaging.Message(
                        notification=messaging.Notification(title=title, body=body),
                        data={k: str(v) for k, v in payload.items()},
                        android=android_config,
                        token=dev.fcm_token,
                    )
                    messaging.send(msg)
                    sent_count += 1
                except Exception as e:
                    logger.warning(f"Failed to deliver lifecycle FCM push to {dev.id}: {e}")

        status_val = "SENT" if (devices and sent_count > 0) else ("SENT_SIMULATED" if devices else "PENDING_NO_DEVICES")
        notif_rec = Notification(
            analysis_id=analysis_id,
            user_id=user_id,
            channel="fcm",
            title=title,
            body=body,
            payload=payload,
            sent_at=now if devices else None,
            status=status_val,
            created_at=now,
        )
        self.db.add(notif_rec)
        await self.db.commit()
        await self.db.refresh(notif_rec)

        logger.info(f"Dispatched lifecycle notification {notif_rec.id} [{ev_upper}] for {sym} to {len(devices)} device(s).")
        return NotificationRead.model_validate(notif_rec)

    async def dispatch_economic_event_alert(
        self,
        event: Any,  # EconomicEvent
        minutes_until: int,
        user_id: int = 1,
    ) -> Optional[NotificationRead]:
        """
        Dispatches high-priority pre-release FCM notification (5-10 minutes prior to release)
        for high and medium impact economic events.
        """
        # Deduplication: check if this event was already alerted
        cooldown_threshold = datetime.now(timezone.utc) - timedelta(hours=3)
        dedup_stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= cooldown_threshold,
            )
            .order_by(desc(Notification.created_at))
        )
        recent_res = await self.db.execute(dedup_stmt)
        for notif in recent_res.scalars().all():
            p = notif.payload or {}
            if p.get("type") == "ECONOMIC_EVENT_UPCOMING" and str(p.get("event_id")) == str(event.id):
                logger.info(f"Economic event notification suppressed: {event.id} already alerted.")
                return None

        # Fetch registered devices
        dev_stmt = select(Device).where(Device.user_id == user_id)
        dev_res = await self.db.execute(dev_stmt)
        devices = dev_res.scalars().all()

        impact_icon = "🚨" if getattr(event, "impact", "") == "HIGH" else "⚡"
        title = f"{impact_icon} [{getattr(event, 'impact', 'HIGH')}] {getattr(event, 'currency', 'USD')}: {getattr(event, 'title', 'Economic Event')} in {minutes_until}m"

        fc_str = getattr(event, "raw_forecast", None) or (f"{getattr(event, 'forecast', '')}{getattr(event, 'unit', '')}" if getattr(event, "forecast", None) is not None else "N/A")
        prev_str = getattr(event, "raw_previous", None) or (f"{getattr(event, 'previous', '')}{getattr(event, 'unit', '')}" if getattr(event, "previous", None) is not None else "N/A")

        body = (
            f"High volatility expected in {minutes_until} mins! "
            f"Forecast: {fc_str} | Prev: {prev_str}. "
            f"Manage open positions and wider spreads."
        )

        payload = {
            "type": "ECONOMIC_EVENT_UPCOMING",
            "event_id": str(getattr(event, "id", "")),
            "currency": str(getattr(event, "currency", "USD")),
            "title": str(getattr(event, "title", "")),
            "impact": str(getattr(event, "impact", "HIGH")),
            "minutes_until": str(minutes_until),
            "forecast": str(getattr(event, "forecast", "") or ""),
            "previous": str(getattr(event, "previous", "") or ""),
            "unit": str(getattr(event, "unit", "") or ""),
            "event_time_utc": getattr(event, "timestamp_utc", datetime.now(timezone.utc)).isoformat() if hasattr(event, "timestamp_utc") else datetime.now(timezone.utc).isoformat(),
        }

        # Dispatch FCM
        fb_app = _get_firebase_app()
        sent_count = 0
        if fb_app and devices:
            android_config = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    priority="max",
                    default_vibrate_timings=True,
                    channel_id="forex_ai_alerts",
                    icon="ic_stat_notification",
                    color="#EF4444" if getattr(event, "impact", "") == "HIGH" else "#F59E0B",
                ),
            )
            for dev in devices:
                try:
                    msg = messaging.Message(
                        notification=messaging.Notification(title=title, body=body),
                        data={k: str(v) for k, v in payload.items()},
                        android=android_config,
                        token=dev.fcm_token,
                    )
                    messaging.send(msg)
                    sent_count += 1
                except Exception as e:
                    logger.warning(f"Failed to deliver economic alert FCM to device {dev.id}: {e}")

        status_val = "SENT" if (devices and sent_count > 0) else ("SENT_SIMULATED" if devices else "PENDING_NO_DEVICES")
        now = datetime.now(timezone.utc)

        notification_record = Notification(
            analysis_id=None,
            user_id=user_id,
            channel="fcm",
            title=title,
            body=body,
            payload=payload,
            sent_at=now if devices else None,
            status=status_val,
            created_at=now,
        )
        self.db.add(notification_record)
        await self.db.commit()
        await self.db.refresh(notification_record)

        logger.info(f"Dispatched economic event notification {notification_record.id} for event {getattr(event, 'id', '')} to {len(devices)} device(s).")
        return NotificationRead.model_validate(notification_record)

    async def dispatch_daily_events_briefing(
        self,
        events: List[Any],
        user_id: int = 1,
    ) -> Optional[NotificationRead]:
        """
        Dispatches daily morning briefing of upcoming high/medium tier economic catalysts.
        """
        if not events:
            return None

        # Deduplication: once per day
        cooldown_threshold = datetime.now(timezone.utc) - timedelta(hours=12)
        dedup_stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= cooldown_threshold,
            )
            .order_by(desc(Notification.created_at))
        )
        recent_res = await self.db.execute(dedup_stmt)
        for notif in recent_res.scalars().all():
            p = notif.payload or {}
            if p.get("type") == "ECONOMIC_DAILY_BRIEFING":
                logger.info("Daily economic briefing already dispatched today.")
                return None

        dev_stmt = select(Device).where(Device.user_id == user_id)
        dev_res = await self.db.execute(dev_stmt)
        devices = dev_res.scalars().all()

        high_events = [e for e in events if getattr(e, "impact", "") == "HIGH"]
        count_high = len(high_events)
        title = f"📅 Today's Catalysts: {count_high} High-Impact Release{'s' if count_high != 1 else ''}"

        highlights = []
        for e in events[:4]:
            t_str = getattr(e, "timestamp_utc", datetime.now(timezone.utc)).strftime("%H:%M UTC") if hasattr(e, "timestamp_utc") else ""
            highlights.append(f"• {t_str} {getattr(e, 'currency', '')} {getattr(e, 'title', '')}")
        body = "\n".join(highlights) if highlights else "No high impact events today."

        payload = {
            "type": "ECONOMIC_DAILY_BRIEFING",
            "events_count": str(len(events)),
            "high_impact_count": str(count_high),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }

        fb_app = _get_firebase_app()
        sent_count = 0
        if fb_app and devices:
            android_config = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    priority="max",
                    default_vibrate_timings=True,
                    channel_id="forex_ai_alerts",
                    icon="ic_stat_notification",
                    color="#3B82F6",
                ),
            )
            for dev in devices:
                try:
                    msg = messaging.Message(
                        notification=messaging.Notification(title=title, body=body),
                        data={k: str(v) for k, v in payload.items()},
                        android=android_config,
                        token=dev.fcm_token,
                    )
                    messaging.send(msg)
                    sent_count += 1
                except Exception as e:
                    logger.warning(f"Failed to deliver daily briefing FCM to device {dev.id}: {e}")

        status_val = "SENT" if (devices and sent_count > 0) else ("SENT_SIMULATED" if devices else "PENDING_NO_DEVICES")
        now = datetime.now(timezone.utc)

        notification_record = Notification(
            analysis_id=None,
            user_id=user_id,
            channel="fcm",
            title=title,
            body=body,
            payload=payload,
            sent_at=now if devices else None,
            status=status_val,
            created_at=now,
        )
        self.db.add(notification_record)
        await self.db.commit()
        await self.db.refresh(notification_record)

        logger.info(f"Dispatched daily briefing notification {notification_record.id} to {len(devices)} device(s).")
        return NotificationRead.model_validate(notification_record)

    async def dispatch_rbp_alert(
        self,
        symbol: str,
        stage: str,  # "KEY_LEVEL_REJECTED" or "BO_FORMED"
        variant: str,  # "WRW", "DRD", "4R4"
        direction: str,  # "BULLISH" or "BEARISH"
        key_level_type: str,
        key_level_price: float,
        bo_timeframe: Optional[str] = None,
        bo_level: Optional[float] = None,
        ltf_bo_options: Optional[List[str]] = None,
        cooldown_minutes: int = 60,
        user_id: int = 1,
    ) -> Optional[NotificationRead]:
        """
        Dispatches two-stage RBP alerts to BOTH FCM Push and Telegram Bot:
          1. KEY_LEVEL_REJECTED: When HTF candle rejects QM / V_SHAPE / A_SHAPE / RBS / SBR
          2. BO_FORMED: When LTF Breakout forms, reminding which model (WRW / DRD / 4R4) formed BO
        """
        from app.services.notifications.telegram_service import TelegramNotifier

        sym = symbol.upper()
        var_upper = variant.upper()
        now = datetime.now(timezone.utc)

        variant_names = {
            "WRW": "Weekly Rejected Weekly",
            "DRD": "Daily Rejected Daily",
            "4R4": "4H Rejected 4H",
        }
        var_desc = variant_names.get(var_upper, var_upper)

        import html as _html
        time_str = now.strftime("%Y-%m-%d %H:%M UTC")
        if stage == "KEY_LEVEL_REJECTED":
            opts = " or ".join(ltf_bo_options or []) or "LTF BO"
            title = f"🔔 RBP KEY LEVEL REJECTED • {sym} [{var_upper}]"
            body = (
                f"{var_upper} ({var_desc}) rejected {key_level_type} @ {key_level_price:.4f} ({direction}).\n"
                f"Next: Monitoring for {opts}."
            )
            tg_html = (
                f"🔔 <b>RBP KEY LEVEL REJECTED • {_html.escape(sym)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<b>Model:</b> <code>{_html.escape(var_upper)}</code> ({_html.escape(var_desc)})\n"
                f"<b>Bias:</b> {_html.escape(direction)}\n"
                f"<b>Key Level:</b> {_html.escape(key_level_type)} @ <code>{key_level_price:.4f}</code>\n"
                f"<b>Watching For:</b> {_html.escape(opts)}\n"
                f"<i>{time_str}</i>"
            )
            event_type = "RBP_KEY_LEVEL_REJECTED"
        else:
            bo_tf = bo_timeframe or "BO"
            bo_lvl_str = f" @ {bo_level:.4f}" if bo_level is not None else ""
            action = "BUY" if direction.upper() == "BULLISH" else "SELL"
            title = f"🚀 RBP BO FORMED • {sym} [{var_upper} • {bo_tf}] ({action})"
            body = (
                f"Reminder: {var_upper} ({var_desc}) formed {bo_tf}{bo_lvl_str} "
                f"after rejecting {key_level_type} ({key_level_price:.4f}).\n"
                f"Next: Watch for Pullback."
            )
            tg_html = (
                f"🚀 <b>RBP BO FORMED • {_html.escape(sym)} ({_html.escape(action)})</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<b>Reminder Model:</b> <code>{_html.escape(var_upper)}</code> ({_html.escape(var_desc)})\n"
                f"<b>Breakout:</b> <code>{_html.escape(bo_tf)}</code>{_html.escape(bo_lvl_str)}\n"
                f"<b>Rejected Level:</b> {_html.escape(key_level_type)} @ <code>{key_level_price:.4f}</code>\n"
                f"<b>Next Step:</b> Watch for Pullback\n"
                f"<i>{time_str}</i>"
            )
            event_type = "RBP_BO_FORMED"

        payload = {
            "type": event_type,
            "symbol": sym,
            "variant": var_upper,
            "direction": direction.upper(),
            "key_level_type": key_level_type,
            "key_level_price": str(key_level_price),
            "bo_timeframe": str(bo_timeframe or ""),
            "bo_level": str(bo_level or ""),
            "timestamp_utc": now.isoformat(),
        }

        # Deduplication check
        cooldown_threshold = now - timedelta(minutes=cooldown_minutes)
        dedup_stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= cooldown_threshold,
            )
            .order_by(desc(Notification.created_at))
        )
        recent_res = await self.db.execute(dedup_stmt)
        for notif in recent_res.scalars().all():
            p = notif.payload or {}
            if (
                p.get("type") == event_type
                and p.get("symbol") == sym
                and p.get("variant") == var_upper
                and p.get("direction") == direction.upper()
                and p.get("bo_timeframe") == str(bo_timeframe or "")
            ):
                logger.debug("Duplicate RBP alert suppressed: %s %s %s", sym, var_upper, event_type)
                return None

        # 1. Dispatch FCM Push
        dev_stmt = select(Device).where(Device.user_id == user_id)
        dev_res = await self.db.execute(dev_stmt)
        devices = dev_res.scalars().all()

        fb_app = _get_firebase_app()
        sent_count = 0
        if fb_app and devices:
            android_config = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    priority="max",
                    default_vibrate_timings=True,
                    channel_id="forex_ai_alerts",
                    icon="ic_stat_notification",
                    color="#10B981" if direction.upper() == "BULLISH" else "#EF4444",
                ),
            )
            for dev in devices:
                try:
                    msg = messaging.Message(
                        notification=messaging.Notification(title=title, body=body),
                        data={k: str(v) for k, v in payload.items()},
                        android=android_config,
                        token=dev.fcm_token,
                    )
                    messaging.send(msg)
                    sent_count += 1
                except Exception as e:
                    logger.warning("Failed to deliver RBP FCM push to device %s: %s", dev.id, e)

        # 2. Dispatch Telegram Bot Alert (routes to RBP Signals topic)
        tg_sent = await TelegramNotifier.send_html(
            tg_html,
            thread_id=TelegramNotifier.get_rbp_thread_id(),
        )
        payload["telegram_sent"] = tg_sent

        status_val = (
            "SENT"
            if ((devices and sent_count > 0) or tg_sent)
            else ("SENT_SIMULATED" if devices else "PENDING_NO_DEVICES")
        )

        notif_rec = Notification(
            analysis_id=None,
            user_id=user_id,
            channel="fcm+telegram" if tg_sent else "fcm",
            title=title,
            body=body,
            payload=payload,
            sent_at=now if (devices or tg_sent) else None,
            status=status_val,
            created_at=now,
        )
        self.db.add(notif_rec)
        await self.db.commit()
        await self.db.refresh(notif_rec)

        logger.info(
            "Dispatched RBP notification %s [%s %s %s] (FCM=%s/%s, Telegram=%s)",
            notif_rec.id,
            sym,
            var_upper,
            event_type,
            sent_count,
            len(devices),
            tg_sent,
        )
        return NotificationRead.model_validate(notif_rec)

    async def dispatch_judas_false_move_alert(
        self,
        symbol: str,
        profile_type: str,
        profile_title: str,
        summary: str,
        current_session: str,
        midnight_open: Optional[float] = None,
        sweep_price: Optional[float] = None,
        user_id: int = 1,
    ) -> Optional[NotificationRead]:
        """
        Stage 1 Judas Swing / Manipulation alert:
        Notifies FCM + Telegram as soon as a False Move (run above/below 00:00 NY Open
        or session H/L sweep) forms, before MSS + FVG/OB entry triggers.
        """
        from app.services.notifications.telegram_service import TelegramNotifier
        from zoneinfo import ZoneInfo

        sym = symbol.upper()
        now = datetime.now(timezone.utc)
        now_ny = now.astimezone(ZoneInfo("America/New_York"))
        day_key = now_ny.strftime("%Y-%m-%d")
        dedup_key = f"JUDAS_FALSE_MOVE:{sym}:{profile_type}:{day_key}"

        cutoff = now - timedelta(hours=12)
        dedup_stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= cutoff,
            )
            .order_by(desc(Notification.created_at))
        )
        recent_res = await self.db.execute(dedup_stmt)
        for n in recent_res.scalars().all():
            if (n.payload or {}).get("dedup_key") == dedup_key:
                return None

        title = f"⚡ JUDAS FALSE MOVE • {sym}"
        body = f"{profile_title} ({current_session}). {summary}"
        import html as _html
        open_str = f"<code>{midnight_open:.4f}</code>" if midnight_open is not None else "N/A"
        sweep_str = f"<code>{sweep_price:.4f}</code>" if sweep_price is not None else "N/A"
        tg_html = (
            f"⚡ <b>JUDAS FALSE MOVE FORMED • {_html.escape(sym)}</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"<b>Setup:</b> {_html.escape(profile_title)}\n"
            f"<b>Session:</b> {_html.escape(current_session)}\n"
            f"<b>00:00 NY Open:</b> {open_str} · <b>Sweep:</b> {sweep_str}\n"
            f"<b>Next Step:</b> Watch 15m/5m/1m for MSS + FVG/OB Retrace\n"
            f"<i>{now_ny.strftime('%Y-%m-%d %H:%M %Z')} • {now.strftime('%H:%M UTC')}</i>"
        )

        payload = {
            "type": "JUDAS_FALSE_MOVE",
            "dedup_key": dedup_key,
            "symbol": sym,
            "profile_type": profile_type,
            "current_session": current_session,
            "timestamp_utc": now.isoformat(),
        }

        dev_stmt = select(Device).where(Device.user_id == user_id)
        dev_res = await self.db.execute(dev_stmt)
        devices = dev_res.scalars().all()

        fb_app = _get_firebase_app()
        sent_count = 0
        if fb_app and devices:
            android_config = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    priority="max",
                    default_vibrate_timings=True,
                    channel_id="forex_ai_alerts",
                    icon="ic_stat_notification",
                    color="#AB47BC",
                ),
            )
            for dev in devices:
                try:
                    msg = messaging.Message(
                        notification=messaging.Notification(title=title, body=body),
                        data={k: str(v) for k, v in payload.items()},
                        android=android_config,
                        token=dev.fcm_token,
                    )
                    messaging.send(msg)
                    sent_count += 1
                except Exception as e:
                    logger.warning("Failed to deliver Judas False Move FCM to device %s: %s", dev.id, e)

        tg_sent = await TelegramNotifier.send_html(
            tg_html,
            thread_id=TelegramNotifier.get_profile_thread_id(),
        )
        payload["telegram_sent"] = tg_sent

        status_val = (
            "SENT"
            if ((devices and sent_count > 0) or tg_sent)
            else ("SENT_SIMULATED" if devices else "PENDING_NO_DEVICES")
        )
        notif_rec = Notification(
            analysis_id=None,
            user_id=user_id,
            channel="fcm+telegram" if tg_sent else "fcm",
            title=title,
            body=body,
            payload=payload,
            sent_at=now if (devices or tg_sent) else None,
            status=status_val,
            created_at=now,
        )
        self.db.add(notif_rec)
        await self.db.commit()
        await self.db.refresh(notif_rec)
        return NotificationRead.model_validate(notif_rec)

    async def dispatch_session_alarm(
        self,
        alarm_key: str,
        title: str,
        body: str,
        tg_html: str,
        symbols: Optional[List[str]] = None,
        user_id: int = 1,
    ) -> Optional[NotificationRead]:
        """
        Dispatches a session-open / Judas Swing alarm to FCM + Telegram
        (deduplicated per day by alarm_key).
        """
        from app.services.notifications.telegram_service import TelegramNotifier

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=12)
        dedup_stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= cutoff,
            )
            .order_by(desc(Notification.created_at))
        )
        recent_res = await self.db.execute(dedup_stmt)
        for n in recent_res.scalars().all():
            if (n.payload or {}).get("alarm_key") == alarm_key:
                return None

        payload = {
            "type": "SESSION_ALARM",
            "alarm_key": alarm_key,
            "symbols": ",".join(symbols or []),
            "timestamp_utc": now.isoformat(),
        }

        dev_stmt = select(Device).where(Device.user_id == user_id)
        dev_res = await self.db.execute(dev_stmt)
        devices = dev_res.scalars().all()

        fb_app = _get_firebase_app()
        sent_count = 0
        if fb_app and devices:
            android_config = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    sound="default",
                    priority="max",
                    default_vibrate_timings=True,
                    channel_id="forex_ai_alerts",
                    icon="ic_stat_notification",
                    color="#3B82F6",
                ),
            )
            for dev in devices:
                try:
                    msg = messaging.Message(
                        notification=messaging.Notification(title=title, body=body),
                        data={k: str(v) for k, v in payload.items()},
                        android=android_config,
                        token=dev.fcm_token,
                    )
                    messaging.send(msg)
                    sent_count += 1
                except Exception as e:
                    logger.warning("Failed to deliver session alarm FCM to device %s: %s", dev.id, e)

        tg_sent = await TelegramNotifier.send_html(
            tg_html,
            thread_id=TelegramNotifier.get_profile_thread_id(),
        )
        payload["telegram_sent"] = tg_sent

        status_val = (
            "SENT"
            if ((devices and sent_count > 0) or tg_sent)
            else ("SENT_SIMULATED" if devices else "PENDING_NO_DEVICES")
        )
        notif_rec = Notification(
            analysis_id=None,
            user_id=user_id,
            channel="fcm+telegram" if tg_sent else "fcm",
            title=title,
            body=body,
            payload=payload,
            sent_at=now if (devices or tg_sent) else None,
            status=status_val,
            created_at=now,
        )
        self.db.add(notif_rec)
        await self.db.commit()
        await self.db.refresh(notif_rec)
        return NotificationRead.model_validate(notif_rec)

    async def get_notifications(
        self,
        user_id: int = 1,
        limit: int = 50,
        offset: int = 0,
    ) -> List[NotificationRead]:
        """
        Retrieves paginated notifications for the mobile client.
        """
        stmt = (
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(desc(Notification.created_at))
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(stmt)
        notifications = result.scalars().all()
        return [NotificationRead.model_validate(n) for n in notifications]
