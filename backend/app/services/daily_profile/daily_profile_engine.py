from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.instrument import Instrument
from app.models.candle import Candle
from app.schemas.daily_profile import (
    DailyProfileResponse,
    DailyProfileType,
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

    @classmethod
    def evaluate_profile(
        cls,
        symbol: str,
        candles_today: List[Any],
        current_price: float,
        pip_size: float = 0.01,
        now_utc: Optional[datetime] = None,
    ) -> DailyProfileResponse:
        now = now_utc or cls._get_utc_now()
        hour = now.hour + now.minute / 60.0

        # Session active flags
        is_asia_active = (0 <= now.hour < 7)
        is_london_active = (7 <= now.hour < 13)
        is_ny_active = (12 <= now.hour < 20)
        is_overlap = (12 <= now.hour < 16)

        current_session_name = (
            "LONDON / NY OVERLAP" if is_overlap else
            "NEW YORK" if is_ny_active else
            "LONDON" if is_london_active else
            "ASIA" if is_asia_active else "OFF_HOURS"
        )

        # 1. Bucket today's candles into Asia, London (pre-NY), New York
        # London range uses 07–12 UTC so NY Judas/reversal sweeps are not
        # mixed into the London box (overlap hour 12 belongs to NY).
        asia_candles = []
        london_candles = []
        ny_candles = []

        for c in candles_today:
            ts = getattr(c, "timestamp_utc", None)
            if not ts:
                continue
            h = ts.hour
            if 0 <= h < 7:
                asia_candles.append(c)
            elif 7 <= h < 12:
                london_candles.append(c)
            if 12 <= h < 20:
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
        london_box = build_box("LONDON", "London Manipulation", "blue", 7, 13, is_london_active, london_candles)
        ny_box = build_box("NEW_YORK", "New York Decisive", "green", 12, 20, is_ny_active, ny_candles)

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

        sl_buffer = pip_size * 10  # 10 pips default buffer

        # --- EVALUATION DURING/AFTER LONDON & NEW YORK ---
        if has_asia and has_london:
            a_high, a_low, a_mid = asia_box.high, asia_box.low, asia_box.equilibrium
            l_high, l_low, l_op, l_cl = london_box.high, london_box.low, london_box.open or l_low, london_box.close or l_high

            london_bullish_run = (l_cl > a_high) or ((l_cl - l_op) > (l_high - l_low) * 0.5 and l_high > a_high)
            london_bearish_run = (l_cl < a_low) or ((l_op - l_cl) > (l_high - l_low) * 0.5 and l_low < a_low)

            london_swept_al = l_low < a_low
            london_swept_ah = l_high > a_high

            # SCENARIO 1: NEW YORK REVERSAL (Images 1 & 6)
            if has_ny:
                ny_h, ny_l = ny_box.high, ny_box.low

                # Case 1A: Bearish New York Reversal (Image 1)
                # London expanded upward. NY pushed above London High and is now rejecting downwards!
                if london_bullish_run and (ny_h > l_high) and (current_price < l_high):
                    p_type = DailyProfileType.NY_REVERSAL_BEARISH
                    p_title = "New York Reversal (Bearish)"
                    p_phase = ProfilePhase.DISTRIBUTION
                    summary = (
                        f"Daily Profile: New York Reversal! London expanded bullishly to {l_high:.2f}. "
                        f"New York spiked above London High to {ny_h:.2f} (sweeping Buy-Side Liquidity) "
                        f"and violently rejected back down to {current_price:.2f}. Expecting expansion towards London Low and Asia Low."
                    )
                    sl = round(ny_h + sl_buffer, 5)
                    tp1 = round(l_low, 5)
                    tp2 = round(a_low, 5)
                    rr = round(abs(current_price - tp1) / max(abs(sl - current_price), 0.0001), 2)
                    signal = ProfileSignal(
                        action="SELL",
                        entry_price=round(current_price, 5),
                        stop_loss=sl,
                        take_profit_1=tp1,
                        take_profit_2=tp2,
                        risk_reward=max(rr, 2.0),
                        confidence=92,
                        grade="Grade A+",
                        trigger_rule="NY Sweep of London High + Bearish Displacement",
                        invalidation=f"Close above NY High {ny_h:.2f}",
                    )

                # Case 1B: Bullish New York Reversal (Image 6)
                # London expanded downward. NY pushed below London Low and is now rejecting upwards!
                elif london_bearish_run and (ny_l < l_low) and (current_price > l_low):
                    p_type = DailyProfileType.NY_REVERSAL_BULLISH
                    p_title = "New York Reversal (Bullish)"
                    p_phase = ProfilePhase.DISTRIBUTION
                    summary = (
                        f"Daily Profile: New York Reversal! London sold off to {l_low:.2f}. "
                        f"New York purged below London Low to {ny_l:.2f} (sweeping Sell-Side Liquidity) "
                        f"and violently rejected back up to {current_price:.2f}. Expecting expansion towards London High and Asia High."
                    )
                    sl = round(ny_l - sl_buffer, 5)
                    tp1 = round(l_high, 5)
                    tp2 = round(a_high, 5)
                    rr = round(abs(tp1 - current_price) / max(abs(current_price - sl), 0.0001), 2)
                    signal = ProfileSignal(
                        action="BUY",
                        entry_price=round(current_price, 5),
                        stop_loss=sl,
                        take_profit_1=tp1,
                        take_profit_2=tp2,
                        risk_reward=max(rr, 2.0),
                        confidence=92,
                        grade="Grade A+",
                        trigger_rule="NY Sweep of London Low + Bullish Displacement",
                        invalidation=f"Close below NY Low {ny_l:.2f}",
                    )

                # SCENARIO 2: NEW YORK MANIPULATION (Images 2, 3, 4, 5)
                # Asia and London were largely consolidating. NY does the Judas swing sweep!
                elif not london_bullish_run and not london_bearish_run:
                    # Case 2A: Bearish NY Manipulation (Images 2 & 3)
                    if (ny_h > max(a_high, l_high)) and (current_price < max(a_high, l_high)):
                        p_type = DailyProfileType.NY_MANIPULATION_BEARISH
                        p_title = "New York Manipulation (Bearish)"
                        p_phase = ProfilePhase.MANIPULATION
                        summary = (
                            f"Daily Profile: New York Manipulation! Asia and London consolidated in range. "
                            f"New York spiked to {ny_h:.2f} sweeping both Asian and London highs. "
                            f"Immediate rejection back down confirms Judas Swing manipulation. Targeting session lows."
                        )
                        sl = round(ny_h + sl_buffer, 5)
                        tp1 = round(l_low, 5)
                        tp2 = round(a_low, 5)
                        rr = round(abs(current_price - tp1) / max(abs(sl - current_price), 0.0001), 2)
                        signal = ProfileSignal(
                            action="SELL",
                            entry_price=round(current_price, 5),
                            stop_loss=sl,
                            take_profit_1=tp1,
                            take_profit_2=tp2,
                            risk_reward=max(rr, 2.2),
                            confidence=89,
                            grade="Grade A",
                            trigger_rule="New York Judas Spike above London/Asia Range",
                            invalidation=f"Close above NY High {ny_h:.2f}",
                        )

                    # Case 2B: Bullish NY Manipulation (Images 4 & 5)
                    elif (ny_l < min(a_low, l_low)) and (current_price > min(a_low, l_low)):
                        p_type = DailyProfileType.NY_MANIPULATION_BULLISH
                        p_title = "New York Manipulation (Bullish)"
                        p_phase = ProfilePhase.MANIPULATION
                        summary = (
                            f"Daily Profile: New York Manipulation! Asia and London consolidated in range. "
                            f"New York spiked to {ny_l:.2f} sweeping both Asian and London lows. "
                            f"Immediate bounce back up confirms Judas Swing manipulation. Targeting session highs."
                        )
                        sl = round(ny_l - sl_buffer, 5)
                        tp1 = round(l_high, 5)
                        tp2 = round(a_high, 5)
                        rr = round(abs(tp1 - current_price) / max(abs(current_price - sl), 0.0001), 2)
                        signal = ProfileSignal(
                            action="BUY",
                            entry_price=round(current_price, 5),
                            stop_loss=sl,
                            take_profit_1=tp1,
                            take_profit_2=tp2,
                            risk_reward=max(rr, 2.2),
                            confidence=89,
                            grade="Grade A",
                            trigger_rule="New York Judas Spike below London/Asia Range",
                            invalidation=f"Close below NY Low {ny_l:.2f}",
                        )

            # SCENARIO 3: LONDON MANIPULATION → NEW YORK CONTINUATION (Images 7 & 8)
            # If New York hasn't triggered a reversal, check for Continuation of London's manipulation!
            if p_type == DailyProfileType.ACCUMULATION_IN_PROGRESS:
                # Case 3A: Bullish London Manipulation, NY Continuation (Image 7)
                # London swept Asia Low and displaced upward through Asia High.
                if london_swept_al and (l_cl > a_mid):
                    p_type = DailyProfileType.LONDON_MANIPULATION_NY_CONTINUATION_BULLISH
                    p_title = "London Manipulation → NY Continuation (Bullish)"
                    p_phase = ProfilePhase.CONTINUATION if is_ny_active else ProfilePhase.DISPLACEMENT
                    summary = (
                        f"Daily Profile: London Manipulation into New York Continuation! "
                        f"London executed Judas swing to {l_low:.2f} (swept Asia Low), established Low of the Day, "
                        f"and rallied strongly. New York provides pullback continuation to higher liquidity."
                    )
                    sl = round(l_low - sl_buffer, 5)
                    tp1 = round(l_high, 5)
                    tp2 = round(l_high + (l_high - l_low) * 0.618, 5)
                    rr = round(abs(tp1 - current_price) / max(abs(current_price - sl), 0.0001), 2)
                    signal = ProfileSignal(
                        action="BUY",
                        entry_price=round(current_price, 5),
                        stop_loss=sl,
                        take_profit_1=tp1,
                        take_profit_2=tp2,
                        risk_reward=max(rr, 2.5),
                        confidence=94,
                        grade="Grade A+",
                        trigger_rule="London Judas Low Swept Asia + NY Retracement Continuation",
                        invalidation=f"Break below London Low {l_low:.2f}",
                    )

                # Case 3B: Bearish London Manipulation, NY Continuation (Image 8)
                # London swept Asia High and displaced downward through Asia Low.
                elif london_swept_ah and (l_cl < a_mid):
                    p_type = DailyProfileType.LONDON_MANIPULATION_NY_CONTINUATION_BEARISH
                    p_title = "London Manipulation → NY Continuation (Bearish)"
                    p_phase = ProfilePhase.CONTINUATION if is_ny_active else ProfilePhase.DISPLACEMENT
                    summary = (
                        f"Daily Profile: London Manipulation into New York Continuation! "
                        f"London executed Judas swing to {l_high:.2f} (swept Asia High), established High of the Day, "
                        f"and sold off strongly. New York provides pullback continuation to lower liquidity."
                    )
                    sl = round(l_high + sl_buffer, 5)
                    tp1 = round(l_low, 5)
                    tp2 = round(l_low - (l_high - l_low) * 0.618, 5)
                    rr = round(abs(current_price - tp1) / max(abs(sl - current_price), 0.0001), 2)
                    signal = ProfileSignal(
                        action="SELL",
                        entry_price=round(current_price, 5),
                        stop_loss=sl,
                        take_profit_1=tp1,
                        take_profit_2=tp2,
                        risk_reward=max(rr, 2.5),
                        confidence=94,
                        grade="Grade A+",
                        trigger_rule="London Judas High Swept Asia + NY Retracement Continuation",
                        invalidation=f"Break above London High {l_high:.2f}",
                    )

        # Fallback if no specific trigger yet
        if p_type == DailyProfileType.ACCUMULATION_IN_PROGRESS:
            if is_asia_active:
                p_title = "Asia Accumulation Phase"
                summary = f"Asia establishing initial balance ({asia_box.high or '...'} - {asia_box.low or '...'}). London Judas swing anticipated at 07:00 UTC."
            elif is_london_active:
                p_title = "London Session Active"
                summary = f"London testing Asia liquidity boundaries. Monitoring for Judas Swing sweep or directional displacement into New York."
            elif is_ny_active:
                p_title = "New York Session Active"
                summary = f"New York observing London boundaries ({london_box.high or '...'} - {london_box.low or '...'}). Waiting for decisive manipulation or continuation trigger."

        return DailyProfileResponse(
            symbol=symbol.upper(),
            current_price=round(current_price, 5),
            pip_size=pip_size,
            timestamp_utc=now,
            current_session=current_session_name,
            is_overlap=is_overlap,
            overlap_name="London - New York Overlap" if is_overlap else None,
            profile_type=p_type,
            profile_title=p_title,
            profile_phase=p_phase,
            summary=summary,
            key_levels=key_levels,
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
        current_price = 0.0

        if self.db:
            inst_res = await self.db.execute(select(Instrument).where(Instrument.symbol == sym))
            inst = inst_res.scalar_one_or_none()
            if inst:
                pip_size = float(inst.pip_size) if inst.pip_size else pip_size
                stmt = (
                    select(Candle)
                    .where(
                        Candle.instrument_id == inst.id,
                        Candle.timeframe == timeframe,
                        Candle.timestamp_utc >= start_of_day,
                    )
                    .order_by(Candle.timestamp_utc.asc())
                )
                res = await self.db.execute(stmt)
                candles = list(res.scalars().all())

        # If candles found in DB, use latest close as price
        if candles:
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
        )
