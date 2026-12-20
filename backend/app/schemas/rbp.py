from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class RBPVariant(str, Enum):
    WRW = "WRW"   # Weekly Rejected Weekly -> 1D BO
    DRD = "DRD"   # Daily Rejected Daily -> 4H BO or 2H BO
    R4R = "4R4"   # 4H Rejected 4H -> 1H BO or 15m BO


class MSNRKeyLevelType(str, Enum):
    QM = "QM"
    V_SHAPE = "V_SHAPE"
    A_SHAPE = "A_SHAPE"
    RBS = "RBS"
    SBR = "SBR"


class RBPKeyLevel(BaseModel):
    level_type: MSNRKeyLevelType
    direction: str  # "BULLISH" (support/demand) or "BEARISH" (resistance/supply)
    timeframe: str  # "1w", "1d", "4h"
    price: float
    ce_price: float  # 50% Consequent Encroachment
    zone_high: float
    zone_low: float
    touches: int = 1
    freshness: str = "FRESH"  # FRESH, TESTED, EXHAUSTED
    label: str  # e.g. "QML • use CE", "Classic V", "RBS"


class RBPBreakoutConfirmation(BaseModel):
    timeframe: str  # "1d", "4h", "2h", "1h", "15m"
    confirmed: bool = False
    direction: Optional[str] = None  # "BULLISH" or "BEARISH"
    bo_level: Optional[float] = None
    bo_close: Optional[float] = None
    qml_ce_price: Optional[float] = None
    label: str  # e.g. "4H BO Confirmed", "2H BO Pending"


class RBPSignalSetup(BaseModel):
    action: str  # "BUY" or "SELL"
    variant: RBPVariant
    key_level_type: MSNRKeyLevelType
    bo_timeframe: str  # e.g. "4H BO", "2H BO", "1D BO", "1H BO", "15m BO"
    entry_price: float  # QML / 50% CE pullback entry
    stop_loss: float
    tp1: float
    tp2_extreme: float
    risk_reward: float
    confidence: int
    status: str  # "SIGNAL_READY", "WAITING_PULLBACK"
    summary: str


class RBPVariantResult(BaseModel):
    variant: RBPVariant
    title: str  # e.g. "WRW • Weekly Rejected Weekly"
    htf_timeframe: str  # "1w", "1d", "4h"
    ltf_bo_options: List[str]  # ["1D BO"], ["4H BO", "2H BO"], ["1H BO", "15M BO"]
    status: str  # "SIGNAL_READY", "WAITING_PULLBACK", "WAITING_BO", "MONITORING"
    rejection_detected: bool = False
    rejection_direction: Optional[str] = None  # "BULLISH" or "BEARISH"
    rejected_key_level: Optional[RBPKeyLevel] = None
    bo_checks: List[RBPBreakoutConfirmation] = Field(default_factory=list)
    confirmed_bo: Optional[RBPBreakoutConfirmation] = None
    signal: Optional[RBPSignalSetup] = None
    explanation: str


class RBPAnalysisResponse(BaseModel):
    symbol: str
    current_price: float
    pip_size: float
    timestamp_utc: datetime
    active_signal: Optional[RBPSignalSetup] = None
    variants: List[RBPVariantResult] = Field(default_factory=list)
    key_levels: List[RBPKeyLevel] = Field(default_factory=list)
