class ProfileSignal {
  final String action;
  final double entryPrice;
  final double stopLoss;
  final double takeProfit1;
  final double takeProfit2;
  final double riskReward;
  final int confidence;
  final String grade;
  final String triggerRule;
  final String invalidation;
  final String status;

  ProfileSignal({
    required this.action,
    required this.entryPrice,
    required this.stopLoss,
    required this.takeProfit1,
    required this.takeProfit2,
    required this.riskReward,
    required this.confidence,
    required this.grade,
    required this.triggerRule,
    required this.invalidation,
    this.status = 'ACTIVE',
  });

  bool get isBuy => action.toUpperCase() == 'BUY';
  bool get isSell => action.toUpperCase() == 'SELL';

  factory ProfileSignal.fromJson(Map<String, dynamic> json) {
    return ProfileSignal(
      action: json['action']?.toString() ?? 'WATCH',
      entryPrice: (json['entry_price'] as num?)?.toDouble() ?? 0,
      stopLoss: (json['stop_loss'] as num?)?.toDouble() ?? 0,
      takeProfit1: (json['take_profit_1'] as num?)?.toDouble() ?? 0,
      takeProfit2: (json['take_profit_2'] as num?)?.toDouble() ?? 0,
      riskReward: (json['risk_reward'] as num?)?.toDouble() ?? 0,
      confidence: (json['confidence'] as num?)?.toInt() ?? 0,
      grade: json['grade']?.toString() ?? '',
      triggerRule: json['trigger_rule']?.toString() ?? '',
      invalidation: json['invalidation']?.toString() ?? '',
      status: json['status']?.toString() ?? 'ACTIVE',
    );
  }
}

class SessionBox {
  final String name;
  final String label;
  final String color;
  final String startUtc;
  final String endUtc;
  final bool isActive;
  final bool isCompleted;
  final double? high;
  final double? low;
  final double? open;
  final double? close;
  final double? rangePoints;
  final double? rangePips;
  final double? equilibrium;
  final bool sweptPrevious;
  final String? sweepTarget;

  SessionBox({
    required this.name,
    required this.label,
    required this.color,
    required this.startUtc,
    required this.endUtc,
    required this.isActive,
    required this.isCompleted,
    this.high,
    this.low,
    this.open,
    this.close,
    this.rangePoints,
    this.rangePips,
    this.equilibrium,
    this.sweptPrevious = false,
    this.sweepTarget,
  });

  bool get hasRange => high != null && low != null;

  factory SessionBox.fromJson(Map<String, dynamic> json) {
    return SessionBox(
      name: json['name']?.toString() ?? '',
      label: json['label']?.toString() ?? '',
      color: json['color']?.toString() ?? 'blue',
      startUtc: json['start_utc']?.toString() ?? '',
      endUtc: json['end_utc']?.toString() ?? '',
      isActive: json['is_active'] == true,
      isCompleted: json['is_completed'] == true,
      high: (json['high'] as num?)?.toDouble(),
      low: (json['low'] as num?)?.toDouble(),
      open: (json['open'] as num?)?.toDouble(),
      close: (json['close'] as num?)?.toDouble(),
      rangePoints: (json['range_points'] as num?)?.toDouble(),
      rangePips: (json['range_pips'] as num?)?.toDouble(),
      equilibrium: (json['equilibrium'] as num?)?.toDouble(),
      sweptPrevious: json['swept_previous'] == true,
      sweepTarget: json['sweep_target']?.toString(),
    );
  }
}

class DailyProfile {
  final String symbol;
  final double currentPrice;
  final double pipSize;
  final String timestampUtc;
  final String currentSession;
  final bool isOverlap;
  final String? overlapName;
  final String profileType;
  final String profileTitle;
  final String profilePhase;
  final String summary;
  final Map<String, double> keyLevels;
  final SessionBox asia;
  final SessionBox london;
  final SessionBox newYork;
  final ProfileSignal? signal;

  DailyProfile({
    required this.symbol,
    required this.currentPrice,
    required this.pipSize,
    required this.timestampUtc,
    required this.currentSession,
    required this.isOverlap,
    this.overlapName,
    required this.profileType,
    required this.profileTitle,
    required this.profilePhase,
    required this.summary,
    required this.keyLevels,
    required this.asia,
    required this.london,
    required this.newYork,
    this.signal,
  });

  bool get hasActiveSignal =>
      signal != null && (signal!.isBuy || signal!.isSell);

  /// Human-readable short label for watchlist rows
  String get shortProfileLabel {
    switch (profileType) {
      case 'NY_REVERSAL_BEARISH':
        return 'NY Reversal ↓';
      case 'NY_REVERSAL_BULLISH':
        return 'NY Reversal ↑';
      case 'NY_MANIPULATION_BEARISH':
        return 'NY Manip ↓';
      case 'NY_MANIPULATION_BULLISH':
        return 'NY Manip ↑';
      case 'LONDON_MANIPULATION_NY_CONTINUATION_BULLISH':
        return 'LDN→NY Cont ↑';
      case 'LONDON_MANIPULATION_NY_CONTINUATION_BEARISH':
        return 'LDN→NY Cont ↓';
      default:
        return 'Monitoring';
    }
  }

  factory DailyProfile.fromJson(Map<String, dynamic> json) {
    final levels = <String, double>{};
    final rawLevels = json['key_levels'];
    if (rawLevels is Map) {
      rawLevels.forEach((k, v) {
        if (v is num) levels[k.toString()] = v.toDouble();
      });
    }

    return DailyProfile(
      symbol: json['symbol']?.toString() ?? '',
      currentPrice: (json['current_price'] as num?)?.toDouble() ?? 0,
      pipSize: (json['pip_size'] as num?)?.toDouble() ?? 0.01,
      timestampUtc: json['timestamp_utc']?.toString() ?? '',
      currentSession: json['current_session']?.toString() ?? '',
      isOverlap: json['is_overlap'] == true,
      overlapName: json['overlap_name']?.toString(),
      profileType: json['profile_type']?.toString() ?? 'ACCUMULATION_IN_PROGRESS',
      profileTitle: json['profile_title']?.toString() ?? '',
      profilePhase: json['profile_phase']?.toString() ?? 'ACCUMULATION',
      summary: json['summary']?.toString() ?? '',
      keyLevels: levels,
      asia: SessionBox.fromJson(Map<String, dynamic>.from(json['asia'] ?? {})),
      london: SessionBox.fromJson(Map<String, dynamic>.from(json['london'] ?? {})),
      newYork: SessionBox.fromJson(Map<String, dynamic>.from(json['new_york'] ?? {})),
      signal: json['signal'] != null
          ? ProfileSignal.fromJson(Map<String, dynamic>.from(json['signal']))
          : null,
    );
  }
}
