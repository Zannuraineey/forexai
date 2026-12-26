class SessionWindowInfo {
  final String name;
  final String timezoneName;
  final bool isActive;
  final String localStartTime;
  final String localEndTime;
  final String currentLocalTime;
  final String startUtc;
  final String endUtc;
  final String status;

  SessionWindowInfo({
    required this.name,
    required this.timezoneName,
    required this.isActive,
    required this.localStartTime,
    required this.localEndTime,
    required this.currentLocalTime,
    required this.startUtc,
    required this.endUtc,
    required this.status,
  });

  factory SessionWindowInfo.fromJson(Map<String, dynamic> json) {
    return SessionWindowInfo(
      name: json['name'] ?? '',
      timezoneName: json['timezone_name'] ?? '',
      isActive: json['is_active'] ?? false,
      localStartTime: json['local_start_time'] ?? '',
      localEndTime: json['local_end_time'] ?? '',
      currentLocalTime: json['current_local_time'] ?? '',
      startUtc: json['start_utc'] ?? '',
      endUtc: json['end_utc'] ?? '',
      status: json['status'] ?? 'UPCOMING',
    );
  }

  static DateTime? _parseUtcHmToday(String hm) {
    final parts = hm.split(':');
    if (parts.length != 2) return null;
    final h = int.tryParse(parts[0]);
    final m = int.tryParse(parts[1]);
    if (h == null || m == null) return null;
    final nowUtc = DateTime.now().toUtc();
    return DateTime.utc(nowUtc.year, nowUtc.month, nowUtc.day, h, m);
  }

  static String formatUtcHmToLocal(String hm) {
    final dt = _parseUtcHmToday(hm);
    if (dt == null) return hm;
    final local = dt.toLocal();
    final hh = local.hour.toString().padLeft(2, '0');
    final mm = local.minute.toString().padLeft(2, '0');
    return '$hh:$mm';
  }

  String get userLocalRange {
    if (startUtc.isEmpty || endUtc.isEmpty) return '--';
    return '${formatUtcHmToLocal(startUtc)}–${formatUtcHmToLocal(endUtc)}';
  }

  Duration? timeUntilStart() {
    final start = _parseUtcHmToday(startUtc);
    if (start == null) return null;
    final nowUtc = DateTime.now().toUtc();
    var target = start;
    if (target.isBefore(nowUtc)) {
      target = target.add(const Duration(days: 1));
    }
    return target.difference(nowUtc);
  }
}

class SessionLevels {
  final String sessionName;
  final double? high;
  final double? low;
  final double? open;
  final double? close;
  final double? rangePips;
  final String status;
  final bool sweptHigh;
  final bool sweptLow;
  final int candleCount;

  SessionLevels({
    required this.sessionName,
    this.high,
    this.low,
    this.open,
    this.close,
    this.rangePips,
    required this.status,
    required this.sweptHigh,
    required this.sweptLow,
    required this.candleCount,
  });

  factory SessionLevels.fromJson(Map<String, dynamic> json) {
    return SessionLevels(
      sessionName: json['session_name'] ?? '',
      high: (json['high'] as num?)?.toDouble(),
      low: (json['low'] as num?)?.toDouble(),
      open: (json['open'] as num?)?.toDouble(),
      close: (json['close'] as num?)?.toDouble(),
      rangePips: (json['range_pips'] as num?)?.toDouble(),
      status: json['status'] ?? 'UPCOMING',
      sweptHigh: json['swept_high'] ?? false,
      sweptLow: json['swept_low'] ?? false,
      candleCount: json['candle_count'] ?? 0,
    );
  }
}

class CurrentSessionState {
  final String timestampUtc;
  final String? nyTime;
  final bool judasSwingWindowActive;
  final List<String> activeSessions;
  final bool isOverlap;
  final String? overlapName;
  final String? primarySession;
  final Map<String, SessionWindowInfo> sessionWindows;
  final Map<String, SessionLevels> sessionLevels;

  CurrentSessionState({
    required this.timestampUtc,
    this.nyTime,
    this.judasSwingWindowActive = false,
    required this.activeSessions,
    required this.isOverlap,
    this.overlapName,
    this.primarySession,
    required this.sessionWindows,
    required this.sessionLevels,
  });

  factory CurrentSessionState.empty() {
    return CurrentSessionState(
      timestampUtc: DateTime.now().toUtc().toIso8601String(),
      nyTime: null,
      judasSwingWindowActive: false,
      activeSessions: const [],
      isOverlap: false,
      overlapName: null,
      primarySession: null,
      sessionWindows: const {},
      sessionLevels: const {},
    );
  }

  factory CurrentSessionState.now() {
    final now = DateTime.now().toUtc();
    // Approximate NY offset (EST = -5h) when offline fallback is used
    final nyApprox = now.subtract(const Duration(hours: 5));
    final hourUtc = now.hour;
    final hourNy = nyApprox.hour;
    final active = <String>[];

    if (hourUtc >= 0 && hourUtc < 7) {
      active.add('asia');
    }
    if (hourNy >= 3 && hourNy < 8) {
      active.add('london');
    }
    if (hourNy >= 7 && hourNy < 16) {
      active.add('new_york');
    }

    final judasActive = hourNy >= 0 && hourNy < 5;
    final isOverlap = hourNy >= 7 && hourNy < 11;
    final overlapName = isOverlap ? 'London - New York Overlap' : null;
    String primarySession;
    if (isOverlap) {
      primarySession = 'LONDON / NY OVERLAP';
    } else if (active.contains('new_york')) {
      primarySession = 'NEW YORK';
    } else if (active.contains('london')) {
      primarySession = judasActive ? 'LONDON (JUDAS SWING)' : 'LONDON';
    } else if (active.contains('asia')) {
      primarySession = judasActive ? 'ASIA (JUDAS WINDOW)' : 'ASIA';
    } else {
      primarySession = 'OFF_HOURS';
    }

    return CurrentSessionState(
      timestampUtc: now.toIso8601String(),
      nyTime: null,
      judasSwingWindowActive: judasActive,
      activeSessions: active,
      isOverlap: isOverlap,
      overlapName: overlapName,
      primarySession: primarySession,
      sessionWindows: const {},
      sessionLevels: const {},
    );
  }

  factory CurrentSessionState.fromJson(Map<String, dynamic> json) {
    final windows = <String, SessionWindowInfo>{};
    if (json['session_windows'] != null) {
      (json['session_windows'] as Map<String, dynamic>).forEach((k, v) {
        windows[k] = SessionWindowInfo.fromJson(v);
      });
    }

    final levels = <String, SessionLevels>{};
    if (json['session_levels'] != null) {
      (json['session_levels'] as Map<String, dynamic>).forEach((k, v) {
        levels[k] = SessionLevels.fromJson(v);
      });
    }

    return CurrentSessionState(
      timestampUtc: json['timestamp_utc'] ?? '',
      nyTime: json['ny_time']?.toString(),
      judasSwingWindowActive: json['judas_swing_window_active'] == true,
      activeSessions: List<String>.from(json['active_sessions'] ?? []),
      isOverlap: json['is_overlap'] ?? false,
      overlapName: json['overlap_name'],
      primarySession: json['primary_session'],
      sessionWindows: windows,
      sessionLevels: levels,
    );
  }
}
