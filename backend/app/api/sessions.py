from datetime import datetime, timezone
from typing import Dict, Any, Optional
from zoneinfo import ZoneInfo
from fastapi import APIRouter

router = APIRouter(prefix="/sessions", tags=["Trading Sessions"])

NY_TZ = ZoneInfo("America/New_York")


def _build_session_state(now: Optional[datetime] = None) -> Dict[str, Any]:
    """
    ICT / New York clock-aligned Asia / London / New York & Judas Swing windows:
      - NY Midnight Open: 00:00 America/New_York
      - ICT Judas Swing Window: 00:00–05:00 AM NY (London Open @ 03:00 AM NY)
      - Asia: 00:00–07:00 UTC
      - London: 03:00–08:00 NY (08:00–13:00 UTC EST / 07:00–12:00 UTC EDT)
      - New York: 07:00–16:00 NY (12:00–21:00 UTC EST / 11:00–20:00 UTC EDT)
      - London / NY Overlap: 07:00–11:00 NY
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_ny = now.astimezone(NY_TZ)

    utc_h = now.hour
    ny_h = now_ny.hour

    asia_active = 0 <= utc_h < 7
    judas_window = 0 <= ny_h < 5
    london_active = 3 <= ny_h < 8
    ny_active = 7 <= ny_h < 16
    is_overlap = 7 <= ny_h < 11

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
        primary_session = "LONDON (JUDAS SWING)" if judas_window else "LONDON"
        overlap_name = None
    elif asia_active:
        primary_session = "ASIA (JUDAS WINDOW)" if judas_window else "ASIA"
        overlap_name = None
    else:
        primary_session = "OFF_HOURS"
        overlap_name = None

    # Compute dynamic UTC start/end for London & NY based on current NY DST offset
    ny_offset = now_ny.utcoffset()
    offset_hours = int(ny_offset.total_seconds() // 3600) if ny_offset else -5

    def _ny_to_utc_str(h_ny: int) -> str:
        return f"{(h_ny - offset_hours) % 24:02d}:00"

    lon_start_utc = _ny_to_utc_str(3)
    lon_end_utc = _ny_to_utc_str(8)
    ny_start_utc = _ny_to_utc_str(7)
    ny_end_utc = _ny_to_utc_str(16)

    def window(name: str, start: str, end: str, is_active: bool, tz_name: str = "UTC") -> Dict[str, Any]:
        return {
            "name": name,
            "timezone_name": tz_name,
            "is_active": is_active,
            "local_start_time": start,
            "local_end_time": end,
            "current_local_time": now_ny.strftime("%H:%M") if tz_name == "America/New_York" else now.strftime("%H:%M"),
            "start_utc": start,
            "end_utc": end,
            "start": start,
            "end": end,
            "status": "ACTIVE" if is_active else "UPCOMING",
        }

    return {
        "timestamp_utc": now.isoformat(),
        "ny_time": now_ny.strftime("%Y-%m-%d %H:%M %Z"),
        "judas_swing_window_active": judas_window,
        "active_sessions": active,
        "is_overlap": is_overlap,
        "overlap_name": overlap_name,
        "primary_session": primary_session,
        "session_windows": {
            "asia": window("Asia", "00:00", "07:00", asia_active),
            "judas_swing": window("Judas Swing (00:00-05:00 NY)", _ny_to_utc_str(0), _ny_to_utc_str(5), judas_window, "America/New_York"),
            "london": window("London (03:00-08:00 NY)", lon_start_utc, lon_end_utc, london_active),
            "new_york": window("New York (07:00-16:00 NY)", ny_start_utc, ny_end_utc, ny_active),
        },
        "session_levels": {},
    }


@router.get("/current")
async def get_current_session():
    """
    Returns real-time session status, active sessions, Judas Swing window (00:00–05:00 NY),
    and London-New York overlap.
    """
    return _build_session_state()
