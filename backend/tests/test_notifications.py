import pytest
from datetime import datetime, timezone
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.core.database import get_db
from app.schemas.notification import DeviceRegistrationRequest, NotificationRuleConfig
from app.services.notifications import NotificationService

@pytest.mark.asyncio
async def test_device_registration_and_notification_dispatch(db_session):
    svc = NotificationService(db_session)

    # 1. Register device
    dev_req = DeviceRegistrationRequest(
        fcm_token="sample-fcm-token-12345",
        device_platform="android",
        user_id=1,
    )
    dev = await svc.register_device(dev_req)
    assert dev.id is not None
    assert dev.fcm_token == "sample-fcm-token-12345"

    # 2. Case A: NO_SETUP -> Notification should NOT be dispatched
    no_setup_alert = {
        "id": 101,
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "state": "NO_SETUP",
        "summary": "No conditions met.",
    }
    notif_none = await svc.evaluate_and_dispatch(no_setup_alert, user_id=1)
    assert notif_none is None

    # 3. Case B: VALID_SETUP -> Notification should be dispatched
    valid_alert = {
        "id": 102,
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "state": "VALID_SETUP",
        "summary": "Valid setup confirmed for Gold.",
    }
    cfg = NotificationRuleConfig(notify_on_signal=True, cooldown_minutes=15, symbols_whitelist=["XAUUSD"])
    notif = await svc.evaluate_and_dispatch(valid_alert, user_id=1, config=cfg)
    assert notif is not None
    assert notif.status in ["SENT", "SENT_SIMULATED"]
    assert "XAUUSD" in notif.title

    # 4. Deduplication: immediate duplicate should be suppressed
    duplicate_notif = await svc.evaluate_and_dispatch(valid_alert, user_id=1, config=cfg)
    assert duplicate_notif is None

@pytest.mark.asyncio
async def test_notification_api_endpoints(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Register device
            reg_res = await client.post(
                "/api/v1/devices/register",
                json={
                    "fcm_token": "client-token-abc-987",
                    "device_platform": "ios",
                    "user_id": 1,
                }
            )
            assert reg_res.status_code == 200
            assert reg_res.json()["device_platform"] == "ios"

            # Query settings
            settings_res = await client.get("/api/v1/notifications/settings")
            assert settings_res.status_code == 200
            assert settings_res.json()["notify_on_signal"] is True

            # Trigger test dispatch
            dispatch_res = await client.post("/api/v1/notifications/test-dispatch?symbol=XAUUSD")
            assert dispatch_res.status_code == 200
            data = dispatch_res.json()
            assert data is not None
            assert data["status"] in ["SENT", "SENT_SIMULATED"]

            # Get notification logs
            list_res = await client.get("/api/v1/notifications")
            assert list_res.status_code == 200
            assert len(list_res.json()) >= 1
    finally:
        app.dependency_overrides.clear()

@pytest.mark.asyncio
async def test_trade_lifecycle_notifications(db_session):
    svc = NotificationService(db_session)

    # 1. Register device
    await svc.register_device(DeviceRegistrationRequest(
        fcm_token="lifecycle-device-token",
        device_platform="android",
        user_id=1,
    ))

    # 2. Test Lifecycle Event: ENTRY_FILLED
    n_fill = await svc.dispatch_trade_lifecycle_update(
        symbol="XAUUSD",
        event_type="ENTRY_FILLED",
        price=2650.0,
        action="BUY LIMIT",
        user_id=1,
    )
    assert n_fill is not None
    assert "ORDER FILLED" in n_fill.title

    # 3. Test Lifecycle Event: TP1_HIT_MOVE_TO_BE
    n_tp1 = await svc.dispatch_trade_lifecycle_update(
        symbol="XAUUSD",
        event_type="TP1_HIT_MOVE_TO_BE",
        price=2665.0,
        user_id=1,
    )
    assert n_tp1 is not None
    assert "MOVE SL TO BREAK-EVEN" in n_tp1.title

    # 4. Test Lifecycle Event: SETUP_CANCELLED
    n_cancel = await svc.dispatch_trade_lifecycle_update(
        symbol="XAUUSD",
        event_type="SETUP_CANCELLED",
        price=2640.0,
        user_id=1,
    )
    assert n_cancel is not None
    assert "CANCELLED" in n_cancel.title
