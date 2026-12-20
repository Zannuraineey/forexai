import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import httpx

logger = logging.getLogger("forex_ai.fedwatch")


class FedWatchService:
    """
    Fetches live CME 30-Day Fed Funds Futures (ZQ=F) pricing — the exact
    underlying contract used by the CME FedWatch Tool — to compute real,
    non-guessed Left (Ease/Hold) vs Right (Hike/Higher Rate) probabilities.
    """

    ZQ_URL = "https://query1.finance.yahoo.com/v8/finance/chart/ZQ=F?range=5d&interval=1d"

    @classmethod
    async def get_live_fedwatch(cls) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    cls.ZQ_URL,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; ForexAI/2.0)"},
                )
            if resp.status_code != 200:
                raise RuntimeError(f"ZQ=F HTTP {resp.status_code}")

            data = resp.json()
            meta = data["chart"]["result"][0]["meta"]
            zq_price = float(meta["regularMarketPrice"])
            zq_prev = float(meta.get("chartPreviousClose") or zq_price)

            implied_rate = round(100.0 - zq_price, 4)
            prev_implied_rate = round(100.0 - zq_prev, 4)

            # Bracket the implied rate into 25 bps (0.25%) Fed target steps.
            # Midpoint of each 25bps bracket sits at N*0.25 + 0.125 (e.g. 4.125% for 4.00-4.25, 4.375% for 4.25-4.50).
            step = 0.25
            base_bracket = (int((implied_rate - 0.125) // step)) * step
            lower_mid = base_bracket + 0.125
            upper_mid = lower_mid + step

            right_ratio = max(0.0, min(1.0, (implied_rate - lower_mid) / step))
            right_pct = round(right_ratio * 100.0, 1)
            left_pct = round(100.0 - right_pct, 1)

            low_bps = f"{int(round(base_bracket * 100))}-{int(round((base_bracket + step) * 100))}"
            high_bps = f"{int(round((base_bracket + step) * 100))}-{int(round((base_bracket + 2 * step) * 100))}"

            usd_bullish = right_pct >= 50.0
            fedwatch_bias = "USD_BULLISH" if usd_bullish else "USD_BEARISH"
            xauusd_bias = "BEARISH" if usd_bullish else "BULLISH"

            rate_delta_bps = round((implied_rate - prev_implied_rate) * 100.0, 1)
            summary = (
                f"Live CME ZQ=F @ {zq_price:.3f} (Implied Rate {implied_rate:.2f}%, "
                f"{rate_delta_bps:+.1f} bps vs prev). "
                f"Left ({low_bps} bps): {left_pct:.1f}% | Right ({high_bps} bps): {right_pct:.1f}% → "
                f"{'USD Bullish / XAUUSD Bearish' if usd_bullish else 'USD Bearish / XAUUSD Bullish'}."
            )

            return {
                "is_live": True,
                "source": "CME 30-Day Fed Funds Futures (ZQ=F)",
                "timestamp_utc": now.isoformat(),
                "zq_price": round(zq_price, 4),
                "zq_prev_close": round(zq_prev, 4),
                "implied_rate_pct": implied_rate,
                "prev_implied_rate_pct": prev_implied_rate,
                "rate_delta_bps": rate_delta_bps,
                "left_label": f"{low_bps} bps",
                "right_label": f"{high_bps} bps",
                "left_pct": left_pct,
                "right_pct": right_pct,
                "fedwatch_bias": fedwatch_bias,
                "xauusd_bias": xauusd_bias,
                "summary": summary,
            }
        except Exception as e:
            logger.warning("Failed to fetch live CME ZQ=F FedWatch data: %s", e)
            return {
                "is_live": False,
                "source": "UNAVAILABLE",
                "timestamp_utc": now.isoformat(),
                "left_label": "Left",
                "right_label": "Right",
                "left_pct": None,
                "right_pct": None,
                "fedwatch_bias": "UNAVAILABLE",
                "xauusd_bias": "NEUTRAL",
                "summary": "Live CME FedWatch / ZQ=F data temporarily unavailable. Open CME Tool to inspect.",
            }

    @classmethod
    def compare_with_event(cls, fedwatch: Dict[str, Any], event: Optional[Any]) -> Dict[str, Any]:
        """
        Compares live CME FedWatch Left/Right probabilities with a Forex Factory event
        (Forecast/Actual vs Previous) without guessing.
        """
        if not event:
            return {
                "status": "NO_EVENT",
                "event_bias": "NEUTRAL",
                "combined_xauusd_bias": fedwatch.get("xauusd_bias", "NEUTRAL"),
                "verdict": fedwatch.get("summary", "Select an event to compare."),
            }

        cur = (getattr(event, "currency", "") or "").upper()
        actual = getattr(event, "actual", None)
        forecast = getattr(event, "forecast", None)
        previous = getattr(event, "previous", None)
        title = getattr(event, "title", "")
        unit = getattr(event, "unit", "")

        ref = actual if actual is not None else forecast
        metric_name = "Actual" if actual is not None else "Forecast"

        event_xau_bias = "NEUTRAL"
        event_summary = f"{cur} {title}: missing Forecast/Previous data."
        if ref is not None and previous is not None:
            diff = ref - previous
            if abs(diff) < 1e-6:
                event_summary = f"{cur} {metric_name} matches Previous ({ref}{unit}) → Neutral."
            elif cur == "USD":
                if diff > 0:
                    event_xau_bias = "BEARISH"
                    event_summary = f"USD {metric_name} > Previous ({ref} vs {previous}{unit}) → USD Stronger → XAUUSD SELL."
                else:
                    event_xau_bias = "BULLISH"
                    event_summary = f"USD {metric_name} < Previous ({ref} vs {previous}{unit}) → USD Weaker → XAUUSD BUY."
            else:
                direction = "Stronger" if diff > 0 else "Weaker"
                event_summary = f"{cur} {metric_name} {'>' if diff > 0 else '<'} Previous ({ref} vs {previous}{unit}) → {cur} {direction}."

        fw_live = fedwatch.get("is_live", False)
        fw_xau = fedwatch.get("xauusd_bias", "NEUTRAL")

        if not fw_live:
            return {
                "status": "EVENT_ONLY",
                "event_bias": event_xau_bias,
                "combined_xauusd_bias": event_xau_bias,
                "verdict": f"{event_summary} (CME live feed unavailable)",
            }

        if event_xau_bias == "NEUTRAL":
            return {
                "status": "FEDWATCH_ONLY",
                "event_bias": "NEUTRAL",
                "combined_xauusd_bias": fw_xau,
                "verdict": f"{event_summary} | CME FedWatch: XAUUSD {fw_xau}.",
            }

        if event_xau_bias == fw_xau:
            action = "SELL" if fw_xau == "BEARISH" else "BUY"
            return {
                "status": "ALIGNED_CONFLUENCE",
                "event_bias": event_xau_bias,
                "combined_xauusd_bias": fw_xau,
                "verdict": f"STRONG XAUUSD {action} CONFLUENCE: {event_summary} + CME FedWatch ({fedwatch.get('right_pct')}% vs {fedwatch.get('left_pct')}%).",
            }

        return {
            "status": "MIXED_CONFLICT",
            "event_bias": event_xau_bias,
            "combined_xauusd_bias": "NEUTRAL",
            "verdict": f"CONFLICTING SIGNALS: Event indicates XAUUSD {event_xau_bias}, while CME FedWatch indicates XAUUSD {fw_xau}. Wait for RBP / Daily Profile confirmation.",
        }
