from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any, Tuple
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

NY_TZ = ZoneInfo("America/New_York")

from app.models.instrument import Instrument
from app.models.candle import Candle
from app.schemas.daily_profile import (
    DailyProfileResponse,
    DailyProfileType,
    JudasStep,
    ProfilePhase,
    SessionBox,
    ProfileSignal,
)

class DailyProfileEngine:
    """
    ICT / Smart Money Concepts (SMC) Daily Session Profiles Engine.
    Models the daily market cycle across Asia, London, and New York sessions:
    - Asia: Accumulation / Initial Range
    - London: Manipulation (Judas Swing) or Trend Expansion
    - New York: The Major Decisive Session (NY Reversal, NY Continuation, NY Manipulation)
    """

    def __init__(self, db: Optional[AsyncSession] = None):
        self.db = db

    @staticmethod
    def _get_utc_now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _get_asset_profile_meta(symbol: str, pip_size: float) -> Tuple[str, float, str]:
        """Returns (asset_class, sl_buffer, session_note) tailored to each instrument type."""
        sym = symbol.upper()
        if sym.startswith(("XAU", "XPT", "XPD")):
            return (
                "METALS",
                1.50,
                "Metals (Gold): 00:00 NY Open · London 03:00 NY · COMEX Gold 08:20 NY · Rollover 17:00-18:00 NY",
            )
        if sym.startswith("XAG"):
            return (
                "METALS",
                0.15,
                "Metals (Silver): 00:00 NY Open · London 03:00 NY · COMEX Open 08:20 NY · Rollover 17:00-18:00 NY",
            )
        if sym.startswith(("BTC", "ETH")):
            return (
                "CRYPTO",
                15.0,
                "Crypto 24/7: 00:00 NY Open · London 03:00 NY · NY Equity/ETF Open 09:30 NY",
            )
        if sym.startswith(("R_", "1HZ", "JD", "STPRNG")):
            return (
                "SYNTHETIC",
                max(pip_size * 15, 0.01),
                "Synthetic 24/7: Continuous ticks · Follows 00:00 NY, London 03:00 NY & NY 07:00 NY cycles",
            )
        if "CAD" in sym:
            return (
                "FOREX",
                pip_size * 15,
                "CAD/FX: 00:00 NY Open · London 03:00-08:00 NY · US/CAD Macro 08:30 NY · London Fix 11:00 NY",
            )
        return (
            "FOREX",
            pip_size * 15,
            "FX Major: 00:00 NY Open · London 03:00-08:00 NY · NY Open 07:00-16:00 NY (Overlap 07:00-11:00 NY)",
        )

    @staticmethod
    def _check_market_open_and_window(
        symbol: str,
        asset_class: str,
        now_ny: datetime,
        base_session: str,
    ) -> Tuple[bool, str]:
        """Returns (is_market_open, pair_specific_session_label) for the instrument."""
        sym = symbol.upper()
        wd = now_ny.weekday()  # 0=Mon .. 4=Fri, 5=Sat, 6=Sun
        h = now_ny.hour
        m = now_ny.minute

        if asset_class in ("CRYPTO", "SYNTHETIC"):
            return True, base_session

        # Forex & Metals weekend closure: Fri 17:00 NY -> Sun 17:00/18:00 NY
        if wd == 5 or (wd == 4 and h >= 17) or (wd == 6 and (h < 17 or (asset_class == "METALS" and h < 18))):
            return False, "WEEKEND CLOSED"

        # Metals daily COMEX/spot rollover pause: 17:00-18:00 NY
        if asset_class == "METALS" and h == 17:
            return False, "ROLLOVER BREAK (17:00-18:00 NY)"

        # Pair-specific high-liquidity NY sub-windows
        if asset_class == "METALS" and ((h == 8 and m >= 20) or h == 9):
            return True, f"{base_session} · COMEX GOLD"
        if "CAD" in sym and ((h == 8 and m >= 30) or h == 9):
            return True, f"{base_session} · US/CAD MACRO"

        return True, base_session

    @staticmethod
    def _detect_fvg_or_ob_entry(
        candles: List[Any],
        direction: str,
        start_idx: int = 0,
        mss_idx: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        ICT Judas Swing PDF Entry Rule:
        After MSS, locate the Fair Value Gap (FVG) created by the MSS impulse
        and/or the Order Block (OB = last opposite candle immediately before MSS)
        on 15m/5m/1m, and check if price has retraced into that zone.
        """
        if len(candles) < 3:
            return {"found": False, "retraced": False}

        pivot = mss_idx if mss_idx is not None else max(1, start_idx)
        fvg_start = max(1, min(start_idx, pivot - 2))
        fvg_end = min(len(candles) - 1, pivot + 3)
        ob_start = max(0, min(start_idx, pivot - 5))
        ob_end = min(len(candles), pivot + 1)

        fvg_zone: Optional[Tuple[float, float]] = None
        ob_zone: Optional[Tuple[float, float]] = None

        if direction == "BULLISH":
            for i in range(fvg_start, fvg_end):
                prev_high = float(candles[i - 1].high)
                next_low = float(candles[i + 1].low)
                if next_low > prev_high:
                    fvg_zone = (prev_high, next_low)
            # Bullish OB = last bearish candle before the bullish MSS impulse
            for i in range(ob_start, ob_end):
                if float(candles[i].close) < float(candles[i].open):
                    ob_zone = (float(candles[i].low), float(candles[i].high))
        else:
            for i in range(fvg_start, fvg_end):
                prev_low = float(candles[i - 1].low)
                next_high = float(candles[i + 1].high)
                if next_high < prev_low:
                    fvg_zone = (next_high, prev_low)
            # Bearish OB = last bullish candle before the bearish MSS impulse
            for i in range(ob_start, ob_end):
                if float(candles[i].close) > float(candles[i].open):
                    ob_zone = (float(candles[i].low), float(candles[i].high))

        active_zone = fvg_zone or ob_zone
        zone_type = "FVG" if fvg_zone else ("OB" if ob_zone else None)
        if not active_zone:
            return {"found": False, "retraced": False}

        z_low, z_high = active_zone
        last_bar = candles[-1]
        last_low = float(last_bar.low)
        last_high = float(last_bar.high)
        last_close = float(last_bar.close)

        # Check if price retraced into the FVG/OB zone on recent bars after MSS
        recent = candles[max(fvg_start, len(candles) - 4):]
        if direction == "BULLISH":
            retraced = any(float(b.low) <= z_high and float(b.high) >= z_low for b in recent)
            entry_price = round((z_low + z_high) / 2.0, 5)
        else:
            retraced = any(float(b.high) >= z_low and float(b.low) <= z_high for b in recent)
            entry_price = round((z_low + z_high) / 2.0, 5)

        return {
            "found": True,
            "zone_type": zone_type,
            "retraced": retraced,
            "entry_price": entry_price if retraced else round(last_close, 5),
            "fvg_low": round(fvg_zone[0], 5) if fvg_zone else None,
            "fvg_high": round(fvg_zone[1], 5) if fvg_zone else None,
            "ob_low": round(ob_zone[0], 5) if ob_zone else None,
            "ob_high": round(ob_zone[1], 5) if ob_zone else None,
            "last_low": last_low,
            "last_high": last_high,
        }

    @staticmethod
    def _detect_ltf_confirmation(
        ny_candles: List[Any],
        direction: str,
        ltf_label: str = "5m/1m",
    ) -> Tuple[bool, str, Optional[float], Dict[str, Any]]:
        """
        Checks lower-timeframe (5m / 1m / 15m) candles for Market Structure Shift (MSS)
        followed by Fair Value Gap (FVG) or Order Block (OB) retrace per ICT Judas Swing PDF.
        Returns (entry_ready, reason, mss_level, zone_info).
        """
        empty_zone: Dict[str, Any] = {"found": False, "retraced": False}
        if len(ny_candles) < 4:
            return False, f"Awaiting {ltf_label} MSS + FVG/OB", None, empty_zone

        if direction == "BEARISH":
            sweep_idx = max(range(len(ny_candles)), key=lambda i: float(ny_candles[i].high))
            pre_bars = ny_candles[max(0, sweep_idx - 4):sweep_idx + 1]
            post_bars = ny_candles[sweep_idx:]
            if len(post_bars) < 2:
                return False, f"Swept high — awaiting {ltf_label} Bearish MSS", None, empty_zone

            swing_low = min(float(b.low) for b in pre_bars)
            mss_indices = [idx for idx in range(sweep_idx + 1, len(ny_candles)) if float(ny_candles[idx].close) < swing_low]
            if not mss_indices:
                return False, f"Swept high — awaiting {ltf_label} MSS close < {swing_low:.2f}", None, empty_zone

            mss_idx = mss_indices[0]
            zone = DailyProfileEngine._detect_fvg_or_ob_entry(ny_candles, "BEARISH", start_idx=sweep_idx, mss_idx=mss_idx)
            if zone["found"] and zone["retraced"]:
                return True, f"{ltf_label} MSS + {zone['zone_type']} Retrace", swing_low, zone
            if zone["found"]:
                return False, f"{ltf_label} MSS confirmed — awaiting retrace to {zone['zone_type']}", swing_low, zone
            return True, f"{ltf_label} MSS Confirmed", swing_low, empty_zone
        else:
            sweep_idx = min(range(len(ny_candles)), key=lambda i: float(ny_candles[i].low))
            pre_bars = ny_candles[max(0, sweep_idx - 4):sweep_idx + 1]
            post_bars = ny_candles[sweep_idx:]
            if len(post_bars) < 2:
                return False, f"Swept low — awaiting {ltf_label} Bullish MSS", None, empty_zone

            swing_high = max(float(b.high) for b in pre_bars)
            mss_indices = [idx for idx in range(sweep_idx + 1, len(ny_candles)) if float(ny_candles[idx].close) > swing_high]
            if not mss_indices:
                return False, f"Swept low — awaiting {ltf_label} MSS close > {swing_high:.2f}", None, empty_zone

            mss_idx = mss_indices[0]
            zone = DailyProfileEngine._detect_fvg_or_ob_entry(ny_candles, "BULLISH", start_idx=sweep_idx, mss_idx=mss_idx)
            if zone["found"] and zone["retraced"]:
                return True, f"{ltf_label} MSS + {zone['zone_type']} Retrace", swing_high, zone
            if zone["found"]:
                return False, f"{ltf_label} MSS confirmed — awaiting retrace to {zone['zone_type']}", swing_high, zone
            return True, f"{ltf_label} MSS Confirmed", swing_high, empty_zone

    @staticmethod
    def _compute_targets_and_rr(
        action: str,
        entry: float,
        sl: float,
        candidates: List[float],
        min_rr: float = 1.5,
    ) -> Tuple[float, float, float]:
        """
        Ensures TP1 is at least 1.2R away from entry (never a 24-pt scalp on a 1100-pt SL)
        and returns genuine (tp1, tp2, rr).
        """
        risk = max(abs(entry - sl), 1e-6)
        if action == "SELL":
            valid = sorted([c for c in candidates if entry - c >= risk * 1.2], reverse=True)
            tp1 = round(valid[0], 5) if valid else round(entry - risk * 2.0, 5)
            deeper = [c for c in valid if c < tp1 - risk * 0.5]
            tp2 = round(deeper[0], 5) if deeper else round(tp1 - risk * 1.5, 5)
            rr = round((entry - tp1) / risk, 2)
        else:
            valid = sorted([c for c in candidates if c - entry >= risk * 1.2])
            tp1 = round(valid[0], 5) if valid else round(entry + risk * 2.0, 5)
            deeper = [c for c in valid if c > tp1 + risk * 0.5]
            tp2 = round(deeper[0], 5) if deeper else round(tp1 + risk * 1.5, 5)
            rr = round((tp1 - entry) / risk, 2)
        return tp1, tp2, max(rr, min_rr if rr >= min_rr else rr)

    @classmethod
    def evaluate_profile(
        cls,
        symbol: str,
        candles_today: List[Any],
        current_price: float,
        pip_size: float = 0.01,
        now_utc: Optional[datetime] = None,
        ltf_candles: Optional[List[Any]] = None,
        ltf_timeframe: str = "5m",
    ) -> DailyProfileResponse:
        now = now_utc or cls._get_utc_now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        now_ny = now.astimezone(NY_TZ)
        ny_offset = now_ny.utcoffset()
        offset_hours = int(ny_offset.total_seconds() // 3600) if ny_offset else -5

        # ICT Judas Swing & Session Windows (America/New_York DST-aware):
        #   - NY Midnight Open: 00:00 NY time
        #   - Judas Swing Window: 00:00–05:00 AM NY (London Open @ 03:00 AM NY)
        #   - London: 03:00–08:00 NY | New York: 07:00–16:00 NY | Overlap: 07:00–11:00 NY
        is_asia_active = (0 <= now.hour < 7)
        is_judas_window = (0 <= now_ny.hour < 5)
        is_london_active = (3 <= now_ny.hour < 8)
        is_ny_active = (7 <= now_ny.hour < 16)
        is_overlap = (7 <= now_ny.hour < 11)

        lon_start_utc = (3 - offset_hours) % 24
        lon_end_utc = (8 - offset_hours) % 24
        ny_start_utc = (7 - offset_hours) % 24
        ny_end_utc = (16 - offset_hours) % 24

        current_session_name = (
            "LONDON / NY OVERLAP" if is_overlap else
            "NEW YORK" if is_ny_active else
            "LONDON (JUDAS SWING)" if (is_london_active and is_judas_window) else
            "LONDON" if is_london_active else
            "ASIA (JUDAS WINDOW)" if (is_asia_active and is_judas_window) else
            "ASIA" if is_asia_active else "OFF_HOURS"
        )

        # 1. Bucket today's candles into Asia, London (03:00-07:00 NY pre-NY), New York (07:00-16:00 NY),
        # and Judas Swing window (00:00-05:00 AM NY) + NY Midnight Open (00:00 NY).
        asia_candles = []
        london_candles = []
        ny_candles = []
        judas_candles = []
        ny_midnight_open: Optional[float] = None

        for c in candles_today:
            ts = getattr(c, "timestamp_utc", None)
            if not ts:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            ts_ny = ts.astimezone(NY_TZ)
            h_utc = ts.hour
            h_ny = ts_ny.hour

            if 0 <= h_utc < 7:
                asia_candles.append(c)
            if 0 <= h_ny < 5:
                judas_candles.append(c)
                if ny_midnight_open is None:
                    ny_midnight_open = float(c.open)
            if 3 <= h_ny < 7:
                london_candles.append(c)
            if 7 <= h_ny < 16:
                ny_candles.append(c)

        # Helper to compute box stats
        def build_box(name: str, label: str, color: str, start_h: int, end_h: int, is_active: bool, c_list: List[Any]) -> SessionBox:
            is_completed = now.hour >= end_h
            if not c_list:
                return SessionBox(
                    name=name,
                    label=label,
                    color=color,
                    start_utc=f"{start_h:02d}:00",
                    end_utc=f"{end_h:02d}:00",
                    is_active=is_active,
                    is_completed=is_completed,
                )

            high = max(float(c.high) for c in c_list)
            low = min(float(c.low) for c in c_list)
            op = float(c_list[0].open)
            cl = float(c_list[-1].close)
            rng_pts = round(high - low, 5)
            rng_pips = round(rng_pts / pip_size, 1) if pip_size > 0 else 0.0
            mid = round((high + low) / 2.0, 5)

            return SessionBox(
                name=name,
                label=label,
                color=color,
                start_utc=f"{start_h:02d}:00",
                end_utc=f"{end_h:02d}:00",
                is_active=is_active,
                is_completed=is_completed,
                high=high,
                low=low,
                open=op,
                close=cl,
                range_points=rng_pts,
                range_pips=rng_pips,
                equilibrium=mid,
            )

        asia_box = build_box("ASIA", "Asian Accumulation", "amber", 0, 7, is_asia_active, asia_candles)
        london_box = build_box("LONDON", "London (03:00-08:00 NY)", "blue", lon_start_utc, lon_end_utc, is_london_active, london_candles)
        ny_box = build_box("NEW_YORK", "New York (07:00-16:00 NY)", "green", ny_start_utc, ny_end_utc, is_ny_active, ny_candles)

        # 2. Check Inter-Session Sweeps
        if asia_box.high and asia_box.low and london_box.high and london_box.low:
            if london_box.low < asia_box.low:
                london_box.swept_previous = True
                london_box.sweep_target = "SWEPT_ASIA_LOW"
            elif london_box.high > asia_box.high:
                london_box.swept_previous = True
                london_box.sweep_target = "SWEPT_ASIA_HIGH"

        if london_box.high and london_box.low and ny_box.high and ny_box.low:
            if ny_box.high > london_box.high:
                ny_box.swept_previous = True
                ny_box.sweep_target = "SWEPT_LONDON_HIGH"
            elif ny_box.low < london_box.low:
                ny_box.swept_previous = True
                ny_box.sweep_target = "SWEPT_LONDON_LOW"

        # Key levels dictionary for UI display
        key_levels: Dict[str, float] = {}
        if ny_midnight_open is not None:
            key_levels["NY Midnight Open (00:00 NY)"] = round(ny_midnight_open, 5)
        if asia_box.high: key_levels["Asia High (AH)"] = asia_box.high
        if asia_box.low: key_levels["Asia Low (AL)"] = asia_box.low
        if asia_box.equilibrium: key_levels["Asia Mid (50%)"] = asia_box.equilibrium
        if london_box.high: key_levels["London High (LH)"] = london_box.high
        if london_box.low: key_levels["London Low (LL)"] = london_box.low
        if ny_box.high: key_levels["NY High"] = ny_box.high
        if ny_box.low: key_levels["NY Low"] = ny_box.low

        # 3. Pattern Recognition Engine (Identifying the 6 Canonical Profiles from images)
        p_type = DailyProfileType.ACCUMULATION_IN_PROGRESS
        p_title = "Accumulation & Setup Phase"
        p_phase = ProfilePhase.ACCUMULATION
        summary = f"Monitoring Asia ({asia_box.high or 'N/A'} - {asia_box.low or 'N/A'}) and London boundaries for session manipulation."
        signal: Optional[ProfileSignal] = None

        has_asia = bool(asia_box.high and asia_box.low)
        has_london = bool(london_box.high and london_box.low)
        has_ny = bool(ny_box.high and ny_box.low)

        asset_class, sl_buffer, session_note = cls._get_asset_profile_meta(symbol, pip_size)
        market_open, current_session_name = cls._check_market_open_and_window(
            symbol, asset_class, now_ny, current_session_name
        )
        j_high: Optional[float] = max(float(c.high) for c in judas_candles) if judas_candles else None
        j_low: Optional[float] = min(float(c.low) for c in judas_candles) if judas_candles else None
        mss_level: Optional[float] = None
        judas_sweep_dir: Optional[str] = None
        judas_mss_reason: Optional[str] = None
        active_zone_info: Dict[str, Any] = {}

        # Bucket LTF (5m / 1m) candles if supplied, else use intraday candles_today buckets
        ltf_judas_bars: List[Any] = []
        ltf_london_bars: List[Any] = []
        ltf_ny_bars: List[Any] = []
        for lc in (ltf_candles or []):
            lts = getattr(lc, "timestamp_utc", None)
            if not lts:
                continue
            if lts.tzinfo is None:
                lts = lts.replace(tzinfo=timezone.utc)
            lh_ny = lts.astimezone(NY_TZ).hour
            if 0 <= lh_ny < 5:
                ltf_judas_bars.append(lc)
            if 3 <= lh_ny < 7:
                ltf_london_bars.append(lc)
            if 7 <= lh_ny < 16:
                ltf_ny_bars.append(lc)

        eval_judas = ltf_judas_bars if len(ltf_judas_bars) >= 4 else judas_candles
        eval_ny = ltf_ny_bars if len(ltf_ny_bars) >= 4 else ny_candles
        eval_ldn_ny = (ltf_london_bars + ltf_ny_bars) if len(ltf_london_bars) >= 4 else (london_candles + [c for c in ny_candles if c not in london_candles])
        tf_lbl = ltf_timeframe if (ltf_candles and len(ltf_candles) >= 4) else "15m/5m"

        # --- ICT JUDAS SWING (00:00–05:00 AM NY, peak 03:00–05:00 NY London Open) ---
        # Bullish: false bearish move below NY Midnight Open (00:00 NY) + upward MSS + FVG/OB retrace
        # Bearish: false bullish move above NY Midnight Open (00:00 NY) + downward MSS + FVG/OB retrace
        if ny_midnight_open is not None and len(judas_candles) >= 4 and is_judas_window:
            swept_below_midnight = j_low < ny_midnight_open
            swept_above_midnight = j_high > ny_midnight_open

            if swept_below_midnight and current_price > ny_midnight_open:
                judas_sweep_dir = "BULLISH"
                ltf_ok, ltf_reason, swing_lvl, zinfo = cls._detect_ltf_confirmation(eval_judas, "BULLISH", tf_lbl)
                judas_mss_reason = ltf_reason
                active_zone_info = zinfo
                if swing_lvl is not None:
                    mss_level = round(swing_lvl, 5)
                p_type = DailyProfileType.LONDON_MANIPULATION_NY_CONTINUATION_BULLISH
                if ltf_ok:
                    entry_p = zinfo.get("entry_price") if zinfo.get("retraced") else round(current_price, 5)
                    p_title = f"ICT Judas Swing (Bullish • {tf_lbl} Entry)"
                    p_phase = ProfilePhase.DISPLACEMENT
                    sl = round(j_low - sl_buffer, 5)
                    tp1, tp2, rr = cls._compute_targets_and_rr(
                        "BUY", entry_p, sl, [j_high, asia_box.high or j_high]
                    )
                    summary = (
                        f"ICT Judas Swing: False move below NY Midnight Open ({ny_midnight_open:.2f} → {j_low:.2f}) "
                        f"during 00:00-05:00 NY + {ltf_reason}. Entry @ {entry_p:.2f} → {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                    )
                    if rr >= 1.2:
                        signal = ProfileSignal(
                            action="BUY",
                            entry_price=round(entry_p, 5),
                            stop_loss=sl,
                            take_profit_1=tp1,
                            take_profit_2=tp2,
                            risk_reward=rr,
                            confidence=94,
                            grade="Grade A+",
                            trigger_rule=f"Judas Swing below 00:00 NY Open + {ltf_reason}",
                            invalidation=f"Break below Judas Low {j_low:.2f}",
                        )
                else:
                    p_title = "Judas Swing Below 00:00 NY Open (Awaiting MSS / FVG Retrace)"
                    p_phase = ProfilePhase.MANIPULATION
                    summary = f"False move below NY Midnight Open ({ny_midnight_open:.2f}). {ltf_reason}."

            elif swept_above_midnight and current_price < ny_midnight_open:
                judas_sweep_dir = "BEARISH"
                ltf_ok, ltf_reason, swing_lvl, zinfo = cls._detect_ltf_confirmation(eval_judas, "BEARISH", tf_lbl)
                judas_mss_reason = ltf_reason
                active_zone_info = zinfo
                if swing_lvl is not None:
                    mss_level = round(swing_lvl, 5)
                p_type = DailyProfileType.LONDON_MANIPULATION_NY_CONTINUATION_BEARISH
                if ltf_ok:
                    entry_p = zinfo.get("entry_price") if zinfo.get("retraced") else round(current_price, 5)
                    p_title = f"ICT Judas Swing (Bearish • {tf_lbl} Entry)"
                    p_phase = ProfilePhase.DISPLACEMENT
                    sl = round(j_high + sl_buffer, 5)
                    tp1, tp2, rr = cls._compute_targets_and_rr(
                        "SELL", entry_p, sl, [j_low, asia_box.low or j_low]
                    )
                    summary = (
                        f"ICT Judas Swing: False move above NY Midnight Open ({ny_midnight_open:.2f} → {j_high:.2f}) "
                        f"during 00:00-05:00 NY + {ltf_reason}. Entry @ {entry_p:.2f} → {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                    )
                    if rr >= 1.2:
                        signal = ProfileSignal(
                            action="SELL",
                            entry_price=round(entry_p, 5),
                            stop_loss=sl,
                            take_profit_1=tp1,
                            take_profit_2=tp2,
                            risk_reward=rr,
                            confidence=94,
                            grade="Grade A+",
                            trigger_rule=f"Judas Swing above 00:00 NY Open + {ltf_reason}",
                            invalidation=f"Break above Judas High {j_high:.2f}",
                        )
                else:
                    p_title = "Judas Swing Above 00:00 NY Open (Awaiting MSS / FVG Retrace)"
                    p_phase = ProfilePhase.MANIPULATION
                    summary = f"False move above NY Midnight Open ({ny_midnight_open:.2f}). {ltf_reason}."

        # --- EVALUATION DURING/AFTER LONDON & NEW YORK ---
        if has_asia and has_london:
            a_high, a_low, a_mid = asia_box.high, asia_box.low, asia_box.equilibrium
            l_high, l_low, l_op, l_cl = london_box.high, london_box.low, london_box.open or l_low, london_box.close or l_high

            london_bullish_run = (l_cl > a_high) or ((l_cl - l_op) > (l_high - l_low) * 0.5 and l_high > a_high)
            london_bearish_run = (l_cl < a_low) or ((l_op - l_cl) > (l_high - l_low) * 0.5 and l_low < a_low)

            london_swept_al = l_low < a_low
            london_swept_ah = l_high > a_high

            # SCENARIO 1: NEW YORK REVERSAL (Images 1 & 6)
            ny_swept_london_high = has_ny and (ny_box.high > l_high)
            ny_swept_london_low = has_ny and (ny_box.low < l_low)

            if has_ny:
                ny_h, ny_l = ny_box.high, ny_box.low

                # Case 1A: Bearish New York Reversal (Image 1)
                if london_bullish_run and ny_swept_london_high and (current_price < l_high):
                    ltf_ok, ltf_reason, _, active_zone_info = cls._detect_ltf_confirmation(eval_ny, "BEARISH", tf_lbl)
                    p_type = DailyProfileType.NY_REVERSAL_BEARISH
                    if ltf_ok:
                        p_title = "New York Reversal (Bearish)"
                        p_phase = ProfilePhase.DISTRIBUTION
                        sl = round(ny_h + sl_buffer, 5)
                        tp1, tp2, rr = cls._compute_targets_and_rr("SELL", current_price, sl, [l_low, a_low])
                        summary = (
                            f"NY Swept London High ({l_high:.2f} → {ny_h:.2f}) & confirmed {ltf_reason}. "
                            f"Bearish reversal targeting {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                        )
                        if rr >= 1.2:
                            signal = ProfileSignal(
                                action="SELL",
                                entry_price=round(current_price, 5),
                                stop_loss=sl,
                                take_profit_1=tp1,
                                take_profit_2=tp2,
                                risk_reward=rr,
                                confidence=92,
                                grade="Grade A+",
                                trigger_rule=f"NY Sweep of London High + {ltf_reason}",
                                invalidation=f"Close above NY High {ny_h:.2f}",
                            )
                    else:
                        p_title = "NY Swept London High (Awaiting 15m/5m MSS/BO)"
                        p_phase = ProfilePhase.MANIPULATION
                        summary = f"NY swept London High ({ny_h:.2f}). {ltf_reason}."

                # Case 1B: Bullish New York Reversal (Image 6)
                elif london_bearish_run and ny_swept_london_low and (current_price > l_low):
                    ltf_ok, ltf_reason, _, active_zone_info = cls._detect_ltf_confirmation(eval_ny, "BULLISH", tf_lbl)
                    p_type = DailyProfileType.NY_REVERSAL_BULLISH
                    if ltf_ok:
                        p_title = "New York Reversal (Bullish)"
                        p_phase = ProfilePhase.DISTRIBUTION
                        sl = round(ny_l - sl_buffer, 5)
                        tp1, tp2, rr = cls._compute_targets_and_rr("BUY", current_price, sl, [l_high, a_high])
                        summary = (
                            f"NY Swept London Low ({l_low:.2f} → {ny_l:.2f}) & confirmed {ltf_reason}. "
                            f"Bullish reversal targeting {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                        )
                        if rr >= 1.2:
                            signal = ProfileSignal(
                                action="BUY",
                                entry_price=round(current_price, 5),
                                stop_loss=sl,
                                take_profit_1=tp1,
                                take_profit_2=tp2,
                                risk_reward=rr,
                                confidence=92,
                                grade="Grade A+",
                                trigger_rule=f"NY Sweep of London Low + {ltf_reason}",
                                invalidation=f"Close below NY Low {ny_l:.2f}",
                            )
                    else:
                        p_title = "NY Swept London Low (Awaiting 15m/5m MSS/BO)"
                        p_phase = ProfilePhase.MANIPULATION
                        summary = f"NY swept London Low ({ny_l:.2f}). {ltf_reason}."

                # SCENARIO 2: NEW YORK MANIPULATION (Images 2, 3, 4, 5)
                elif not london_bullish_run and not london_bearish_run:
                    # Case 2A: Bearish NY Manipulation
                    if (ny_h > max(a_high, l_high)) and (current_price < max(a_high, l_high)):
                        ltf_ok, ltf_reason, _, active_zone_info = cls._detect_ltf_confirmation(eval_ny, "BEARISH", tf_lbl)
                        p_type = DailyProfileType.NY_MANIPULATION_BEARISH
                        p_phase = ProfilePhase.MANIPULATION
                        if ltf_ok:
                            p_title = "New York Manipulation (Bearish)"
                            sl = round(ny_h + sl_buffer, 5)
                            tp1, tp2, rr = cls._compute_targets_and_rr("SELL", current_price, sl, [l_low, a_low])
                            summary = (
                                f"NY Manipulation swept London/Asia High ({ny_h:.2f}) + {ltf_reason}. "
                                f"Targeting {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                            )
                            if rr >= 1.2:
                                signal = ProfileSignal(
                                    action="SELL",
                                    entry_price=round(current_price, 5),
                                    stop_loss=sl,
                                    take_profit_1=tp1,
                                    take_profit_2=tp2,
                                    risk_reward=rr,
                                    confidence=89,
                                    grade="Grade A",
                                    trigger_rule=f"NY Judas Sweep + {ltf_reason}",
                                    invalidation=f"Close above NY High {ny_h:.2f}",
                                )
                        else:
                            p_title = "NY Swept High (Awaiting 15m/5m MSS/BO)"
                            summary = f"NY spiked above London/Asia High ({ny_h:.2f}). {ltf_reason}."

                    # Case 2B: Bullish NY Manipulation
                    elif (ny_l < min(a_low, l_low)) and (current_price > min(a_low, l_low)):
                        ltf_ok, ltf_reason, _, active_zone_info = cls._detect_ltf_confirmation(eval_ny, "BULLISH", tf_lbl)
                        p_type = DailyProfileType.NY_MANIPULATION_BULLISH
                        p_phase = ProfilePhase.MANIPULATION
                        if ltf_ok:
                            p_title = "New York Manipulation (Bullish)"
                            sl = round(ny_l - sl_buffer, 5)
                            tp1, tp2, rr = cls._compute_targets_and_rr("BUY", current_price, sl, [l_high, a_high])
                            summary = (
                                f"NY Manipulation swept London/Asia Low ({ny_l:.2f}) + {ltf_reason}. "
                                f"Targeting {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                            )
                            if rr >= 1.2:
                                signal = ProfileSignal(
                                    action="BUY",
                                    entry_price=round(current_price, 5),
                                    stop_loss=sl,
                                    take_profit_1=tp1,
                                    take_profit_2=tp2,
                                    risk_reward=rr,
                                    confidence=89,
                                    grade="Grade A",
                                    trigger_rule=f"NY Judas Sweep + {ltf_reason}",
                                    invalidation=f"Close below NY Low {ny_l:.2f}",
                                )
                        else:
                            p_title = "NY Swept Low (Awaiting 15m/5m MSS/BO)"
                            summary = f"NY spiked below London/Asia Low ({ny_l:.2f}). {ltf_reason}."

            # SCENARIO 3: LONDON MANIPULATION → NEW YORK CONTINUATION (Images 7 & 8)
            # Only fire London continuation if NY has NOT swept the opposing London extreme
            # AND 15m/5m BO+MSS confirms the London sweep of Asia High/Low.
            if p_type == DailyProfileType.ACCUMULATION_IN_PROGRESS:
                if london_swept_al and (l_cl > a_mid) and not ny_swept_london_high:
                    ltf_bars = london_candles + [c for c in ny_candles if c not in london_candles]
                    ltf_ok, ltf_reason, _, active_zone_info = cls._detect_ltf_confirmation(eval_ldn_ny, "BULLISH", tf_lbl)
                    p_type = DailyProfileType.LONDON_MANIPULATION_NY_CONTINUATION_BULLISH
                    if ltf_ok:
                        p_title = "London Manipulation → NY Continuation (Bullish)"
                        p_phase = ProfilePhase.CONTINUATION if is_ny_active else ProfilePhase.DISPLACEMENT
                        sl = round(l_low - sl_buffer, 5)
                        tp1, tp2, rr = cls._compute_targets_and_rr(
                            "BUY", current_price, sl, [l_high, l_high + (l_high - l_low) * 0.618]
                        )
                        summary = (
                            f"London swept Asia Low ({l_low:.2f}) & confirmed {ltf_reason}. "
                            f"NY Continuation targeting {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                        )
                        if rr >= 1.2:
                            signal = ProfileSignal(
                                action="BUY",
                                entry_price=round(current_price, 5),
                                stop_loss=sl,
                                take_profit_1=tp1,
                                take_profit_2=tp2,
                                risk_reward=rr,
                                confidence=94,
                                grade="Grade A+",
                                trigger_rule=f"London Judas Low Swept Asia + {ltf_reason}",
                                invalidation=f"Break below London Low {l_low:.2f}",
                            )
                    else:
                        p_title = "London Swept Asia Low (Awaiting 15m/5m MSS/BO)"
                        p_phase = ProfilePhase.MANIPULATION
                        summary = f"London swept Asia Low ({l_low:.2f}). {ltf_reason}."

                elif london_swept_ah and (l_cl < a_mid) and not ny_swept_london_low:
                    ltf_bars = london_candles + [c for c in ny_candles if c not in london_candles]
                    ltf_ok, ltf_reason, _, active_zone_info = cls._detect_ltf_confirmation(eval_ldn_ny, "BEARISH", tf_lbl)
                    p_type = DailyProfileType.LONDON_MANIPULATION_NY_CONTINUATION_BEARISH
                    if ltf_ok:
                        p_title = "London Manipulation → NY Continuation (Bearish)"
                        p_phase = ProfilePhase.CONTINUATION if is_ny_active else ProfilePhase.DISPLACEMENT
                        sl = round(l_high + sl_buffer, 5)
                        tp1, tp2, rr = cls._compute_targets_and_rr(
                            "SELL", current_price, sl, [l_low, l_low - (l_high - l_low) * 0.618]
                        )
                        summary = (
                            f"London swept Asia High ({l_high:.2f}) & confirmed {ltf_reason}. "
                            f"NY Continuation targeting {tp1:.2f} / {tp2:.2f} ({rr}:1 R:R)."
                        )
                        if rr >= 1.2:
                            signal = ProfileSignal(
                                action="SELL",
                                entry_price=round(current_price, 5),
                                stop_loss=sl,
                                take_profit_1=tp1,
                                take_profit_2=tp2,
                                risk_reward=rr,
                                confidence=94,
                                grade="Grade A+",
                                trigger_rule=f"London Judas High Swept Asia + {ltf_reason}",
                                invalidation=f"Break above London High {l_high:.2f}",
                            )
                    else:
                        p_title = "London Swept Asia High (Awaiting 15m/5m MSS/BO)"
                        p_phase = ProfilePhase.MANIPULATION
                        summary = f"London swept Asia High ({l_high:.2f}). {ltf_reason}."

        # Fallback if no specific trigger yet
        if p_type == DailyProfileType.ACCUMULATION_IN_PROGRESS:
            if is_asia_active:
                p_title = "Asia Accumulation Phase"
                summary = f"Asia establishing initial balance ({asia_box.high or '...'} - {asia_box.low or '...'}). London Judas swing anticipated at 03:00 NY."
            elif is_london_active:
                p_title = "London Session Active"
                summary = f"London testing Asia liquidity boundaries. Monitoring for Judas Swing sweep or directional displacement into New York."
            elif is_ny_active:
                p_title = "New York Session Active"
                summary = f"New York observing London boundaries ({london_box.high or '...'} - {london_box.low or '...'}). Waiting for decisive manipulation or continuation trigger."

        # Build 5-step ICT Judas Swing checklist for chart & UI
        step1_done = ny_midnight_open is not None
        step2_status = "ACTIVE" if is_judas_window else ("DONE" if now_ny.hour >= 5 else "WAITING")
        step3_done = judas_sweep_dir is not None or london_box.swept_previous or ny_box.swept_previous
        sweep_price = (
            j_low if judas_sweep_dir == "BULLISH"
            else (j_high if judas_sweep_dir == "BEARISH"
                  else (london_box.low if london_box.sweep_target == "SWEPT_ASIA_LOW"
                        else london_box.high if london_box.sweep_target == "SWEPT_ASIA_HIGH" else None))
        )
        step4_done = signal is not None or mss_level is not None
        step5_done = signal is not None and signal.action in ("BUY", "SELL")

        judas_steps = [
            JudasStep(
                step=1,
                title="NY Midnight Open (00:00 NY)",
                status="DONE" if step1_done else "WAITING",
                detail=(
                    f"00:00 NY Open @ {ny_midnight_open:.4f}"
                    if ny_midnight_open is not None
                    else "Waiting for 00:00 America/New_York candle"
                ),
                price=round(ny_midnight_open, 5) if ny_midnight_open is not None else None,
            ),
            JudasStep(
                step=2,
                title="Judas Window (00:00–05:00 NY) · London 03:00 NY",
                status=step2_status,
                detail=(
                    "Active Judas Swing window (London Open 03:00 NY)"
                    if is_judas_window
                    else ("Judas window completed" if now_ny.hour >= 5 else "Upcoming at 00:00 NY")
                ),
            ),
            JudasStep(
                step=3,
                title="False Move / Liquidity Sweep",
                status="DONE" if step3_done else ("ACTIVE" if is_judas_window else "WAITING"),
                detail=(
                    f"Swept {'below' if judas_sweep_dir == 'BULLISH' else 'above'} 00:00 NY Open"
                    if judas_sweep_dir
                    else (london_box.sweep_target.replace("_", " ") if london_box.sweep_target
                          else (ny_box.sweep_target.replace("_", " ") if ny_box.sweep_target
                                else "Scanning 00:00 NY Open & Asia H/L sweep"))
                ),
                price=round(sweep_price, 5) if sweep_price is not None else None,
            ),
            JudasStep(
                step=4,
                title=f"MSS + FVG / Order Block ({tf_lbl})",
                status="DONE" if step4_done else ("ACTIVE" if step3_done else "WAITING"),
                detail=judas_mss_reason or (signal.trigger_rule if signal else f"Awaiting {tf_lbl} MSS + FVG/OB"),
                price=mss_level,
            ),
            JudasStep(
                step=5,
                title="Retrace to FVG/OB · Entry & 10–20p SL",
                status="DONE" if step5_done else ("ACTIVE" if active_zone_info.get("found") else "WAITING"),
                detail=(
                    f"{signal.action} @ {signal.entry_price} · SL {signal.stop_loss} · TP1 {signal.take_profit_1}"
                    if signal
                    else ("FVG/OB zone ready — waiting for price retrace" if active_zone_info.get("found") else "Waiting for FVG/OB retrace, SL & TP targets")
                ),
                price=signal.entry_price if signal else active_zone_info.get("entry_price"),
            ),
        ]

        # Do not emit live BUY/SELL triggers while market is in weekend/rollover closure
        if not market_open:
            signal = None
            p_type = DailyProfileType.ACCUMULATION_IN_PROGRESS
            p_title = f"{symbol.upper()} · {current_session_name}"
            p_phase = ProfilePhase.ACCUMULATION
            summary = f"{symbol.upper()} is currently in {current_session_name}. Signal generation resumes when market opens."

        return DailyProfileResponse(
            symbol=symbol.upper(),
            current_price=round(current_price, 5),
            pip_size=pip_size,
            timestamp_utc=now,
            ny_time=now_ny.strftime("%Y-%m-%d %H:%M %Z"),
            judas_swing_window_active=is_judas_window and market_open,
            market_open=market_open,
            asset_class=asset_class,
            session_note=session_note,
            current_session=current_session_name,
            is_overlap=is_overlap,
            overlap_name="London - New York Overlap" if is_overlap else None,
            profile_type=p_type,
            profile_title=p_title,
            profile_phase=p_phase,
            summary=summary,
            key_levels=key_levels,
            midnight_open=round(ny_midnight_open, 5) if ny_midnight_open is not None else None,
            judas_high=round(j_high, 5) if j_high is not None else None,
            judas_low=round(j_low, 5) if j_low is not None else None,
            mss_level=mss_level,
            fvg_high=active_zone_info.get("fvg_high"),
            fvg_low=active_zone_info.get("fvg_low"),
            ob_high=active_zone_info.get("ob_high"),
            ob_low=active_zone_info.get("ob_low"),
            entry_timeframe=tf_lbl,
            judas_steps=judas_steps,
            asia=asia_box,
            london=london_box,
            new_york=ny_box,
            signal=signal,
        )

    async def get_daily_profile_for_symbol(
        self,
        symbol: str,
        timeframe: str = "15m",
    ) -> DailyProfileResponse:
        """
        Fetches today's candles for the symbol and evaluates the Daily Session Profile.
        """
        sym = symbol.upper()
        now_utc = self._get_utc_now()
        start_of_day = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)

        # 1. Fetch instrument from db if db session available
        pip_size = 0.01 if "XAU" in sym or "JPY" in sym else 0.0001
        candles: List[Any] = []
        ltf_candles: List[Any] = []
        ltf_tf = "5m"
        current_price = 0.0

        if self.db:
            inst_res = await self.db.execute(select(Instrument).where(Instrument.symbol == sym))
            inst = inst_res.scalar_one_or_none()
            if inst:
                pip_size = float(inst.pip_size) if inst.pip_size else pip_size

                async def _load_tf_today(tf: str, allow_fetch: bool = False) -> List[Any]:
                    q = (
                        select(Candle)
                        .where(
                            Candle.instrument_id == inst.id,
                            Candle.timeframe == tf,
                            Candle.timestamp_utc >= start_of_day,
                        )
                        .order_by(Candle.timestamp_utc.asc())
                    )
                    rows = list((await self.db.execute(q)).scalars().all())
                    if len(rows) < 4 and allow_fetch:
                        try:
                            from app.services.candle_service import CandleService
                            svc = CandleService(self.db)
                            fetched = await svc.get_candles(symbol=sym, timeframe=tf, limit=120, auto_fetch=True)
                            rows = [
                                c for c in fetched
                                if (c.timestamp_utc.replace(tzinfo=timezone.utc) if c.timestamp_utc.tzinfo is None else c.timestamp_utc) >= start_of_day
                            ]
                        except Exception:
                            pass
                    return rows

                candles = await _load_tf_today(timeframe, allow_fetch=True)

                # Evaluate the user's selected timeframe (15m / 5m / 1m) first so chart markings match it
                candidates = [timeframe, "5m", "15m", "1m"] if timeframe in ("1m", "5m", "15m") else ["5m", "15m", "1m"]
                seen_tf = set()
                for candidate_tf in candidates:
                    if candidate_tf in seen_tf:
                        continue
                    seen_tf.add(candidate_tf)
                    rows = candles if candidate_tf == timeframe else await _load_tf_today(
                        candidate_tf, allow_fetch=(candidate_tf == "5m")
                    )
                    if len(rows) >= 4:
                        ltf_candles = rows
                        ltf_tf = candidate_tf
                        break

        # If candles found in DB, use latest close as price
        if ltf_candles:
            current_price = float(ltf_candles[-1].close)
        elif candles:
            current_price = float(candles[-1].close)
        else:
            # Fallback mock/current price if DB is empty for today yet
            current_price = 2650.50 if "XAU" in sym else (31.25 if "XAG" in sym else 1.0850)

        return self.evaluate_profile(
            symbol=sym,
            candles_today=candles,
            current_price=current_price,
            pip_size=pip_size,
            now_utc=now_utc,
            ltf_candles=ltf_candles,
            ltf_timeframe=ltf_tf,
        )
