from typing import List, Optional, Any
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone

from app.core.database import get_db
from app.services.notifications.notification_service import NotificationService
from app.schemas.notification import (
    DeviceRegistrationRequest,
    DeviceRead,
    NotificationRead,
    NotificationRuleConfig,
)
from app.models.notification import Device

router = APIRouter(tags=["Notifications & Devices"])

@router.post("/devices/register", response_model=DeviceRead)
async def register_device(
    request: DeviceRegistrationRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Registers or updates an FCM device push token from the mobile application.
    """
    service = NotificationService(db)
    return await service.register_device(request)

@router.get("/notifications", response_model=List[NotificationRead])
async def get_notifications(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """
    Queries past notification logs and dispatch statuses.
    """
    service = NotificationService(db)
    return await service.get_notifications(user_id=1, limit=limit, offset=offset)

@router.get("/notifications/status")
async def get_notification_system_status(db: AsyncSession = Depends(get_db)):
    """
    Returns Firebase Admin SDK initialization status and device count.
    """
    from app.services.notifications.notification_service import _get_firebase_app
    from sqlalchemy import select, func

    fb_app = _get_firebase_app()
    stmt = select(func.count(Device.id))
    res = await db.execute(stmt)
    active_devices = res.scalar() or 0

    return {
        "firebase_initialized": fb_app is not None,
        "active_devices_count": active_devices,
        "project_id": fb_app.project_id if fb_app else None,
        "mode": "LIVE_FCM" if fb_app else "SIMULATED (Set FIREBASE_SERVICE_ACCOUNT_BASE64 on Railway)",
    }

@router.get("/notifications/settings", response_model=NotificationRuleConfig)
async def get_notification_settings():
    """
    Returns current notification rule configuration.
    """
    return NotificationService.DEFAULT_CONFIG

@router.post("/notifications/settings", response_model=NotificationRuleConfig)
async def update_notification_settings(config: NotificationRuleConfig):
    """
    Updates notification rule configuration.
    """
    NotificationService.DEFAULT_CONFIG = config
    return NotificationService.DEFAULT_CONFIG

@router.post("/notifications/test-dispatch", response_model=Optional[NotificationRead])
async def test_notification_dispatch(
    symbol: str = "XAUUSD",
    timeframe: str = "15m",
    db: AsyncSession = Depends(get_db),
):
    """
    Triggers a test decoupled dispatch to registered mobile devices.
    """
    service = NotificationService(db)
    dummy_alert = {
        "id": 99999,
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "state": "VALID_SETUP",
        "summary": f"Test alert: Signal criteria met on {symbol.upper()} ({timeframe}).",
    }
    cfg = NotificationService.DEFAULT_CONFIG.model_copy()
    cfg.cooldown_minutes = 0
    return await service.evaluate_and_dispatch(dummy_alert, user_id=1, config=cfg)


@router.post("/notifications/test-telegram-topics")
async def test_telegram_topics():
    """
    Sends a test message to both Telegram Forum Topics:
      - RBP Signals (TELEGRAM_RBP_THREAD_ID)
      - Daily Profile & News (TELEGRAM_PROFILE_THREAD_ID)
    """
    from app.services.notifications.telegram_service import TelegramNotifier

    rbp_tid = TelegramNotifier.get_rbp_thread_id()
    prof_tid = TelegramNotifier.get_profile_thread_id()

    rbp_res = await TelegramNotifier.send_html_detailed(
        "🔔 <b>TEST • RBP SIGNALS PAGE</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"Routed to Topic Thread ID: <code>{rbp_tid}</code>",
        thread_id=rbp_tid,
    )
    prof_res = await TelegramNotifier.send_html_detailed(
        "📈 <b>TEST • DAILY PROFILE &amp; NEWS PAGE</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"Routed to Topic Thread ID: <code>{prof_tid}</code>",
        thread_id=prof_tid,
    )
    return {
        "telegram_configured": TelegramNotifier.is_configured(),
        "rbp_thread_id": rbp_tid,
        "rbp_sent": rbp_res.get("ok", False),
        "rbp_detail": rbp_res,
        "profile_thread_id": prof_tid,
        "profile_sent": prof_res.get("ok", False),
        "profile_detail": prof_res,
    }
