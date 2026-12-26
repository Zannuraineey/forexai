from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field

class ProfilePhase(str, Enum):
    ACCUMULATION = "ACCUMULATION"
    MANIPULATION = "MANIPULATION"
    DISPLACEMENT = "DISPLACEMENT"
    CONTINUATION = "CONTINUATION"
    DISTRIBUTION = "DISTRIBUTION"

class DailyProfileType(str, Enum):
    """
    Eight canonical Asia → London → New York session behaviours:

    1. NY_REVERSAL_BEARISH          — London bullish expansion, NY sweeps high & reverses down
    2. NY_MANIPULATION_BEARISH      — Asia/London range, NY Judas spike high then sells
    3. NY_MANIPULATION_BEARISH      — (variant) same bearish Judas after range
    4. NY_MANIPULATION_BULLISH      — Asia/London range, NY Judas spike low then buys
    5. NY_MANIPULATION_BULLISH      — (variant) same bullish Judas after range
    6. NY_REVERSAL_BULLISH          — London bearish expansion, NY sweeps low & reverses up
    7. LONDON_MANIPULATION_NY_CONTINUATION_BULLISH  — London sweeps Asia low, NY continues up
    8. LONDON_MANIPULATION_NY_CONTINUATION_BEARISH  — London sweeps Asia high, NY continues down
    """
    NY_REVERSAL_BEARISH = "NY_REVERSAL_BEARISH"                                          # Image 1
    NY_MANIPULATION_BEARISH = "NY_MANIPULATION_BEARISH"                                  # Images 2–3
    NY_MANIPULATION_BULLISH = "NY_MANIPULATION_BULLISH"                                  # Images 4–5
    NY_REVERSAL_BULLISH = "NY_REVERSAL_BULLISH"                                          # Image 6
    LONDON_MANIPULATION_NY_CONTINUATION_BULLISH = "LONDON_MANIPULATION_NY_CONTINUATION_BULLISH"  # Image 7
    LONDON_MANIPULATION_NY_CONTINUATION_BEARISH = "LONDON_MANIPULATION_NY_CONTINUATION_BEARISH"  # Image 8
    ACCUMULATION_IN_PROGRESS = "ACCUMULATION_IN_PROGRESS"

class SessionBox(BaseModel):
    name: str # "ASIA", "LONDON", "NEW_YORK"
    label: str # "Asian Accumulation", "London Manipulation/Expansion", "New York Decision"
    color: str # "amber", "blue", "green"
    start_utc: str
    end_utc: str
    is_active: bool
    is_completed: bool
    high: Optional[float] = None
    low: Optional[float] = None
    open: Optional[float] = None
    close: Optional[float] = None
    range_points: Optional[float] = None
    range_pips: Optional[float] = None
    equilibrium: Optional[float] = None # 50% level
    swept_previous: bool = False
    sweep_target: Optional[str] = None # e.g. "SWEPT_ASIA_LOW", "SWEPT_LONDON_HIGH"

class ProfileSignal(BaseModel):
    action: str # "BUY", "SELL", "WATCH"
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    risk_reward: float
    confidence: int # e.g. 88
    grade: str # "Grade A+", "Grade A"
    trigger_rule: str
    invalidation: str
    status: str = "ACTIVE"

class JudasStep(BaseModel):
    step: int
    title: str
    status: str  # "DONE", "ACTIVE", "WAITING"
    detail: str
    price: Optional[float] = None


class DailyProfileResponse(BaseModel):
    symbol: str
    current_price: float
    pip_size: float
    timestamp_utc: datetime
    ny_time: Optional[str] = None
    judas_swing_window_active: bool = False
    market_open: bool = True
    asset_class: str = "FOREX"
    session_note: Optional[str] = None
    current_session: str
    is_overlap: bool
    overlap_name: Optional[str] = None
    profile_type: DailyProfileType
    profile_title: str
    profile_phase: ProfilePhase
    summary: str
    key_levels: Dict[str, float]
    midnight_open: Optional[float] = None
    judas_high: Optional[float] = None
    judas_low: Optional[float] = None
    mss_level: Optional[float] = None
    fvg_high: Optional[float] = None
    fvg_low: Optional[float] = None
    ob_high: Optional[float] = None
    ob_low: Optional[float] = None
    entry_timeframe: Optional[str] = None
    judas_steps: List[JudasStep] = Field(default_factory=list)
    asia: SessionBox
    london: SessionBox
    new_york: SessionBox
    signal: Optional[ProfileSignal] = None
