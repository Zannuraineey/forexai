class RBPKeyLevel {
  final String levelType; // QM, V_SHAPE, A_SHAPE, RBS, SBR
  final String direction; // BULLISH, BEARISH
  final String timeframe;
  final double price;
  final double cePrice;
  final double zoneHigh;
  final double zoneLow;
  final int touches;
  final String freshness;
  final String label;

  RBPKeyLevel({
    required this.levelType,
    required this.direction,
    required this.timeframe,
    required this.price,
    required this.cePrice,
    required this.zoneHigh,
    required this.zoneLow,
    required this.touches,
    required this.freshness,
    required this.label,
  });

  factory RBPKeyLevel.fromJson(Map<String, dynamic> json) {
    return RBPKeyLevel(
      levelType: (json['level_type'] ?? '').toString(),
      direction: (json['direction'] ?? 'BULLISH').toString(),
      timeframe: (json['timeframe'] ?? '').toString(),
      price: (json['price'] as num?)?.toDouble() ?? 0.0,
      cePrice: (json['ce_price'] as num?)?.toDouble() ?? 0.0,
      zoneHigh: (json['zone_high'] as num?)?.toDouble() ?? 0.0,
      zoneLow: (json['zone_low'] as num?)?.toDouble() ?? 0.0,
      touches: (json['touches'] as num?)?.toInt() ?? 1,
      freshness: (json['freshness'] ?? 'FRESH').toString(),
      label: (json['label'] ?? '').toString(),
    );
  }
}

class RBPBreakoutConfirmation {
  final String timeframe;
  final bool confirmed;
  final String? direction;
  final double? boLevel;
  final double? boClose;
  final double? qmlCePrice;
  final String label;

  RBPBreakoutConfirmation({
    required this.timeframe,
    required this.confirmed,
    this.direction,
    this.boLevel,
    this.boClose,
    this.qmlCePrice,
    required this.label,
  });

  factory RBPBreakoutConfirmation.fromJson(Map<String, dynamic> json) {
    return RBPBreakoutConfirmation(
      timeframe: (json['timeframe'] ?? '').toString(),
      confirmed: json['confirmed'] == true,
      direction: json['direction']?.toString(),
      boLevel: (json['bo_level'] as num?)?.toDouble(),
      boClose: (json['bo_close'] as num?)?.toDouble(),
      qmlCePrice: (json['qml_ce_price'] as num?)?.toDouble(),
      label: (json['label'] ?? '').toString(),
    );
  }
}

class RBPSignalSetup {
  final String action;
  final String variant;
  final String keyLevelType;
  final String boTimeframe;
  final double entryPrice;
  final double stopLoss;
  final double tp1;
  final double tp2Extreme;
  final double riskReward;
  final int confidence;
  final String status;
  final String summary;

  RBPSignalSetup({
    required this.action,
    required this.variant,
    required this.keyLevelType,
    required this.boTimeframe,
    required this.entryPrice,
    required this.stopLoss,
    required this.tp1,
    required this.tp2Extreme,
    required this.riskReward,
    required this.confidence,
    required this.status,
    required this.summary,
  });

  factory RBPSignalSetup.fromJson(Map<String, dynamic> json) {
    return RBPSignalSetup(
      action: (json['action'] ?? 'BUY').toString(),
      variant: (json['variant'] ?? '').toString(),
      keyLevelType: (json['key_level_type'] ?? '').toString(),
      boTimeframe: (json['bo_timeframe'] ?? '').toString(),
      entryPrice: (json['entry_price'] as num?)?.toDouble() ?? 0.0,
      stopLoss: (json['stop_loss'] as num?)?.toDouble() ?? 0.0,
      tp1: (json['tp1'] as num?)?.toDouble() ?? 0.0,
      tp2Extreme: (json['tp2_extreme'] as num?)?.toDouble() ?? 0.0,
      riskReward: (json['risk_reward'] as num?)?.toDouble() ?? 0.0,
      confidence: (json['confidence'] as num?)?.toInt() ?? 0,
      status: (json['status'] ?? '').toString(),
      summary: (json['summary'] ?? '').toString(),
    );
  }
}

class RBPVariantResult {
  final String variant; // WRW, DRD, 4R4
  final String title;
  final String htfTimeframe;
  final List<String> ltfBoOptions;
  final String status;
  final bool rejectionDetected;
  final String? rejectionDirection;
  final RBPKeyLevel? rejectedKeyLevel;
  final List<RBPBreakoutConfirmation> boChecks;
  final RBPBreakoutConfirmation? confirmedBo;
  final RBPSignalSetup? signal;
  final String explanation;

  RBPVariantResult({
    required this.variant,
    required this.title,
    required this.htfTimeframe,
    required this.ltfBoOptions,
    required this.status,
    required this.rejectionDetected,
    this.rejectionDirection,
    this.rejectedKeyLevel,
    required this.boChecks,
    this.confirmedBo,
    this.signal,
    required this.explanation,
  });

  factory RBPVariantResult.fromJson(Map<String, dynamic> json) {
    return RBPVariantResult(
      variant: (json['variant'] ?? '').toString(),
      title: (json['title'] ?? '').toString(),
      htfTimeframe: (json['htf_timeframe'] ?? '').toString(),
      ltfBoOptions: (json['ltf_bo_options'] as List<dynamic>? ?? [])
          .map((e) => e.toString())
          .toList(),
      status: (json['status'] ?? 'MONITORING').toString(),
      rejectionDetected: json['rejection_detected'] == true,
      rejectionDirection: json['rejection_direction']?.toString(),
      rejectedKeyLevel: json['rejected_key_level'] != null
          ? RBPKeyLevel.fromJson(json['rejected_key_level'] as Map<String, dynamic>)
          : null,
      boChecks: (json['bo_checks'] as List<dynamic>? ?? [])
          .map((e) => RBPBreakoutConfirmation.fromJson(e as Map<String, dynamic>))
          .toList(),
      confirmedBo: json['confirmed_bo'] != null
          ? RBPBreakoutConfirmation.fromJson(json['confirmed_bo'] as Map<String, dynamic>)
          : null,
      signal: json['signal'] != null
          ? RBPSignalSetup.fromJson(json['signal'] as Map<String, dynamic>)
          : null,
      explanation: (json['explanation'] ?? '').toString(),
    );
  }
}

class RBPAnalysisResponse {
  final String symbol;
  final double currentPrice;
  final double pipSize;
  final RBPSignalSetup? activeSignal;
  final List<RBPVariantResult> variants;
  final List<RBPKeyLevel> keyLevels;

  RBPAnalysisResponse({
    required this.symbol,
    required this.currentPrice,
    required this.pipSize,
    this.activeSignal,
    required this.variants,
    required this.keyLevels,
  });

  factory RBPAnalysisResponse.fromJson(Map<String, dynamic> json) {
    return RBPAnalysisResponse(
      symbol: (json['symbol'] ?? '').toString(),
      currentPrice: (json['current_price'] as num?)?.toDouble() ?? 0.0,
      pipSize: (json['pip_size'] as num?)?.toDouble() ?? 0.01,
      activeSignal: json['active_signal'] != null
          ? RBPSignalSetup.fromJson(json['active_signal'] as Map<String, dynamic>)
          : null,
      variants: (json['variants'] as List<dynamic>? ?? [])
          .map((e) => RBPVariantResult.fromJson(e as Map<String, dynamic>))
          .toList(),
      keyLevels: (json['key_levels'] as List<dynamic>? ?? [])
          .map((e) => RBPKeyLevel.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}
