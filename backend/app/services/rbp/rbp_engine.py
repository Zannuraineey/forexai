from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.instrument import Instrument
from app.schemas.rbp import (
    MSNRKeyLevelType,
    RBPAnalysisResponse,
    RBPBreakoutConfirmation,
    RBPKeyLevel,
    RBPSignalSetup,
    RBPVariant,
    RBPVariantResult,
)
from app.services.candle_service import CandleService


@dataclass
class _Bar:
    timestamp_utc: datetime
    open: float
    high: float
    low: float
    close: float


class RBPEngine:
    """
    RBP (Rejected Breakout and Pullback) Multi-Timeframe Engine.

    Evaluates 3 canonical rejection-and-breakout models against MSNR Key Levels
    (QM, V_SHAPE, A_SHAPE, RBS, SBR):
      - WRW: Weekly Rejected Weekly -> confirmed by 1D BO
      - DRD: Daily Rejected Daily   -> confirmed by 4H BO or 2H BO
      - 4R4: 4H Rejected 4H         -> confirmed by 1H BO or 15m BO
    """

    def __init__(self, db: Optional[AsyncSession] = None):
        self.db = db

    @staticmethod
    def _to_bars(candles: List[Any]) -> List[_Bar]:
        bars: List[_Bar] = []
        for c in candles:
            ts = getattr(c, "timestamp_utc", None)
            if ts is None:
                continue
            bars.append(
                _Bar(
                    timestamp_utc=ts,
                    open=float(c.open),
                    high=float(c.high),
                    low=float(c.low),
                    close=float(c.close),
                )
            )
        bars.sort(key=lambda b: b.timestamp_utc)
        return bars

    @staticmethod
    def resample_2h(bars_1h: List[_Bar]) -> List[_Bar]:
        """Resamples 1H bars into 2H bars aligned to even UTC hours."""
        if not bars_1h:
            return []
        buckets: Dict[datetime, List[_Bar]] = {}
        for b in bars_1h:
            even_hour = (b.timestamp_utc.hour // 2) * 2
            key = b.timestamp_utc.replace(hour=even_hour, minute=0, second=0, microsecond=0)
            buckets.setdefault(key, []).append(b)
        out: List[_Bar] = []
        for key in sorted(buckets.keys()):
            grp = buckets[key]
            out.append(
                _Bar(
                    timestamp_utc=key,
                    open=grp[0].open,
                    high=max(x.high for x in grp),
                    low=min(x.low for x in grp),
                    close=grp[-1].close,
                )
            )
        return out

    @staticmethod
    def resample_1w(bars_1d: List[_Bar]) -> List[_Bar]:
        """Resamples 1D bars into ISO Weekly bars."""
        if not bars_1d:
            return []
        buckets: Dict[Tuple[int, int], List[_Bar]] = {}
        for b in bars_1d:
            iso = b.timestamp_utc.isocalendar()
            key = (iso.year, iso.week)
            buckets.setdefault(key, []).append(b)
        out: List[_Bar] = []
        for key in sorted(buckets.keys()):
            grp = buckets[key]
            out.append(
                _Bar(
                    timestamp_utc=grp[0].timestamp_utc,
                    open=grp[0].open,
                    high=max(x.high for x in grp),
                    low=min(x.low for x in grp),
                    close=grp[-1].close,
                )
            )
        return out

    @staticmethod
    def detect_key_levels(bars: List[_Bar], timeframe: str) -> List[RBPKeyLevel]:
        """
        Extracts MSNR Key Levels from bars using closing-price Line Chart pivots
        + wick extremes:
          - A_SHAPE (Classic A Peak Resistance)
          - V_SHAPE (Classic V Trough Support)
          - RBS (Resistance Becomes Support)
          - SBR (Support Becomes Resistance)
          - QM (Quasimodo / QML with 50% CE)
        """
        if len(bars) < 5:
            return []

        levels: List[RBPKeyLevel] = []
        hist = bars[:-1]
        n = len(hist)

        a_peaks: List[Tuple[int, _Bar]] = []
        v_troughs: List[Tuple[int, _Bar]] = []

        for i in range(1, n - 1):
            prev_c = hist[i - 1].close
            curr_c = hist[i].close
            next_c = hist[i + 1].close

            if curr_c >= prev_c and curr_c > next_c:
                a_peaks.append((i, hist[i]))
            if curr_c <= prev_c and curr_c < next_c:
                v_troughs.append((i, hist[i]))

        def count_touches(price_level: float, start_idx: int, tol: float) -> Tuple[int, str]:
            touches = 0
            for j in range(start_idx + 1, n):
                if hist[j].low - tol <= price_level <= hist[j].high + tol:
                    touches += 1
            freshness = "FRESH" if touches <= 1 else ("TESTED" if touches == 2 else "EXHAUSTED")
            return touches, freshness

        for idx, bar in a_peaks[-6:]:
            zone_low = max(bar.open, bar.close)
            zone_high = bar.high
            ce = round((zone_low + zone_high) / 2.0, 5)
            tol = max((zone_high - zone_low) * 0.25, bar.close * 0.0005)
            touches, freshness = count_touches(bar.close, idx, tol)

            broken_above = any(hist[k].close > zone_high for k in range(idx + 1, n))
            if broken_above:
                levels.append(
                    RBPKeyLevel(
                        level_type=MSNRKeyLevelType.RBS,
                        direction="BULLISH",
                        timeframe=timeframe,
                        price=round(bar.close, 5),
                        ce_price=ce,
                        zone_high=round(zone_high, 5),
                        zone_low=round(zone_low, 5),
                        touches=touches,
                        freshness=freshness,
                        label="RBS • Flip Support",
                    )
                )
            else:
                levels.append(
                    RBPKeyLevel(
                        level_type=MSNRKeyLevelType.A_SHAPE,
                        direction="BEARISH",
                        timeframe=timeframe,
                        price=round(bar.close, 5),
                        ce_price=ce,
                        zone_high=round(zone_high, 5),
                        zone_low=round(zone_low, 5),
                        touches=touches,
                        freshness=freshness,
                        label="A Shape • Classic Resistance",
                    )
                )

        for idx, bar in v_troughs[-6:]:
            zone_high = min(bar.open, bar.close)
            zone_low = bar.low
            ce = round((zone_low + zone_high) / 2.0, 5)
            tol = max((zone_high - zone_low) * 0.25, bar.close * 0.0005)
            touches, freshness = count_touches(bar.close, idx, tol)

            broken_below = any(hist[k].close < zone_low for k in range(idx + 1, n))
            if broken_below:
                levels.append(
                    RBPKeyLevel(
                        level_type=MSNRKeyLevelType.SBR,
                        direction="BEARISH",
                        timeframe=timeframe,
                        price=round(bar.close, 5),
                        ce_price=ce,
                        zone_high=round(zone_high, 5),
                        zone_low=round(zone_low, 5),
                        touches=touches,
                        freshness=freshness,
                        label="SBR • Flip Resistance",
                    )
                )
            else:
                levels.append(
                    RBPKeyLevel(
                        level_type=MSNRKeyLevelType.V_SHAPE,
                        direction="BULLISH",
                        timeframe=timeframe,
                        price=round(bar.close, 5),
                        ce_price=ce,
                        zone_high=round(zone_high, 5),
                        zone_low=round(zone_low, 5),
                        touches=touches,
                        freshness=freshness,
                        label="V Shape • Classic Support",
                    )
                )

        # Bullish QML: Low(L1) -> High(H1) -> Lower Low(LL) -> Break above H1
        recent_v = v_troughs[-8:]
        recent_a = a_peaks[-8:]
        if len(recent_v) >= 2 and len(recent_a) >= 1:
            for k in range(len(recent_v) - 1):
                i1, l1 = recent_v[k]
                i2, ll = recent_v[k + 1]
                mid_peaks = [p for p in recent_a if i1 < p[0] < i2]
                if not mid_peaks:
                    continue
                _, h1 = max(mid_peaks, key=lambda x: x[1].high)
                if ll.low < l1.low and any(hist[m].close > h1.high for m in range(i2 + 1, n)):
                    ce = round((l1.open + l1.low) / 2.0, 5)
                    levels.append(
                        RBPKeyLevel(
                            level_type=MSNRKeyLevelType.QM,
                            direction="BULLISH",
                            timeframe=timeframe,
                            price=round(l1.close, 5),
                            ce_price=ce,
                            zone_high=round(min(l1.open, l1.close), 5),
                            zone_low=round(l1.low, 5),
                            touches=1,
                            freshness="FRESH",
                            label="QM • Quasimodo Level",
                        )
                    )

        # Bearish QML: High(H1) -> Low(L1) -> Higher High(HH) -> Break below L1
        if len(recent_a) >= 2 and len(recent_v) >= 1:
            for k in range(len(recent_a) - 1):
                i1, h1 = recent_a[k]
                i2, hh = recent_a[k + 1]
                mid_troughs = [t for t in recent_v if i1 < t[0] < i2]
                if not mid_troughs:
                    continue
                _, l1 = min(mid_troughs, key=lambda x: x[1].low)
                if hh.high > h1.high and any(hist[m].close < l1.low for m in range(i2 + 1, n)):
                    ce = round((h1.open + h1.high) / 2.0, 5)
                    levels.append(
                        RBPKeyLevel(
                            level_type=MSNRKeyLevelType.QM,
                            direction="BEARISH",
                            timeframe=timeframe,
                            price=round(h1.close, 5),
                            ce_price=ce,
                            zone_high=round(h1.high, 5),
                            zone_low=round(max(h1.open, h1.close), 5),
                            touches=1,
                            freshness="FRESH",
                            label="QM • Quasimodo Level",
                        )
                    )

        return levels

    @staticmethod
    def _filter_closed_bars(bars: List[_Bar], timeframe: str, now_utc: datetime) -> List[_Bar]:
        """
        Returns only HTF bars that have completely finished/closed by `now_utc`.
        An open, still-forming 1W, 1D, or 4H candle must NEVER trigger RBP rejection.
        """
        if not bars:
            return []
        tf = timeframe.lower()
        closed: List[_Bar] = []
        for b in bars:
            ts = b.timestamp_utc
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if tf == "4h":
                close_dt = ts + timedelta(hours=4)
            elif tf == "1d":
                close_dt = ts.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            elif tf == "1w":
                week_start = (ts - timedelta(days=ts.weekday())).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                close_dt = week_start + timedelta(days=7)
            else:
                close_dt = ts
            if now_utc >= close_dt:
                closed.append(b)
        return closed

    @staticmethod
    def detect_htf_rejection(
        bars: List[_Bar],
        key_levels: List[RBPKeyLevel],
    ) -> Tuple[bool, Optional[str], Optional[RBPKeyLevel], Optional[_Bar]]:
        """
        Checks the latest completely closed HTF candle for a wick rejection of an MSNR Key Level
        where the candle wicks into/beyond the level and closes back on the rejected side.
        """
        if len(bars) < 2 or not key_levels:
            return False, None, None, None

        fresh_rank = {"FRESH": 0, "TESTED": 1, "EXHAUSTED": 2}
        matches: List[Tuple[Tuple[int, float], str, RBPKeyLevel, _Bar]] = []

        for bar in reversed(bars[-1:]):
            lower_wick = min(bar.open, bar.close) - bar.low
            upper_wick = bar.high - max(bar.open, bar.close)
            total_range = max(bar.high - bar.low, 1e-9)

            for lv in key_levels:
                if lv.direction == "BULLISH":
                    swept_into = bar.low <= lv.zone_high
                    closed_above = bar.close >= lv.price or bar.close >= lv.ce_price
                    if swept_into and closed_above and (lower_wick / total_range >= 0.25 or bar.close > bar.open):
                        dist = abs(bar.low - lv.price)
                        matches.append(((fresh_rank.get(lv.freshness, 2), dist), "BULLISH", lv, bar))
                else:
                    swept_into = bar.high >= lv.zone_low
                    closed_below = bar.close <= lv.price or bar.close <= lv.ce_price
                    if swept_into and closed_below and (upper_wick / total_range >= 0.25 or bar.close < bar.open):
                        dist = abs(bar.high - lv.price)
                        matches.append(((fresh_rank.get(lv.freshness, 2), dist), "BEARISH", lv, bar))

        if matches:
            matches.sort(key=lambda m: m[0])
            _, direction, best_lv, best_bar = matches[0]
            return True, direction, best_lv, best_bar

        return False, None, None, None

    @staticmethod
    def detect_ltf_breakout(
        ltf_bars: List[_Bar],
        ltf_tf: str,
        direction: str,
        since_ts: Optional[datetime] = None,
    ) -> RBPBreakoutConfirmation:
        """
        Checks if Lower Timeframe bars produced a Breakout (BO) in the rejection direction
        and computes the QML + 50% CE pullback entry inside that BO leg.
        """
        tf_label = ltf_tf.upper()
        if len(ltf_bars) < 6:
            return RBPBreakoutConfirmation(
                timeframe=ltf_tf,
                confirmed=False,
                label=f"{tf_label} BO Waiting",
            )

        window = ltf_bars[-24:]
        if since_ts is not None:
            filtered = [b for b in window if b.timestamp_utc >= since_ts]
            if len(filtered) >= 5:
                window = filtered

        if direction == "BULLISH":
            ref_slice = window[:-2] if len(window) > 4 else window[:-1]
            swing_high_bar = max(ref_slice, key=lambda b: b.high)
            bo_level = swing_high_bar.high
            bo_bars = [b for b in window[-5:] if b.close > bo_level]
            if bo_bars:
                bo_bar = bo_bars[-1]
                origin = min(window, key=lambda b: b.low)
                qml_ce = round((origin.open + origin.low) / 2.0, 5)
                return RBPBreakoutConfirmation(
                    timeframe=ltf_tf,
                    confirmed=True,
                    direction="BULLISH",
                    bo_level=round(bo_level, 5),
                    bo_close=round(bo_bar.close, 5),
                    qml_ce_price=qml_ce,
                    label=f"{tf_label} BO Confirmed",
                )
            return RBPBreakoutConfirmation(
                timeframe=ltf_tf,
                confirmed=False,
                direction="BULLISH",
                bo_level=round(bo_level, 5),
                label=f"{tf_label} BO Pending (> {bo_level:.2f})",
            )
        else:
            ref_slice = window[:-2] if len(window) > 4 else window[:-1]
            swing_low_bar = min(ref_slice, key=lambda b: b.low)
            bo_level = swing_low_bar.low
            bo_bars = [b for b in window[-5:] if b.close < bo_level]
            if bo_bars:
                bo_bar = bo_bars[-1]
                origin = max(window, key=lambda b: b.high)
                qml_ce = round((origin.open + origin.high) / 2.0, 5)
                return RBPBreakoutConfirmation(
                    timeframe=ltf_tf,
                    confirmed=True,
                    direction="BEARISH",
                    bo_level=round(bo_level, 5),
                    bo_close=round(bo_bar.close, 5),
                    qml_ce_price=qml_ce,
                    label=f"{tf_label} BO Confirmed",
                )
            return RBPBreakoutConfirmation(
                timeframe=ltf_tf,
                confirmed=False,
                direction="BEARISH",
                bo_level=round(bo_level, 5),
                label=f"{tf_label} BO Pending (< {bo_level:.2f})",
            )

    @classmethod
    def evaluate_from_bars(
        cls,
        symbol: str,
        bars_by_tf: Dict[str, List[_Bar]],
        current_price: float,
        pip_size: float = 0.01,
        now_utc: Optional[datetime] = None,
    ) -> RBPAnalysisResponse:
        now = now_utc or datetime.now(timezone.utc)
        bars_1d = bars_by_tf.get("1d", [])
        bars_1w = bars_by_tf.get("1w") or cls.resample_1w(bars_1d)
        bars_4h = bars_by_tf.get("4h", [])
        bars_1h = bars_by_tf.get("1h", [])
        bars_2h = bars_by_tf.get("2h") or cls.resample_2h(bars_1h)
        bars_15m = bars_by_tf.get("15m", [])

        tf_map: Dict[str, List[_Bar]] = {
            "1w": bars_1w,
            "1d": bars_1d,
            "4h": bars_4h,
            "2h": bars_2h,
            "1h": bars_1h,
            "15m": bars_15m,
        }

        specs = [
            (RBPVariant.WRW, "WRW • Weekly Rejected Weekly", "1w", ["1d"]),
            (RBPVariant.DRD, "DRD • Daily Rejected Daily", "1d", ["4h", "2h"]),
            (RBPVariant.R4R, "4R4 • 4H Rejected 4H", "4h", ["1h", "15m"]),
        ]

        all_key_levels: List[RBPKeyLevel] = []
        variant_results: List[RBPVariantResult] = []
        best_signal: Optional[RBPSignalSetup] = None

        for variant, title, htf_tf, ltf_list in specs:
            htf_bars = tf_map.get(htf_tf, [])
            closed_htf_bars = cls._filter_closed_bars(htf_bars, htf_tf, now)
            levels = cls.detect_key_levels(closed_htf_bars, htf_tf)
            all_key_levels.extend(levels)

            rejected, direction, rejected_lv, rej_bar = cls.detect_htf_rejection(closed_htf_bars, levels)
            bo_checks: List[RBPBreakoutConfirmation] = []
            confirmed_bo: Optional[RBPBreakoutConfirmation] = None
            signal: Optional[RBPSignalSetup] = None

            if rejected and direction and rejected_lv:
                for ltf_tf in ltf_list:
                    chk = cls.detect_ltf_breakout(
                        tf_map.get(ltf_tf, []),
                        ltf_tf,
                        direction,
                        since_ts=rej_bar.timestamp_utc if rej_bar else None,
                    )
                    bo_checks.append(chk)
                    if chk.confirmed and confirmed_bo is None:
                        confirmed_bo = chk

                if confirmed_bo:
                    entry = confirmed_bo.qml_ce_price or rejected_lv.ce_price
                    sl_buf = max(pip_size * 15, abs(rejected_lv.zone_high - rejected_lv.zone_low) * 0.25)

                    if direction == "BULLISH":
                        sl = round(min(rejected_lv.zone_low, rej_bar.low if rej_bar else rejected_lv.zone_low) - sl_buf, 5)
                        risk = max(abs(entry - sl), pip_size * 5)
                        tp1 = round(confirmed_bo.bo_level or (entry + risk * 2.0), 5)
                        if tp1 <= entry + risk * 0.5:
                            tp1 = round(entry + risk * 2.0, 5)
                        tp2 = round(entry + max((tp1 - entry) * 1.8, risk * 3.5), 5)
                        action = "BUY"
                    else:
                        sl = round(max(rejected_lv.zone_high, rej_bar.high if rej_bar else rejected_lv.zone_high) + sl_buf, 5)
                        risk = max(abs(sl - entry), pip_size * 5)
                        tp1 = round(confirmed_bo.bo_level or (entry - risk * 2.0), 5)
                        if tp1 >= entry - risk * 0.5:
                            tp1 = round(entry - risk * 2.0, 5)
                        tp2 = round(entry - max((entry - tp1) * 1.8, risk * 3.5), 5)
                        action = "SELL"

                    rr = round(abs(tp1 - entry) / max(abs(entry - sl), 1e-6), 2)
                    dist_pct = abs(current_price - entry) / max(abs(entry), 1e-6)
                    sig_status = "SIGNAL_READY" if dist_pct <= 0.008 else "WAITING_PULLBACK"

                    signal = RBPSignalSetup(
                        action=action,
                        variant=variant,
                        key_level_type=rejected_lv.level_type,
                        bo_timeframe=f"{confirmed_bo.timeframe.upper()} BO",
                        entry_price=round(entry, 5),
                        stop_loss=sl,
                        tp1=tp1,
                        tp2_extreme=tp2,
                        risk_reward=max(rr, 1.5),
                        confidence=90 if sig_status == "SIGNAL_READY" else 84,
                        status=sig_status,
                        summary=(
                            f"{variant.value}: {htf_tf.upper()} rejected {rejected_lv.level_type.value} "
                            f"({rejected_lv.price:.2f}) + {confirmed_bo.timeframe.upper()} BO confirmed. "
                            f"Monitoring pullback ({action})."
                        ),
                    )
                    if best_signal is None or (sig_status == "SIGNAL_READY" and best_signal.status != "SIGNAL_READY"):
                        best_signal = signal

                    status_str = sig_status
                    explanation = signal.summary
                else:
                    status_str = "WAITING_BO"
                    bo_opts = " or ".join(f"{tf.upper()} BO" for tf in ltf_list)
                    explanation = (
                        f"{htf_tf.upper()} rejected {rejected_lv.level_type.value} @ {rejected_lv.price:.2f} "
                        f"({direction}). Monitoring for {bo_opts} confirmation."
                    )
            else:
                status_str = "MONITORING"
                for ltf_tf in ltf_list:
                    bo_checks.append(
                        RBPBreakoutConfirmation(
                            timeframe=ltf_tf,
                            confirmed=False,
                            label=f"{ltf_tf.upper()} BO Waiting",
                        )
                    )
                explanation = (
                    f"Scanning {htf_tf.upper()} MSNR Key Levels (QM, V Shape, A Shape, RBS, SBR) "
                    f"for {variant.value} rejection."
                )

            variant_results.append(
                RBPVariantResult(
                    variant=variant,
                    title=title,
                    htf_timeframe=htf_tf,
                    ltf_bo_options=[f"{tf.upper()} BO" for tf in ltf_list],
                    status=status_str,
                    rejection_detected=rejected,
                    rejection_direction=direction,
                    rejected_key_level=rejected_lv,
                    bo_checks=bo_checks,
                    confirmed_bo=confirmed_bo,
                    signal=signal,
                    explanation=explanation,
                )
            )

        return RBPAnalysisResponse(
            symbol=symbol.upper(),
            current_price=round(current_price, 5),
            pip_size=pip_size,
            timestamp_utc=now,
            active_signal=best_signal,
            variants=variant_results,
            key_levels=all_key_levels[:18],
        )

    async def analyze_symbol(self, symbol: str) -> RBPAnalysisResponse:
        sym = symbol.upper()
        pip_size = 0.01 if ("XAU" in sym or "JPY" in sym or "STEP" in sym or "STP" in sym) else 0.0001
        bars_by_tf: Dict[str, List[_Bar]] = {}

        if self.db is not None:
            inst_res = await self.db.execute(select(Instrument).where(Instrument.symbol == sym))
            inst = inst_res.scalar_one_or_none()
            if inst and inst.pip_size:
                pip_size = float(inst.pip_size)

            candle_svc = CandleService(self.db)
            for tf, lim in [("1d", 120), ("4h", 120), ("1h", 120), ("15m", 120)]:
                try:
                    raw = await candle_svc.get_candles(symbol=sym, timeframe=tf, limit=lim, auto_fetch=True)
                    bars_by_tf[tf] = self._to_bars(raw)
                except Exception:
                    bars_by_tf[tf] = []

        current_price = 0.0
        for tf in ("15m", "1h", "4h", "1d"):
            if bars_by_tf.get(tf):
                current_price = bars_by_tf[tf][-1].close
                break

        return self.evaluate_from_bars(
            symbol=sym,
            bars_by_tf=bars_by_tf,
            current_price=current_price,
            pip_size=pip_size,
        )
