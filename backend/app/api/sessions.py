from datetime import datetime, timezone
from typing import Dict, Any, Optional
from fastapi import APIRouter

router = APIRouter(prefix="/sessions", tags=["Trading Sessions"])


def _build_session_state(now: Optional[datetime] = None) -> Dict[str, Any]:
    """
    Authoritative Asia / London / New York windows used by the daily profile engine.
    Asia 00–07, London 07–13, New York 12–20 UTC (overlap 12–16).
    """
    now = now or datetime.now(timezone.utc)
    hour = now.hour

    asia_active = 0 <= hour < 7
    london_active = 7 <= hour < 13
    ny_active = 12 <= hour < 20
    is_overlap = 12 <= hour < 16

    active = []
    if asia_active:
        active.append("asia")
    if london_active:
        active.append("london")
    if ny_active:
        active.append("new_york")

    if is_overlap:
        primary_session = "LONDON / NY OVERLAP"
        overlap_name = "London - New York Overlap"
    elif ny_active:
        primary_session = "NEW YORK"
        overlap_name = None
    elif london_active:
        primary_session = "LONDON"
        overlap_name = None
    elif asia_active:
        primary_session = "ASIA"
        overlap_name = None
    else:
        primary_session = "OFF_HOURS"
        overlap_name = None

    def window(name: str, start: str, end: str, is_active: bool) -> Dict[str, Any]:
        return {
            "name": name,
            "timezone_name": "UTC",
            "is_active": is_active,
            "local_start_time": start,
            "local_end_time": end,
            "current_local_time": now.strftime("%H:%M"),
            "start_utc": start,
            "end_utc": end,
            "start": start,
            "end": end,
            "status": "ACTIVE" if is_active else ("COMPLETED" if _ended(hour, end) else "UPCOMING"),
        }

    def _ended(h: int, end_hhmm: str) -> bool:
        end_h = int(end_hhmm.split(":")[0])
        return h >= end_h

    return {
        "timestamp_utc": now.isoformat(),
        "active_sessions": active,
        "is_overlap": is_overlap,
        "overlap_name": overlap_name,
        "primary_session": primary_session,
        "session_windows": {
            "asia": window("Asia", "00:00", "07:00", asia_active),
            "london": window("London", "07:00", "13:00", london_active),
            "new_york": window("New York", "12:00", "20:00", ny_active),
        },
        "session_levels": {},
    }


@router.get("/current")
async def get_current_session():
    """
    Returns real-time Asia / London / New York session status and overlap window.
    """
    return _build_session_state()
