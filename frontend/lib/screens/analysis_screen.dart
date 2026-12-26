import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../models/candle_model.dart';
import '../models/daily_profile.dart';
import '../models/session_state.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../widgets/deriv_chart_widget.dart';

class AnalysisScreen extends StatefulWidget {
  final String initialSymbol;

  const AnalysisScreen({
    super.key,
    this.initialSymbol = 'XAUUSD',
  });

  @override
  State<AnalysisScreen> createState() => _AnalysisScreenState();
}

class _AnalysisScreenState extends State<AnalysisScreen> {
  late String _selectedSymbol;
  String _selectedTimeframe = '15m';
  List<String> _availableSymbols = ['XAUUSD', 'XAGUSD'];

  List<CandleModel> _candles = [];
  CurrentSessionState? _sessionState;
  DailyProfile? _dailyProfile;
  bool _useDerivChart = true;
  bool _sessionAlarmEnabled = true;
  String? _lastAlarmedSessionKey;
  int _visibleCandleCount = 60;
  int _panOffset = 0;

  bool _isLoading = true;
  String? _errorMessage;
  Timer? _refreshTimer;

  final List<String> _timeframes = ['1m', '5m', '15m', '1h', '4h', '1d'];

  @override
  void initState() {
    super.initState();
    _selectedSymbol = widget.initialSymbol;
    _initAndLoad();
    _refreshTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      if (mounted) {
        _loadMarketData();
      }
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    super.dispose();
  }

  Future<void> _initAndLoad() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final syms = await ApiService.getActiveSymbols();
      if (mounted && syms.isNotEmpty) {
        setState(() {
          _availableSymbols = syms;
          if (!_availableSymbols.contains(_selectedSymbol)) {
            _selectedSymbol = _availableSymbols.first;
          }
        });
      }
      await _loadMarketData();
    } catch (e) {
      if (mounted) {
        setState(() {
          _errorMessage = e.toString();
          _isLoading = false;
        });
      }
    }
  }

  Future<void> _loadMarketData() async {
    try {
      final candlesFuture = ApiService.getCandles(
        _selectedSymbol,
        _selectedTimeframe,
        limit: 180,
      ).catchError((_) => <CandleModel>[]);

      final sessionFuture = ApiService.getCurrentSession()
          .catchError((_) => CurrentSessionState.now());

      final profileTf = (_selectedTimeframe == '1d' || _selectedTimeframe == '4h')
          ? '15m'
          : _selectedTimeframe;

      DailyProfile? profile;
      try {
        profile = await ApiService.getDailyProfile(
          _selectedSymbol,
          timeframe: profileTf,
          forceRefresh: true,
        );
      } catch (_) {
        profile = null;
      }

      final results = await Future.wait([candlesFuture, sessionFuture]);

      if (mounted) {
        final nextSession = results[1] as CurrentSessionState;
        _checkSessionAlarm(nextSession);
        setState(() {
          _candles = results[0] as List<CandleModel>;
          _sessionState = nextSession;
          _dailyProfile = profile;
          _isLoading = false;
          _errorMessage = null;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _errorMessage = e.toString();
          _isLoading = false;
        });
      }
    }
  }

  void _onTimeframeChanged(String tf) {
    if (_selectedTimeframe == tf) return;
    setState(() {
      _selectedTimeframe = tf;
      _isLoading = true;
    });
    _loadMarketData();
  }

  @override
  Widget build(BuildContext context) {
    final latestCandle = _candles.isNotEmpty ? _candles.last : null;
    final firstCandle = _candles.isNotEmpty ? _candles.first : null;
    final price = latestCandle?.close;
    final prevClose = firstCandle?.open ?? (price ?? 1.0);
    final chgPct = price != null && prevClose > 0 ? ((price - prevClose) / prevClose) * 100 : 0.0;
    final isPos = chgPct >= 0;
    final chgColor = isPos ? AppTheme.upGreen : AppTheme.downRed;

    final activeSessions = _sessionState?.activeSessions ?? [];
    final sessionStr = activeSessions.isEmpty ? 'Off-Session' : activeSessions.join(' • ').toUpperCase();

    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        title: const Text('Analysis & Chart'),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded, size: 20),
            onPressed: _loadMarketData,
          ),
        ],
      ),
      body: _isLoading && _candles.isEmpty
          ? const Center(child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.textSecondary))
          : RefreshIndicator(
              onRefresh: _loadMarketData,
              color: AppTheme.textPrimary,
              backgroundColor: AppTheme.surface,
              child: ListView(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                children: [
                  if (_errorMessage != null)
                    Container(
                      margin: const EdgeInsets.only(bottom: 12),
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                      decoration: BoxDecoration(
                        color: AppTheme.downRed.withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(color: AppTheme.downRed.withValues(alpha: 0.35)),
                      ),
                      child: Text(
                        _errorMessage!,
                        style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                      ),
                    ),
                  // Symbol & Timeframe header
                  _buildSelectorHeader(),
                  const SizedBox(height: 12),

                  // Price & Change Row
                  _buildPriceHeader(price, chgPct, isPos, chgColor),
                  const SizedBox(height: 14),

                  // Timeframe Bar
                  _buildTimeframeSelector(),
                  const SizedBox(height: 16),

                  // Chart Card
                  _buildChartCard(),
                  const SizedBox(height: 16),

                  // ICT Judas Swing Steps & Pair Session Note
                  _buildSectionHeader('ICT JUDAS SWING · $_selectedSymbol'),
                  const SizedBox(height: 6),
                  _buildJudasStepsCard(),
                  const SizedBox(height: 18),

                  // Session Information Card
                  _buildSectionHeader('LOCAL TIME · NY CLOCK & SESSION ALARM'),
                  const SizedBox(height: 6),
                  _buildSessionCard(sessionStr, activeSessions.isNotEmpty),
                  const SizedBox(height: 18),

                  // Asia / London / NY session boxes
                  _buildSectionHeader('DAILY PROFILE — ASIA · LONDON · NEW YORK'),
                  const SizedBox(height: 6),
                  _buildSessionBoxes(),
                  const SizedBox(height: 18),

                  // Live signal from the 8 session behaviours
                  _buildSectionHeader('SESSION SIGNAL'),
                  const SizedBox(height: 6),
                  _buildDailyProfileSignalCard(),
                  const SizedBox(height: 20),
                ],
              ),
            ),
    );
  }

  Widget _buildSelectorHeader() {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<String>(
          value: _availableSymbols.contains(_selectedSymbol) ? _selectedSymbol : _availableSymbols.first,
          dropdownColor: AppTheme.surface,
          icon: const Icon(Icons.keyboard_arrow_down_rounded, size: 20, color: AppTheme.textMuted),
          isExpanded: true,
          items: _availableSymbols.map((sym) {
            final isGold = sym == 'XAUUSD';
            final isSilver = sym == 'XAGUSD';
            final subtitle = isGold ? 'Gold / USD' : (isSilver ? 'Silver / USD' : 'Instrument');
            return DropdownMenuItem<String>(
              value: sym,
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(sym, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14, color: AppTheme.textPrimary)),
                  Text(subtitle, style: const TextStyle(fontSize: 11, color: AppTheme.textMuted)),
                ],
              ),
            );
          }).toList(),
          onChanged: (val) {
            if (val != null) {
              setState(() {
                _selectedSymbol = val;
                _isLoading = true;
              });
              _loadMarketData();
            }
          },
        ),
      ),
    );
  }

  Widget _buildPriceHeader(double? price, double chgPct, bool isPos, Color chgColor) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                _selectedSymbol,
                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppTheme.textMuted),
              ),
              const SizedBox(height: 2),
              Text(
                price != null ? _formatPrice(price) : '—',
                style: const TextStyle(
                  fontFamily: 'monospace',
                  fontSize: 24,
                  fontWeight: FontWeight.w700,
                  color: AppTheme.textPrimary,
                ),
              ),
            ],
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            decoration: BoxDecoration(
              color: chgColor.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: chgColor.withValues(alpha: 0.3)),
            ),
            child: Text(
              '${isPos ? '+' : ''}${chgPct.toStringAsFixed(2)}%',
              style: TextStyle(
                fontFamily: 'monospace',
                fontSize: 13,
                fontWeight: FontWeight.w700,
                color: chgColor,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTimeframeSelector() {
    return Row(
      children: _timeframes.map((tf) {
        final isSelected = _selectedTimeframe == tf;
        return Expanded(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 2),
            child: InkWell(
              onTap: () => _onTimeframeChanged(tf),
              borderRadius: BorderRadius.circular(6),
              child: Container(
                padding: const EdgeInsets.symmetric(vertical: 8),
                decoration: BoxDecoration(
                  color: isSelected ? AppTheme.accent : AppTheme.surface,
                  borderRadius: BorderRadius.circular(6),
                  border: Border.all(color: isSelected ? AppTheme.accent : AppTheme.border),
                ),
                alignment: Alignment.center,
                child: Text(
                  tf.toUpperCase(),
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: isSelected ? FontWeight.w700 : FontWeight.w500,
                    color: isSelected ? Colors.white : AppTheme.textSecondary,
                  ),
                ),
              ),
            ),
          ),
        );
      }).toList(),
    );
  }

  Widget _buildChartCard() {
    if (_useDerivChart) {
      return DerivChartWidget(
        symbol: _selectedSymbol,
        timeframe: _selectedTimeframe,
        height: 375,
        dailyProfile: _dailyProfile,
        onSwitchToNative: () => setState(() => _useDerivChart = false),
      );
    }
    return _buildNativeChartCard();
  }

  Widget _buildNativeChartCard() {
    return Container(
      height: 360,
      decoration: BoxDecoration(
        color: const Color(0xFF0E131D),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Column(
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
            decoration: const BoxDecoration(
              color: AppTheme.surfaceSubtle,
              border: Border(bottom: BorderSide(color: AppTheme.borderSubtle)),
            ),
            child: Row(
              children: [
                Expanded(
                  child: SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        const Text(
                          'JUDAS',
                          style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
                        ),
                        const SizedBox(width: 6),
                        for (final tf in const ['15m', '5m', '1m'])
                          Padding(
                            padding: const EdgeInsets.only(right: 4),
                            child: InkWell(
                              onTap: () => _onTimeframeChanged(tf),
                              borderRadius: BorderRadius.circular(4),
                              child: Container(
                                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                decoration: BoxDecoration(
                                  color: _selectedTimeframe == tf
                                      ? AppTheme.accent
                                      : AppTheme.surface,
                                  borderRadius: BorderRadius.circular(4),
                                  border: Border.all(
                                    color: _selectedTimeframe == tf ? AppTheme.accent : AppTheme.border,
                                  ),
                                ),
                                child: Text(
                                  tf.toUpperCase(),
                                  style: TextStyle(
                                    fontSize: 9.5,
                                    fontWeight: FontWeight.w700,
                                    color: _selectedTimeframe == tf ? Colors.white : AppTheme.textMuted,
                                  ),
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
                InkWell(
                  onTap: () => setState(() => _visibleCandleCount = (_visibleCandleCount - 15).clamp(20, 180)),
                  child: const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                    child: Icon(Icons.zoom_in_rounded, size: 15, color: AppTheme.textSecondary),
                  ),
                ),
                InkWell(
                  onTap: () => setState(() => _visibleCandleCount = (_visibleCandleCount + 20).clamp(20, 180)),
                  child: const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                    child: Icon(Icons.zoom_out_rounded, size: 15, color: AppTheme.textSecondary),
                  ),
                ),
                if (_panOffset != 0 || _visibleCandleCount != 60)
                  InkWell(
                    onTap: () => setState(() {
                      _visibleCandleCount = 60;
                      _panOffset = 0;
                    }),
                    child: const Padding(
                      padding: EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                      child: Text('Fit', style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: AppTheme.accent)),
                    ),
                  ),
                const SizedBox(width: 4),
                InkWell(
                  onTap: () => setState(() => _useDerivChart = true),
                  child: const Row(
                    children: [
                      Icon(Icons.show_chart, size: 13, color: AppTheme.accent),
                      SizedBox(width: 4),
                      Text('TradingView', style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w600, color: AppTheme.accent)),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Expanded(
            child: _candles.isEmpty
                ? const Center(
                    child: Text('Loading candles for this timeframe…', style: TextStyle(color: AppTheme.textMuted, fontSize: 12)),
                  )
                : Padding(
                    padding: const EdgeInsets.fromLTRB(8, 8, 6, 8),
                    child: LayoutBuilder(
                      builder: (context, constraints) => GestureDetector(
                        onHorizontalDragUpdate: (details) {
                          if (_candles.length <= _visibleCandleCount) return;
                          final step = (-details.delta.dx / 6).round();
                          if (step == 0) return;
                          setState(() {
                            final maxOffset = (_candles.length - _visibleCandleCount).clamp(0, 180);
                            _panOffset = (_panOffset - step).clamp(0, maxOffset);
                          });
                        },
                        child: InteractiveViewer(
                          minScale: 1.0,
                          maxScale: 4.0,
                          boundaryMargin: const EdgeInsets.all(20),
                          child: CustomPaint(
                            size: Size(constraints.maxWidth, constraints.maxHeight),
                            painter: _CandleChartPainter(
                              candles: _candles,
                              dailyProfile: _dailyProfile,
                              symbol: _selectedSymbol,
                              timeframe: _selectedTimeframe,
                              visibleCount: _visibleCandleCount,
                              panOffset: _panOffset,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
          ),
        ],
      ),
    );
  }

  void _checkSessionAlarm(CurrentSessionState state) {
    if (!_sessionAlarmEnabled) return;
    final key = '${state.primarySession ?? ''}:${state.judasSwingWindowActive}';
    if (_lastAlarmedSessionKey == null) {
      _lastAlarmedSessionKey = key;
      return;
    }
    if (_lastAlarmedSessionKey == key) return;
    _lastAlarmedSessionKey = key;

    final isKeyOpen = state.judasSwingWindowActive ||
        state.activeSessions.contains('london') ||
        state.activeSessions.contains('new_york');
    if (!isKeyOpen) return;

    HapticFeedback.heavyImpact();
    SystemSound.play(SystemSoundType.alert);
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: AppTheme.accent,
          duration: const Duration(seconds: 5),
          content: Text(
            '⏰ Session Alarm: ${state.primarySession ?? 'SESSION'} is now active on $_selectedSymbol!',
            style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 12),
          ),
        ),
      );
    }
  }

  Widget _buildJudasStepsCard() {
    final profile = _dailyProfile;
    if (profile == null) {
      return Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: AppTheme.border),
        ),
        child: const Text(
          'Loading ICT Judas Swing steps…',
          style: TextStyle(fontSize: 12, color: AppTheme.textMuted),
        ),
      );
    }

    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: profile.judasSwingWindowActive
              ? const Color(0xFFFFA726).withValues(alpha: 0.55)
              : AppTheme.border,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                decoration: BoxDecoration(
                  color: (profile.judasSwingWindowActive ? const Color(0xFFFFA726) : AppTheme.accent)
                      .withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(4),
                ),
                child: Text(
                  profile.judasSwingWindowActive ? 'JUDAS WINDOW LIVE' : profile.assetClass,
                  style: TextStyle(
                    fontSize: 9.5,
                    fontWeight: FontWeight.w700,
                    color: profile.judasSwingWindowActive ? const Color(0xFFFFA726) : AppTheme.accent,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  profile.nyTime != null ? 'NY: ${profile.nyTime}' : 'America/New_York Clock',
                  style: const TextStyle(fontSize: 10.5, fontFamily: 'monospace', color: AppTheme.textMuted),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              InkWell(
                onTap: () => setState(() => _useDerivChart = !_useDerivChart),
                child: Text(
                  _useDerivChart ? 'Show Marked Chart' : 'Show TradingView',
                  style: const TextStyle(fontSize: 10.5, fontWeight: FontWeight.w600, color: AppTheme.accent),
                ),
              ),
            ],
          ),
          if (profile.sessionNote != null && profile.sessionNote!.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              profile.sessionNote!,
              style: const TextStyle(fontSize: 11, color: AppTheme.textSecondary, height: 1.3),
            ),
          ],
          if (profile.judasSteps.isNotEmpty) ...[
            const SizedBox(height: 10),
            ...profile.judasSteps.map((st) {
              final isDone = st.status == 'DONE';
              final isActive = st.status == 'ACTIVE';
              final color = isDone
                  ? AppTheme.upGreen
                  : (isActive ? const Color(0xFFFFA726) : AppTheme.textMuted);
              return Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      isDone
                          ? Icons.check_circle_rounded
                          : (isActive ? Icons.radio_button_checked : Icons.radio_button_unchecked),
                      size: 14,
                      color: color,
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '${st.step}. ${st.title}',
                            style: TextStyle(
                              fontSize: 11.5,
                              fontWeight: FontWeight.w700,
                              color: isDone || isActive ? AppTheme.textPrimary : AppTheme.textSecondary,
                            ),
                          ),
                          Text(
                            st.detail,
                            style: const TextStyle(fontSize: 10.5, color: AppTheme.textMuted),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              );
            }),
          ],
        ],
      ),
    );
  }

  Widget _buildSessionCard(String sessionStr, bool isActive) {
    final isOverlap = _sessionState?.isOverlap ?? false;
    final nowLocal = DateTime.now();
    final localClock =
        '${nowLocal.hour.toString().padLeft(2, '0')}:${nowLocal.minute.toString().padLeft(2, '0')} ${nowLocal.timeZoneName}';
    final windows = _sessionState?.sessionWindows ?? {};
    final judasWin = windows['judas_swing'];
    final londonWin = windows['london'];
    final nyWin = windows['new_york'];

    String fmtCountdown(SessionWindowInfo? win, String label) {
      if (win == null) return '';
      if (win.isActive) return '$label LIVE';
      final d = win.timeUntilStart();
      if (d == null) return '';
      final h = d.inHours;
      final m = d.inMinutes.remainder(60);
      return '$label in ${h}h ${m}m';
    }

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 8,
                height: 8,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: isActive ? AppTheme.upGreen : AppTheme.textMuted,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Active: $sessionStr',
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              if (isOverlap)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(
                    color: AppTheme.accent.withValues(alpha: 0.15),
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: const Text(
                    'OVERLAP',
                    style: TextStyle(fontSize: 9.5, fontWeight: FontWeight.w700, color: AppTheme.accent),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 8),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Your Local: $localClock',
                style: const TextStyle(fontSize: 11, fontFamily: 'monospace', color: AppTheme.textSecondary),
              ),
              if (_sessionState?.nyTime != null)
                Text(
                  'NY: ${_sessionState!.nyTime!.split(' ').skip(1).join(' ')}',
                  style: const TextStyle(fontSize: 11, fontFamily: 'monospace', color: AppTheme.textMuted),
                ),
            ],
          ),
          if (judasWin != null || londonWin != null || nyWin != null) ...[
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                if (judasWin != null)
                  _localTimeChip('Judas', '${judasWin.userLocalRange} Local', fmtCountdown(judasWin, 'Judas'), const Color(0xFFFFA726)),
                if (londonWin != null)
                  _localTimeChip('London', '${londonWin.userLocalRange} Local', fmtCountdown(londonWin, 'London'), const Color(0xFF42A5F5)),
                if (nyWin != null)
                  _localTimeChip('New York', '${nyWin.userLocalRange} Local', fmtCountdown(nyWin, 'NY'), const Color(0xFF66BB6A)),
              ],
            ),
          ],
          const SizedBox(height: 8),
          const Divider(height: 1, color: AppTheme.borderSubtle),
          const SizedBox(height: 6),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Expanded(
                child: Text(
                  'Session Open Alarm (Push + Telegram + Sound)',
                  style: TextStyle(fontSize: 11, color: AppTheme.textSecondary),
                ),
              ),
              Switch.adaptive(
                value: _sessionAlarmEnabled,
                activeTrackColor: AppTheme.accent,
                onChanged: (v) {
                  setState(() => _sessionAlarmEnabled = v);
                  if (v) {
                    HapticFeedback.selectionClick();
                  }
                },
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _localTimeChip(String title, String range, String countdown, Color color) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
      decoration: BoxDecoration(
        color: AppTheme.surfaceSubtle,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '$title · $range',
            style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: color),
          ),
          if (countdown.isNotEmpty)
            Text(
              countdown,
              style: const TextStyle(fontSize: 9.5, color: AppTheme.textMuted),
            ),
        ],
      ),
    );
  }

  Widget _buildSessionBoxes() {
    final profile = _dailyProfile;
    if (profile == null) {
      return Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: AppTheme.border),
        ),
        child: const Text(
          'Waiting for Asia · London · New York session data…',
          style: TextStyle(fontSize: 12, color: AppTheme.textMuted),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: AppTheme.surface,
            borderRadius: BorderRadius.circular(8),
            border: Border.all(color: AppTheme.border),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                profile.profileTitle,
                style: const TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                  color: AppTheme.textPrimary,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                profile.summary,
                style: const TextStyle(
                  fontSize: 12,
                  color: AppTheme.textSecondary,
                  height: 1.35,
                ),
              ),
              if (profile.keyLevels.isNotEmpty) ...[
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  children: profile.keyLevels.entries.map((e) {
                    return Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                      decoration: BoxDecoration(
                        color: AppTheme.surfaceSubtle,
                        borderRadius: BorderRadius.circular(4),
                        border: Border.all(color: AppTheme.borderSubtle),
                      ),
                      child: Text(
                        '${e.key}: ${_formatPrice(e.value)}',
                        style: const TextStyle(
                          fontSize: 10,
                          fontFamily: 'monospace',
                          color: AppTheme.textMuted,
                        ),
                      ),
                    );
                  }).toList(),
                ),
              ],
            ],
          ),
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(child: _sessionBoxCard(profile.asia, const Color(0xFFFFA726))),
            const SizedBox(width: 8),
            Expanded(child: _sessionBoxCard(profile.london, const Color(0xFF42A5F5))),
            const SizedBox(width: 8),
            Expanded(child: _sessionBoxCard(profile.newYork, const Color(0xFF66BB6A))),
          ],
        ),
      ],
    );
  }

  Widget _sessionBoxCard(SessionBox box, Color accent) {
    final status = box.isActive
        ? 'ACTIVE'
        : (box.isCompleted ? 'DONE' : 'NEXT');
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: box.isActive ? accent.withValues(alpha: 0.55) : AppTheme.border,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 7,
                height: 7,
                decoration: BoxDecoration(shape: BoxShape.circle, color: accent),
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  box.name.replaceAll('_', ' '),
                  style: const TextStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.w700,
                    color: AppTheme.textPrimary,
                  ),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            '${box.localTimeRange} Local',
            style: const TextStyle(fontSize: 9.5, fontWeight: FontWeight.w600, color: AppTheme.textSecondary),
          ),
          Text(
            '${box.startUtc}–${box.endUtc} UTC',
            style: const TextStyle(fontSize: 8.5, color: AppTheme.textMuted),
          ),
          const SizedBox(height: 6),
          Text(
            status,
            style: TextStyle(
              fontSize: 9,
              fontWeight: FontWeight.w700,
              color: box.isActive ? accent : AppTheme.textMuted,
            ),
          ),
          if (box.hasRange) ...[
            const SizedBox(height: 6),
            Text(
              'H ${_formatPrice(box.high!)}',
              style: const TextStyle(fontSize: 10, fontFamily: 'monospace', color: AppTheme.textSecondary),
            ),
            Text(
              'L ${_formatPrice(box.low!)}',
              style: const TextStyle(fontSize: 10, fontFamily: 'monospace', color: AppTheme.textSecondary),
            ),
            if (box.sweptPrevious && box.sweepTarget != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  box.sweepTarget!.replaceAll('_', ' '),
                  style: TextStyle(fontSize: 8, fontWeight: FontWeight.w600, color: accent),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
          ] else
            const Padding(
              padding: EdgeInsets.only(top: 6),
              child: Text('No range yet', style: TextStyle(fontSize: 10, color: AppTheme.textMuted)),
            ),
        ],
      ),
    );
  }

  Widget _buildDailyProfileSignalCard() {
    final profile = _dailyProfile;
    final signal = profile?.signal;

    if (profile == null) {
      return Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: AppTheme.border),
        ),
        child: const Text(
          'Profile monitor is warming up for watchlisted symbols…',
          style: TextStyle(fontSize: 12, color: AppTheme.textMuted),
        ),
      );
    }

    if (signal == null || (!signal.isBuy && !signal.isSell)) {
      return Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: AppTheme.border),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 8,
                  height: 8,
                  decoration: const BoxDecoration(
                    shape: BoxShape.circle,
                    color: AppTheme.watch,
                  ),
                ),
                const SizedBox(width: 8),
                Text(
                  profile.shortProfileLabel,
                  style: const TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: AppTheme.textPrimary,
                  ),
                ),
                const Spacer(),
                Text(
                  profile.profilePhase,
                  style: const TextStyle(fontSize: 10, color: AppTheme.textMuted),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              'No BUY/SELL trigger yet. Monitoring Asia → London → New York for the 8 daily-profile behaviours on $_selectedSymbol.',
              style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary, height: 1.35),
            ),
          ],
        ),
      );
    }

    final isBuy = signal.isBuy;
    final actionColor = isBuy ? AppTheme.upGreen : AppTheme.downRed;

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: actionColor.withValues(alpha: 0.45)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: actionColor.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(4),
                  border: Border.all(color: actionColor.withValues(alpha: 0.35)),
                ),
                child: Text(
                  signal.action,
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w800,
                    color: actionColor,
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  profile.profileTitle,
                  style: const TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: AppTheme.textPrimary,
                  ),
                ),
              ),
              Text(
                signal.grade,
                style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppTheme.textMuted),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(
            signal.triggerRule,
            style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary, height: 1.3),
          ),
          const SizedBox(height: 12),
          _signalLevelRow('Entry', signal.entryPrice),
          _signalLevelRow('Stop', signal.stopLoss),
          _signalLevelRow('TP1', signal.takeProfit1),
          _signalLevelRow('TP2', signal.takeProfit2),
          const SizedBox(height: 8),
          Row(
            children: [
              Text(
                'R:R ${signal.riskReward.toStringAsFixed(1)}',
                style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppTheme.textSecondary),
              ),
              const SizedBox(width: 12),
              Text(
                'Conf ${signal.confidence}%',
                style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppTheme.textSecondary),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            'Invalidation: ${signal.invalidation}',
            style: const TextStyle(fontSize: 11, color: AppTheme.textMuted, height: 1.3),
          ),
        ],
      ),
    );
  }

  Widget _signalLevelRow(String label, double value) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: const TextStyle(fontSize: 11, color: AppTheme.textMuted)),
          Text(
            _formatPrice(value),
            style: const TextStyle(
              fontSize: 12,
              fontFamily: 'monospace',
              fontWeight: FontWeight.w600,
              color: AppTheme.textPrimary,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildSectionHeader(String title) {
    return Text(
      title,
      style: const TextStyle(
        fontSize: 11,
        fontWeight: FontWeight.w700,
        color: AppTheme.textMuted,
        letterSpacing: 1.0,
      ),
    );
  }

  String _formatPrice(double val) {
    if (_selectedSymbol.startsWith('XAU')) {
      return val.toStringAsFixed(2);
    }
    if (_selectedSymbol.startsWith('XAG')) {
      return val.toStringAsFixed(4);
    }
    return val.toStringAsFixed(5);
  }
}

class _CandleChartPainter extends CustomPainter {
  final List<CandleModel> candles;
  final DailyProfile? dailyProfile;
  final String symbol;
  final String timeframe;
  final int visibleCount;
  final int panOffset;

  _CandleChartPainter({
    required this.candles,
    this.dailyProfile,
    this.symbol = '',
    this.timeframe = '15m',
    this.visibleCount = 60,
    this.panOffset = 0,
  });

  String _fmtAxis(double p) {
    final s = symbol.toUpperCase();
    if (s.startsWith('XAU') || s.startsWith('BTC') || s.startsWith('ETH') || p > 500) {
      return p.toStringAsFixed(2);
    }
    if (s.startsWith('XAG') || s.endsWith('JPY')) {
      return p.toStringAsFixed(3);
    }
    return p.toStringAsFixed(5);
  }

  @override
  void paint(Canvas canvas, Size size) {
    if (candles.isEmpty || size.width <= 80 || size.height <= 40) return;

    final endIdx = (candles.length - panOffset).clamp(1, candles.length);
    final startIdx = (endIdx - visibleCount).clamp(0, endIdx - 1);
    final visibleCandles = candles.sublist(startIdx, endIdx);
    double candleMin = visibleCandles.first.low;
    double candleMax = visibleCandles.first.high;

    for (final c in visibleCandles) {
      if (c.low < candleMin) candleMin = c.low;
      if (c.high > candleMax) candleMax = c.high;
    }

    final rawSpan = (candleMax - candleMin).abs();
    final safeSpan = rawSpan > 0 ? rawSpan : 1.0;
    double minPrice = candleMin;
    double maxPrice = candleMax;

    // Auto-fit: include key Judas levels only when within 1.5x of candle span so candles never get squashed
    final dp = dailyProfile;
    void includeLevel(double? lvl) {
      if (lvl == null) return;
      if (lvl < candleMin - safeSpan * 1.5 || lvl > candleMax + safeSpan * 1.5) return;
      if (lvl < minPrice) minPrice = lvl;
      if (lvl > maxPrice) maxPrice = lvl;
    }

    if (dp != null) {
      includeLevel(dp.midnightOpen);
      includeLevel(dp.judasHigh);
      includeLevel(dp.judasLow);
      includeLevel(dp.mssLevel);
      includeLevel(dp.fvgHigh);
      includeLevel(dp.fvgLow);
      includeLevel(dp.obHigh);
      includeLevel(dp.obLow);
      if (dp.signal != null && (dp.signal!.isBuy || dp.signal!.isSell)) {
        includeLevel(dp.signal!.stopLoss);
        includeLevel(dp.signal!.takeProfit1);
      }
    }

    if (maxPrice == minPrice) maxPrice += 1.0;
    final pad = (maxPrice - minPrice) * 0.10;
    minPrice -= pad;
    maxPrice += pad;
    final priceRange = maxPrice - minPrice;

    const axisWidth = 60.0;
    final plotWidth = size.width - axisWidth;
    double yForPrice(double p) => size.height - ((p - minPrice) / priceRange) * size.height;

    final gridPaint = Paint()
      ..color = AppTheme.borderSubtle.withValues(alpha: 0.55)
      ..strokeWidth = 0.8;

    for (int i = 1; i <= 4; i++) {
      final frac = i / 5.0;
      final y = size.height * frac;
      canvas.drawLine(Offset(0, y), Offset(plotWidth, y), gridPaint);
      final pVal = maxPrice - (priceRange * frac);
      final axisTp = TextPainter(
        text: TextSpan(
          text: _fmtAxis(pVal),
          style: const TextStyle(fontSize: 8.5, color: AppTheme.textMuted, fontFamily: 'monospace'),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      axisTp.paint(canvas, Offset(plotWidth + 4, (y - 5).clamp(2.0, size.height - 12)));
    }

    // Right price axis divider
    canvas.drawLine(Offset(plotWidth, 0), Offset(plotWidth, size.height), gridPaint);

    final candleWidth = plotWidth / visibleCandles.length;
    final bodyWidth = (candleWidth * 0.68).clamp(2.5, 10.0);

    // Highlight Judas Window (00:00-05:00 NY ~ 05:00-10:00 UTC) candles
    final judasShade = Paint()..color = const Color(0xFFFFA726).withValues(alpha: 0.07);
    for (int i = 0; i < visibleCandles.length; i++) {
      final ts = visibleCandles[i].timestamp.toUtc();
      final approxNyHour = (ts.hour - 5 + 24) % 24;
      if (approxNyHour >= 0 && approxNyHour < 5) {
        canvas.drawRect(
          Rect.fromLTWH(i * candleWidth, 0, candleWidth, size.height),
          judasShade,
        );
      }
    }

    for (int i = 0; i < visibleCandles.length; i++) {
      final c = visibleCandles[i];
      final isBull = c.isBullish;
      final candleColor = isBull ? AppTheme.upGreen : AppTheme.downRed;

      final wickPaint = Paint()
        ..color = candleColor
        ..strokeWidth = 1.1;

      final x = (i * candleWidth) + (candleWidth / 2);

      final highY = yForPrice(c.high);
      final lowY = yForPrice(c.low);
      final openY = yForPrice(c.open);
      final closeY = yForPrice(c.close);

      canvas.drawLine(Offset(x, highY), Offset(x, lowY), wickPaint);

      final topY = isBull ? closeY : openY;
      final bottomY = isBull ? openY : closeY;
      final height = (bottomY - topY).abs().clamp(1.2, size.height);

      canvas.drawRect(
        Rect.fromLTWH(x - (bodyWidth / 2), topY, bodyWidth, height),
        wickPaint,
      );
    }

    final placedLabelYs = <double>[];
    double nextNonOverlappingY(double rawY) {
      double y = rawY.clamp(14.0, size.height - 14.0);
      for (final prev in placedLabelYs) {
        if ((y - prev).abs() < 13.0) {
          y = (prev + 13.0).clamp(14.0, size.height - 14.0);
        }
      }
      placedLabelYs.add(y);
      return y;
    }

    void drawLevelLine(double? price, String label, Color color, {bool dashed = true}) {
      if (price == null) return;
      if (price < minPrice || price > maxPrice) return;
      final y = yForPrice(price).clamp(6.0, size.height - 8.0);
      final linePaint = Paint()
        ..color = color.withValues(alpha: 0.85)
        ..strokeWidth = 1.1;

      if (dashed) {
        const dashW = 5.0;
        const gapW = 3.0;
        double startX = 0;
        while (startX < plotWidth) {
          canvas.drawLine(Offset(startX, y), Offset((startX + dashW).clamp(0, plotWidth), y), linePaint);
          startX += dashW + gapW;
        }
      } else {
        canvas.drawLine(Offset(0, y), Offset(plotWidth, y), linePaint);
      }

      // Left pill badge (de-overlapped)
      final labelY = nextNonOverlappingY(y - 10);
      final tp = TextPainter(
        text: TextSpan(
          text: ' $label ',
          style: TextStyle(
            fontSize: 8.0,
            fontWeight: FontWeight.w800,
            color: Colors.white,
            backgroundColor: color.withValues(alpha: 0.82),
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(4, labelY));

      // Right price pill on axis
      final pTp = TextPainter(
        text: TextSpan(
          text: _fmtAxis(price),
          style: const TextStyle(
            fontSize: 8.0,
            fontWeight: FontWeight.w700,
            color: Colors.white,
            fontFamily: 'monospace',
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      final pillRect = Rect.fromLTWH(plotWidth + 2, (y - 6).clamp(1.0, size.height - 13), axisWidth - 4, 12);
      canvas.drawRRect(
        RRect.fromRectAndRadius(pillRect, const Radius.circular(2)),
        Paint()..color = color.withValues(alpha: 0.9),
      );
      pTp.paint(canvas, Offset(plotWidth + 4, pillRect.top + 1.5));
    }

    if (dp != null) {
      // 1. Mark FALSE MOVE (Run above or below 00:00 NY Opening Price) directly on the sweep candle
      if (dp.midnightOpen != null && (dp.judasLow != null || dp.judasHigh != null)) {
        final openPrice = dp.midnightOpen!;
        final isBullishSweep = dp.signal?.isBuy == true ||
            dp.profileType.contains('BULLISH') ||
            (dp.judasLow != null && dp.judasLow! < openPrice && (dp.judasHigh == null || (openPrice - dp.judasLow!) >= (dp.judasHigh! - openPrice)));
        final sweepExtreme = isBullishSweep ? dp.judasLow : dp.judasHigh;

        if (sweepExtreme != null && sweepExtreme >= minPrice && sweepExtreme <= maxPrice) {
          int sweepIdx = 0;
          for (int i = 0; i < visibleCandles.length; i++) {
            if (isBullishSweep && visibleCandles[i].low <= visibleCandles[sweepIdx].low) {
              sweepIdx = i;
            } else if (!isBullishSweep && visibleCandles[i].high >= visibleCandles[sweepIdx].high) {
              sweepIdx = i;
            }
          }
          final sx = (sweepIdx * candleWidth) + (candleWidth / 2);
          final yOpen = yForPrice(openPrice).clamp(6.0, size.height - 8.0);
          final yExt = yForPrice(sweepExtreme).clamp(6.0, size.height - 8.0);
          final fmRect = Rect.fromLTRB(
            (sx - candleWidth * 2.2).clamp(0.0, plotWidth),
            isBullishSweep ? yOpen : yExt,
            (sx + candleWidth * 2.2).clamp(0.0, plotWidth),
            isBullishSweep ? yExt : yOpen,
          );
          canvas.drawRect(fmRect, Paint()..color = const Color(0xFFAB47BC).withValues(alpha: 0.16));
          canvas.drawRect(
            fmRect,
            Paint()
              ..color = const Color(0xFFAB47BC).withValues(alpha: 0.75)
              ..style = PaintingStyle.stroke
              ..strokeWidth = 1.0,
          );
          final fmPaint = Paint()
            ..color = const Color(0xFFCE93D8)
            ..strokeWidth = 1.6;
          canvas.drawLine(Offset(sx, yOpen), Offset(sx, yExt), fmPaint);
          canvas.drawCircle(Offset(sx, yExt), 3.0, fmPaint);

          final fmText = isBullishSweep ? ' FALSE MOVE ↓ ' : ' FALSE MOVE ↑ ';
          final fmTp = TextPainter(
            text: TextSpan(
              text: fmText,
              style: TextStyle(
                fontSize: 8.0,
                fontWeight: FontWeight.w800,
                color: Colors.white,
                backgroundColor: const Color(0xFF6A1B9A).withValues(alpha: 0.9),
              ),
            ),
            textDirection: TextDirection.ltr,
          )..layout();
          final labelX = (sx - fmTp.width / 2).clamp(4.0, (plotWidth - fmTp.width - 4).clamp(4.0, plotWidth));
          final labelY = isBullishSweep
              ? (yExt + 3).clamp(14.0, size.height - 13)
              : (yExt - 13).clamp(14.0, size.height - 13);
          fmTp.paint(canvas, Offset(labelX, labelY));
        }
      }

      // 2. Draw FVG and/or Order Block entry zone box directly on chart
      void drawZoneBox(double? zHigh, double? zLow, String label, Color color) {
        if (zHigh == null || zLow == null) return;
        if (zHigh < minPrice || zLow > maxPrice) return;
        final yTop = yForPrice(zHigh).clamp(4.0, size.height - 6.0);
        final yBot = yForPrice(zLow).clamp(4.0, size.height - 6.0);
        final boxRect = Rect.fromLTRB(plotWidth * 0.42, yTop, plotWidth, yBot);
        canvas.drawRect(boxRect, Paint()..color = color.withValues(alpha: 0.20));
        canvas.drawRect(
          boxRect,
          Paint()
            ..color = color.withValues(alpha: 0.85)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.0,
        );
        final ztp = TextPainter(
          text: TextSpan(
            text: ' $label ',
            style: TextStyle(
              fontSize: 8.0,
              fontWeight: FontWeight.w800,
              color: Colors.black,
              backgroundColor: color.withValues(alpha: 0.9),
            ),
          ),
          textDirection: TextDirection.ltr,
        )..layout();
        ztp.paint(canvas, Offset(plotWidth * 0.44, (yTop - 10).clamp(14.0, size.height - 12)));
      }

      drawZoneBox(dp.fvgHigh, dp.fvgLow, 'FVG', const Color(0xFFFFCA28));
      drawZoneBox(dp.obHigh, dp.obLow, 'OB', const Color(0xFF26C6DA));

      drawLevelLine(dp.midnightOpen, '00:00 NY OPEN', const Color(0xFFFFA726));
      drawLevelLine(dp.mssLevel, 'MSS (${(dp.entryTimeframe ?? timeframe).toUpperCase()})', AppTheme.accent, dashed: false);
      if (dp.signal != null && (dp.signal!.isBuy || dp.signal!.isSell)) {
        drawLevelLine(dp.signal!.entryPrice, 'ENTRY ${dp.signal!.action}', AppTheme.upGreen, dashed: false);
        drawLevelLine(dp.signal!.stopLoss, 'SL', AppTheme.downRed);
        drawLevelLine(dp.signal!.takeProfit1, 'TP1', AppTheme.upGreen);
      }
    }

    // Top-left workflow guide pill
    final guideTp = TextPainter(
      text: TextSpan(
        text: '${symbol.toUpperCase()} · ${timeframe.toUpperCase()}  |  15M Sweep · 5M MSS/FVG · 1M Entry',
        style: const TextStyle(fontSize: 8.5, fontWeight: FontWeight.w600, color: AppTheme.textMuted),
      ),
      textDirection: TextDirection.ltr,
    )..layout();
    guideTp.paint(canvas, const Offset(4, 2));
  }

  @override
  bool shouldRepaint(covariant _CandleChartPainter oldDelegate) => true;
}
