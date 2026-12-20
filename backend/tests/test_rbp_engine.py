from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
import pytest

from app.schemas.notification import DeviceRegistrationRequest
from app.schemas.rbp import MSNRKeyLevelType, RBPVariant
from app.services.notifications.notification_service import NotificationService
from app.services.rbp.rbp_engine import RBPEngine, _Bar


def _make_bars(specs, start_dt, step_hours=24):
    bars = []
    for i, (o, h, l, c) in enumerate(specs):
        bars.append(
            _Bar(
                timestamp_utc=start_dt + timedelta(hours=i * step_hours),
                open=float(o),
                high=float(h),
                low=float(l),
                close=float(c),
            )
        )
    return bars


def test_drd_bullish_rejection_with_4h_and_2h_bo():
    base_dt = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
    # Build Daily bars with a Classic V trough around 43,035 (like the BTC example images)
    # followed by a Daily candle that wicks below 43,035 and closes back above it ("Daily rejected daily").
    daily_specs = [
        (46000, 46200, 44800, 45000),
        (45000, 45200, 43000, 43035),  # Classic V trough (close=43035, low=43000)
        (43035, 45800, 43020, 45500),  # Bounce up
        (45500, 45900, 44500, 44800),  # Pullback
        (44800, 45000, 43900, 44100),
        (44100, 46200, 42400, 45900),  # Daily Rejected Daily: wicked to 42400, closed 45900!
    ]
    bars_1d = _make_bars(daily_specs, base_dt, step_hours=24)

    # 4H bars inside the rejection showing a 4H BO above 45,500
    h4_start = bars_1d[-1].timestamp_utc
    h4_specs = [
        (44100, 44300, 42400, 43500),
        (43500, 44800, 43400, 44600),
        (44600, 45500, 44400, 45100),
        (45100, 45400, 44700, 44900),
        (44900, 45300, 44600, 45000),
        (45000, 46400, 44950, 46100),  # 4H BO above 45500!
    ]
    bars_4h = _make_bars(h4_specs, h4_start, step_hours=4)

    res = RBPEngine.evaluate_from_bars(
        symbol="BTCUSD",
        bars_by_tf={"1d": bars_1d, "4h": bars_4h, "1h": [], "15m": []},
        current_price=43800.0,
        pip_size=1.0,
    )

    drd = next(v for v in res.variants if v.variant == RBPVariant.DRD)
    assert drd.rejection_detected is True
    assert drd.rejection_direction == "BULLISH"
    assert drd.rejected_key_level is not None
    assert drd.rejected_key_level.level_type in {MSNRKeyLevelType.V_SHAPE, MSNRKeyLevelType.QM, MSNRKeyLevelType.RBS}
    assert drd.confirmed_bo is not None
    assert drd.confirmed_bo.timeframe == "4h"
    assert drd.signal is not None
    assert drd.signal.action == "BUY"
    assert drd.signal.bo_timeframe == "4H BO"


def test_4r4_bearish_rejection_with_15m_bo():
    base_dt = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
    # 4H bars with Classic A peak at 2660, then 4H candle wicking above 2660 and closing below
    h4_specs = [
        (2630, 2645, 2628, 2642),
        (2642, 2665, 2640, 2660),  # Classic A peak (close=2660, high=2665)
        (2660, 2661, 2640, 2644),
        (2644, 2652, 2638, 2646),
        (2646, 2650, 2642, 2648),
        (2648, 2672, 2640, 2643),  # 4R4: wicked to 2672, closed back at 2643!
    ]
    bars_4h = _make_bars(h4_specs, base_dt, step_hours=4)

    m15_start = bars_4h[-1].timestamp_utc
    m15_specs = [
        (2648, 2672, 2647, 2665),
        (2665, 2668, 2655, 2658),
        (2658, 2662, 2652, 2654),
        (2654, 2657, 2650, 2653),
        (2653, 2655, 2648, 2650),
        (2650, 2651, 2640, 2642),  # 15m BO below 2648!
    ]
    bars_15m = _make_bars(m15_specs, m15_start, step_hours=0.25)

    res = RBPEngine.evaluate_from_bars(
        symbol="XAUUSD",
        bars_by_tf={"1d": [], "4h": bars_4h, "1h": [], "15m": bars_15m},
        current_price=2655.0,
        pip_size=0.01,
    )

    r4r = next(v for v in res.variants if v.variant == RBPVariant.R4R)
    assert r4r.rejection_detected is True
    assert r4r.rejection_direction == "BEARISH"
    assert r4r.confirmed_bo is not None
    assert r4r.confirmed_bo.timeframe == "15m"
    assert r4r.signal is not None
    assert r4r.signal.action == "SELL"
    assert r4r.signal.bo_timeframe == "15M BO"


@pytest.mark.asyncio
async def test_rbp_fcm_and_telegram_notifications(db_session):
    svc = NotificationService(db_session)
    await svc.register_device(
        DeviceRegistrationRequest(
            fcm_token="rbp-device-token-1",
            device_platform="android",
            user_id=1,
        )
    )

    with patch(
        "app.services.notifications.telegram_service.TelegramNotifier.send_message",
        new=AsyncMock(return_value=True),
    ) as mock_tg:
        # Stage 1: Key Level Rejected (DRD)
        n1 = await svc.dispatch_rbp_alert(
            symbol="EURUSD",
            stage="KEY_LEVEL_REJECTED",
            variant="DRD",
            direction="BULLISH",
            key_level_type="V_SHAPE",
            key_level_price=1.0820,
            ltf_bo_options=["4H BO", "2H BO"],
        )
        assert n1 is not None
        assert "KEY LEVEL REJECTED" in n1.title
        assert "DRD" in n1.title
        assert n1.payload["type"] == "RBP_KEY_LEVEL_REJECTED"
        assert n1.payload["telegram_sent"] is True

        # Stage 2: BO Formed -> Reminds user which model (DRD / WRW / 4R4) formed BO
        n2 = await svc.dispatch_rbp_alert(
            symbol="EURUSD",
            stage="BO_FORMED",
            variant="DRD",
            direction="BULLISH",
            key_level_type="V_SHAPE",
            key_level_price=1.0820,
            bo_timeframe="4H BO",
            bo_level=1.0895,
        )
        assert n2 is not None
        assert "BO FORMED" in n2.title
        assert "DRD" in n2.title
        assert "4H BO" in n2.title
        assert "Reminder: DRD" in n2.body
        assert n2.payload["type"] == "RBP_BO_FORMED"
        assert mock_tg.await_count == 2
