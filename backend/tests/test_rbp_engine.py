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
        "app.services.notifications.telegram_service.TelegramNotifier.send_html",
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


def test_unclosed_daily_and_weekly_candles_are_not_rejected():
    base_dt = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
    daily_specs = [
        (7400, 7450, 7350, 7380),
        (7380, 7400, 7250, 7269),  # Classic V support @ 7269
        (7269, 7360, 7265, 7340),  # Bounce up (A_SHAPE close=7340)
        (7340, 7342, 7300, 7320),
        (7320, 7325, 7295, 7310),  # Quiet closed bar (no sweep of 7269 or 7340)
        (7310, 7355, 7230, 7345),  # Today's forming Daily bar (2026-12-15) — NOT closed yet!
    ]
    bars_1d = _make_bars(daily_specs, base_dt, step_hours=24)

    # Evaluate BEFORE 2026-12-16 00:00 UTC (the forming daily candle has NOT finished)
    now_before_close = datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)
    res_open = RBPEngine.evaluate_from_bars(
        symbol="STPRNG",
        bars_by_tf={"1d": bars_1d, "4h": [], "1h": [], "15m": []},
        current_price=7345.0,
        pip_size=0.1,
        now_utc=now_before_close,
    )
    drd_open = next(v for v in res_open.variants if v.variant == RBPVariant.DRD)
    assert drd_open.rejection_detected is False

    # Evaluate AFTER 2026-12-16 00:00 UTC (now the daily candle IS completely closed)
    now_after_close = datetime(2026, 12, 16, 0, 5, tzinfo=timezone.utc)
    res_closed = RBPEngine.evaluate_from_bars(
        symbol="STPRNG",
        bars_by_tf={"1d": bars_1d, "4h": [], "1h": [], "15m": []},
        current_price=7345.0,
        pip_size=0.1,
        now_utc=now_after_close,
    )
    drd_closed = next(v for v in res_closed.variants if v.variant == RBPVariant.DRD)
    assert drd_closed.rejection_detected is True


@pytest.mark.asyncio
async def test_telegram_bot_commands_menu_and_handlers():
    from app.services.notifications.telegram_bot_worker import BOT_COMMANDS, TelegramBotCommandWorker

    names = [c["command"] for c in BOT_COMMANDS]
    assert set(names) == {"rbp", "profile", "news", "session", "gold", "silver", "pairs", "status"}

    worker = TelegramBotCommandWorker()
    help_msg = await worker.handle_command("/help")
    assert "/rbp" in help_msg
    assert "/profile" in help_msg
    assert "/news" in help_msg

    sess_msg = await worker.handle_command("/session")
    assert "MARKET SESSION" in sess_msg

    status_msg = await worker.handle_command("/status")
    assert "RBP Monitor" in status_msg


@pytest.mark.asyncio
async def test_telegram_topic_thread_routing(db_session, monkeypatch):
    from app.services.notifications.telegram_service import TelegramNotifier

    monkeypatch.setenv("TELEGRAM_RBP_THREAD_ID", "4")
    monkeypatch.setenv("TELEGRAM_PROFILE_THREAD_ID", "2")
    assert TelegramNotifier.get_rbp_thread_id() == 4
    assert TelegramNotifier.get_profile_thread_id() == 2

    svc = NotificationService(db_session)
    with patch(
        "app.services.notifications.telegram_service.TelegramNotifier.send_html",
        new=AsyncMock(return_value=True),
    ) as mock_send:
        await svc.dispatch_rbp_alert(
            symbol="XAUUSD",
            stage="KEY_LEVEL_REJECTED",
            variant="DRD",
            direction="BEARISH",
            key_level_type="A_SHAPE",
            key_level_price=3694.82,
        )
        assert mock_send.call_args.kwargs["thread_id"] == 4

        await svc.evaluate_and_dispatch(
            {
                "symbol": "XAUUSD",
                "timeframe": "15m",
                "state": "VALID_SETUP",
                "summary": "NY sweep confirmed",
                "trade_setup": {
                    "action": "SELL",
                    "grade": "Grade A+",
                    "entry_price": 3690.0,
                    "stop_loss": 3700.0,
                    "take_profit_1": 3670.0,
                    "take_profit_2": 3650.0,
                    "risk_reward": 2.0,
                    "trigger_rule": "15m BO+MSS",
                    "current_session": "NEW YORK",
                    "profile_type": "NY_REVERSAL_BEARISH",
                },
            },
            config=None,
        )
        assert mock_send.call_args.kwargs["thread_id"] == 2


def test_ict_judas_swing_midnight_ny_open_and_london_window():
    from app.services.daily_profile.daily_profile_engine import DailyProfileEngine

    # 2026-12-21 09:00 UTC == 04:00 AM New York (EST, UTC-5) -> inside 03:00-05:00 NY Judas Window
    ny_midnight_utc = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)  # 00:00 NY
    # Candles: open at 2650 (00:00 NY), sweep down to 2635, then MSS above 2655!
    bars = _make_bars(
        [
            (2650, 2654, 2648, 2651),  # 00:00 NY open = 2650
            (2651, 2653, 2642, 2644),
            (2644, 2646, 2635, 2640),  # Judas false bearish move below 2650
            (2640, 2658, 2639, 2656),  # Bullish MSS above 2654
            (2656, 2662, 2653, 2660),
        ],
        ny_midnight_utc,
        step_hours=1,
    )
    now_utc = datetime(2026, 12, 21, 9, 15, tzinfo=timezone.utc)  # 04:15 AM NY
    res = DailyProfileEngine.evaluate_profile(
        symbol="XAUUSD",
        candles_today=bars,
        current_price=2660.0,
        pip_size=0.01,
        now_utc=now_utc,
    )
    assert "NY Midnight Open (00:00 NY)" in res.key_levels
    assert res.key_levels["NY Midnight Open (00:00 NY)"] == 2650.0
    assert res.signal is not None
    assert res.signal.action == "BUY"
    assert "00:00 NY Open" in res.signal.trigger_rule


def test_per_pair_window_xauusd_vs_usdcad_and_rollover():
    from app.services.daily_profile.daily_profile_engine import DailyProfileEngine

    # 2026-12-21 13:35 UTC == 08:35 AM NY (EST) -> COMEX Gold for XAUUSD, US/CAD Macro for USDCAD
    ny_open_utc = datetime(2026, 12, 21, 13, 35, tzinfo=timezone.utc)
    xau_res = DailyProfileEngine.evaluate_profile("XAUUSD", [], 2650.0, 0.01, now_utc=ny_open_utc)
    cad_res = DailyProfileEngine.evaluate_profile("USDCAD", [], 1.3850, 0.0001, now_utc=ny_open_utc)
    assert xau_res.market_open is True
    assert "COMEX GOLD" in xau_res.current_session
    assert cad_res.market_open is True
    assert "US/CAD MACRO" in cad_res.current_session

    # 2026-12-21 22:15 UTC == 17:15 NY (EST) -> Metals Rollover Break, Crypto still 24/7 open
    rollover_utc = datetime(2026, 12, 21, 22, 15, tzinfo=timezone.utc)
    xau_roll = DailyProfileEngine.evaluate_profile("XAUUSD", [], 2650.0, 0.01, now_utc=rollover_utc)
    btc_roll = DailyProfileEngine.evaluate_profile("BTCUSD", [], 95000.0, 0.01, now_utc=rollover_utc)
    assert xau_roll.market_open is False
    assert "ROLLOVER BREAK" in xau_roll.current_session
    assert xau_roll.signal is None
    assert btc_roll.market_open is True


def test_judas_swing_5m_mss_and_fvg_retrace_entry():
    from app.services.daily_profile.daily_profile_engine import DailyProfileEngine

    ny_midnight_utc = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)  # 00:00 NY
    htf_bars = _make_bars(
        [
            (2650, 2654, 2648, 2651),
            (2651, 2653, 2642, 2644),
            (2644, 2646, 2635, 2640),
            (2640, 2658, 2639, 2656),
        ],
        ny_midnight_utc,
        step_hours=1,
    )
    # 5m candles: sweep below 2650, MSS above 2649 with Bullish FVG [2648, 2652], then retrace to 2650!
    ltf_5m_bars = _make_bars(
        [
            (2650, 2651, 2645, 2646),
            (2646, 2649, 2635, 2638),  # Judas sweep low
            (2638, 2648, 2637, 2647),  # c[i-1] high = 2648
            (2647, 2657, 2646, 2656),  # MSS displacement above 2649
            (2656, 2659, 2652, 2658),  # c[i+1] low = 2652 -> FVG [2648, 2652]
            (2658, 2658, 2649.5, 2651),  # Retrace back into FVG [2648, 2652]
        ],
        datetime(2026, 12, 21, 8, 30, tzinfo=timezone.utc),
        step_hours=0,
    )
    # Fix 5-minute spacing on ltf_5m_bars
    for idx, b in enumerate(ltf_5m_bars):
        b.timestamp_utc = datetime(2026, 12, 21, 8, 30, tzinfo=timezone.utc) + timedelta(minutes=5 * idx)

    now_utc = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)  # 04:00 AM NY
    res = DailyProfileEngine.evaluate_profile(
        symbol="XAUUSD",
        candles_today=htf_bars,
        current_price=2651.0,
        pip_size=0.01,
        now_utc=now_utc,
        ltf_candles=ltf_5m_bars,
        ltf_timeframe="5m",
    )
    assert res.fvg_low == 2648.0
    assert res.fvg_high == 2652.0
    assert res.entry_timeframe == "5m"
    assert res.signal is not None
    assert res.signal.action == "BUY"
    assert res.signal.entry_price == 2650.0
    assert "FVG Retrace" in res.signal.trigger_rule
