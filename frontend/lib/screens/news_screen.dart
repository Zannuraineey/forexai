import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';
import '../models/news_intelligence.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';

/// Clean Fundamental Terminal tailored to:
/// 1. Forex Factory filtered data (USD, CAD, AUD) focusing on Previous vs Forecast
/// 2. CME FedWatch Tool confluence (Left % vs Right %)
/// 3. DXY context & Breaking Wire, leading directly into Technical Analysis.
class NewsScreen extends StatefulWidget {
  final Function(String)? onSelectInstrumentForAnalysis;

  const NewsScreen({
    super.key,
    this.onSelectInstrumentForAnalysis,
  });

  @override
  State<NewsScreen> createState() => _NewsScreenState();
}

class _NewsScreenState extends State<NewsScreen> {
  Timer? _countdownTimer;
  bool _isLoading = true;
  String? _errorMessage;

  // Stream mode: 0 = Forex Factory Calendar, 1 = Breaking Wire
  int _activeStreamTab = 0;

  // Data states
  DXYMetricsModel? _dxyMetrics;
  List<EconomicEventModel> _allEvents = [];
  List<BreakingNewsItemModel> _breakingNews = [];
  String? _selectedEventId;

  // Filters: default to user's core trio (USD, CAD, AUD) and ALL impacts so nothing is hidden
  String _selectedCurrencyFilter = 'USD_CAD_AUD';
  String _selectedImpactFilter = 'ALL';

  // Live CME FedWatch data from backend (ZQ=F 30-Day Fed Funds Futures)
  Map<String, dynamic>? _fedWatchData;

  static const String _cmeFedWatchUrl =
      'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html';

  final List<Map<String, String>> _currencyPresets = const [
    {'id': 'USD_CAD_AUD', 'label': 'USD · CAD · AUD'},
    {'id': 'USD', 'label': 'USD'},
    {'id': 'CAD', 'label': 'CAD'},
    {'id': 'AUD', 'label': 'AUD'},
    {'id': 'ALL', 'label': 'ALL'},
  ];

  final List<Map<String, String>> _impactPresets = const [
    {'id': 'HIGH_MED', 'label': 'High & Med'},
    {'id': 'HIGH', 'label': 'High Only'},
    {'id': 'ALL', 'label': 'All Impact'},
  ];

  @override
  void initState() {
    super.initState();
    _loadNewsData();
    _countdownTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _countdownTimer?.cancel();
    super.dispose();
  }

  Future<void> _loadNewsData({bool forceRefresh = false}) async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      String? eventsError;
      final eventsFuture = ApiService.getEconomicEvents(forceRefresh: forceRefresh)
          .catchError((e) {
        eventsError = e.toString();
        return <EconomicEventModel>[];
      });
      final dxyFuture = ApiService.getDxyMetrics().then<DXYMetricsModel?>((v) => v).catchError((_) => null);
      final newsFuture = ApiService.getBreakingNews(forceRefresh: forceRefresh)
          .catchError((_) => <BreakingNewsItemModel>[]);
      final fwFuture = ApiService.getFedWatchData(forceRefresh: forceRefresh)
          .then<Map<String, dynamic>?>((v) => v)
          .catchError((_) => null);

      final futures = await Future.wait([dxyFuture, eventsFuture, newsFuture, fwFuture]);

      if (mounted) {
        setState(() {
          _dxyMetrics = futures[0] as DXYMetricsModel?;
          final loadedEvents = futures[1] as List<EconomicEventModel>;
          if (loadedEvents.isNotEmpty) {
            _allEvents = loadedEvents;
          }
          if (eventsError != null && _allEvents.isEmpty) {
            _errorMessage = 'Events load failed: $eventsError';
          }
          _breakingNews = futures[2] as List<BreakingNewsItemModel>;
          _fedWatchData = futures[3] as Map<String, dynamic>?;
          final filtered = _filteredEvents;
          if (filtered.isNotEmpty &&
              (_selectedEventId == null || !filtered.any((e) => e.id == _selectedEventId))) {
            _selectedEventId = filtered.first.id;
          }
          _isLoading = false;
        });
        if (_selectedEventId != null) {
          _refreshFedWatchComparison(_selectedEventId!);
        }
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

  Future<void> _refreshFedWatchComparison(String eventId) async {
    try {
      final fw = await ApiService.getFedWatchData(eventId: eventId);
      if (mounted) {
        setState(() => _fedWatchData = fw);
      }
    } catch (_) {}
  }

  List<EconomicEventModel> get _filteredEvents {
    return _allEvents.where((ev) {
      final cur = ev.currency.toUpperCase();
      if (_selectedCurrencyFilter == 'USD_CAD_AUD') {
        if (cur != 'USD' && cur != 'CAD' && cur != 'AUD') return false;
      } else if (_selectedCurrencyFilter != 'ALL') {
        if (cur != _selectedCurrencyFilter) return false;
      }

      final imp = ev.impact.toUpperCase();
      if (_selectedImpactFilter == 'HIGH') {
        return imp == 'HIGH';
      } else if (_selectedImpactFilter == 'HIGH_MED') {
        return imp == 'HIGH' || imp == 'MEDIUM';
      }
      return true;
    }).toList();
  }

  List<BreakingNewsItemModel> get _filteredNews {
    return _breakingNews.where((item) {
      if (_selectedCurrencyFilter == 'ALL') return true;
      final curs = item.currencies.map((c) => c.toUpperCase()).toSet();
      if (curs.isEmpty) return true;
      if (_selectedCurrencyFilter == 'USD_CAD_AUD') {
        return curs.contains('USD') || curs.contains('CAD') || curs.contains('AUD');
      }
      return curs.contains(_selectedCurrencyFilter);
    }).toList();
  }

  EconomicEventModel? get _activeEvent {
    final list = _filteredEvents;
    if (list.isEmpty) return null;
    if (_selectedEventId != null) {
      final match = list.where((e) => e.id == _selectedEventId);
      if (match.isNotEmpty) return match.first;
    }
    return list.first;
  }

  String _formatEventCountdown(DateTime eventTimeUtc) {
    final diff = eventTimeUtc.difference(DateTime.now().toUtc());
    if (diff.isNegative) {
      final passed = diff.abs();
      if (passed.inMinutes < 15) return 'ACTIVE';
      if (passed.inHours < 1) return 'T+${passed.inMinutes}m';
      return 'T+${passed.inHours}h';
    }
    final h = diff.inHours.toString().padLeft(2, '0');
    final m = (diff.inMinutes % 60).toString().padLeft(2, '0');
    final s = (diff.inSeconds % 60).toString().padLeft(2, '0');
    return 'T-$h:$m:$s';
  }

  /// Evaluates Forecast vs Previous (and Actual if released) per user's rule:
  /// - USD increased (Forecast/Actual > Previous) -> USD Bullish -> XAUUSD SELL
  /// - USD decreased (Forecast/Actual < Previous) -> USD Bearish -> XAUUSD BUY
  _BiasResult _evaluateEventBias(EconomicEventModel ev) {
    final cur = ev.currency.toUpperCase();
    final ref = ev.actual ?? ev.forecast;
    final prev = ev.previous;

    if (ref == null || prev == null) {
      return const _BiasResult(
        currencyDir: 'NEUTRAL',
        xauBias: 'WAIT DATA',
        summary: 'Previous or Forecast not available yet.',
        isXauSell: null,
      );
    }

    final diff = ref - prev;
    if (diff.abs() < 1e-6) {
      return _BiasResult(
        currencyDir: '$cur FLAT',
        xauBias: 'NEUTRAL',
        summary: '${ev.actual != null ? 'Actual' : 'Forecast'} matches Previous ($prev${ev.unit}).',
        isXauSell: null,
      );
    }

    final increased = diff > 0;
    final metricName = ev.actual != null ? 'Actual' : 'Forecast';

    if (cur == 'USD') {
      if (increased) {
        return _BiasResult(
          currencyDir: 'USD ↑ (+${diff.toStringAsFixed(2)}${ev.unit})',
          xauBias: 'XAUUSD SELL',
          summary: '$metricName > Previous ($ref vs $prev${ev.unit}) → USD Stronger → XAUUSD Sell Bias',
          isXauSell: true,
        );
      } else {
        return _BiasResult(
          currencyDir: 'USD ↓ (${diff.toStringAsFixed(2)}${ev.unit})',
          xauBias: 'XAUUSD BUY',
          summary: '$metricName < Previous ($ref vs $prev${ev.unit}) → USD Weaker → XAUUSD Buy Bias',
          isXauSell: false,
        );
      }
    }

    // CAD / AUD context
    if (increased) {
      return _BiasResult(
        currencyDir: '$cur ↑ (+${diff.toStringAsFixed(2)}${ev.unit})',
        xauBias: '$cur BULLISH',
        summary: '$cur $metricName > Previous ($ref vs $prev${ev.unit}) → $cur Strength',
        isXauSell: null,
      );
    } else {
      return _BiasResult(
        currencyDir: '$cur ↓ (${diff.toStringAsFixed(2)}${ev.unit})',
        xauBias: '$cur BEARISH',
        summary: '$cur $metricName < Previous ($ref vs $prev${ev.unit}) → $cur Weakness',
        isXauSell: null,
      );
    }
  }

  void _openCmeFedWatchWebView() {
    if (WebViewPlatform.instance == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('WebView unavailable in this build. Full rebuild needed.')),
      );
      return;
    }

    final controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..loadRequest(Uri.parse(_cmeFedWatchUrl));

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppTheme.background,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(14)),
      ),
      builder: (ctx) => SizedBox(
        height: MediaQuery.of(ctx).size.height * 0.88,
        child: Column(
          children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: const BoxDecoration(
                color: AppTheme.surface,
                border: Border(bottom: BorderSide(color: AppTheme.border)),
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Expanded(
                    child: Text(
                      'CME FedWatch Tool (Live)',
                      style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
                    ),
                  ),
                  IconButton(
                    icon: const Icon(Icons.refresh, size: 18, color: AppTheme.textSecondary),
                    onPressed: () => controller.reload(),
                  ),
                  IconButton(
                    icon: const Icon(Icons.close, size: 18, color: AppTheme.textMuted),
                    onPressed: () => Navigator.pop(ctx),
                  ),
                ],
              ),
            ),
            Expanded(
              child: WebViewWidget(
                controller: controller,
                gestureRecognizers: <Factory<OneSequenceGestureRecognizer>>{
                  Factory<OneSequenceGestureRecognizer>(() => EagerGestureRecognizer()),
                },
              ),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final events = _filteredEvents;
    final activeEv = _activeEvent;

    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        title: const Text('News & Fundamental Radar'),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded, size: 20),
            tooltip: 'Refresh Forex Factory & DXY',
            onPressed: () => _loadNewsData(forceRefresh: true),
          ),
        ],
      ),
      body: _isLoading && _allEvents.isEmpty
          ? const Center(child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.textSecondary))
          : RefreshIndicator(
              onRefresh: () => _loadNewsData(forceRefresh: true),
              color: AppTheme.textPrimary,
              backgroundColor: AppTheme.surface,
              child: ListView(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                children: [
                  if (_errorMessage != null) _buildErrorBanner(),

                  // 1. DXY Quick Card
                  if (_dxyMetrics != null) ...[
                    _buildDxyCompactCard(_dxyMetrics!),
                    const SizedBox(height: 10),
                  ],

                  // 2. CME FedWatch Confluence + Combined XAUUSD Verdict
                  _buildCmeFedWatchCard(activeEv),
                  const SizedBox(height: 12),

                  // 3. Stream Tabs: Forex Factory Calendar vs Breaking Wire
                  _buildStreamSelectorTabs(),
                  const SizedBox(height: 8),

                  // 4. Currency (USD / CAD / AUD) & Impact Filters
                  _buildFilterBar(),
                  const SizedBox(height: 10),

                  // 5. Feed
                  if (_activeStreamTab == 0) ...[
                    if (events.isEmpty)
                      Container(
                        padding: const EdgeInsets.all(16),
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          color: AppTheme.surface,
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: AppTheme.border),
                        ),
                        child: Column(
                          children: [
                            Text(
                              _allEvents.isEmpty
                                  ? 'No events loaded from server. Pull down or tap Refresh.'
                                  : 'No events match filter ($_selectedCurrencyFilter / $_selectedImpactFilter). ${_allEvents.length} total available.',
                              textAlign: TextAlign.center,
                              style: const TextStyle(fontSize: 12, color: AppTheme.textMuted),
                            ),
                            const SizedBox(height: 10),
                            OutlinedButton(
                              onPressed: () {
                                if (_allEvents.isEmpty) {
                                  _loadNewsData(forceRefresh: true);
                                } else {
                                  setState(() {
                                    _selectedCurrencyFilter = 'ALL';
                                    _selectedImpactFilter = 'ALL';
                                  });
                                }
                              },
                              child: Text(
                                _allEvents.isEmpty ? 'Retry Load Events' : 'Show All ${_allEvents.length} Events',
                                style: const TextStyle(fontSize: 11.5, color: AppTheme.accent),
                              ),
                            ),
                          ],
                        ),
                      )
                    else ...[
                      _buildEventsList(events),
                      if (activeEv != null) ...[
                        const SizedBox(height: 12),
                        _buildSelectedEventDetailCard(activeEv),
                      ],
                    ],
                  ] else ...[
                    _buildBreakingNewsList(),
                  ],
                  const SizedBox(height: 24),
                ],
              ),
            ),
    );
  }

  Widget _buildErrorBanner() {
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: AppTheme.downRed.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppTheme.downRed.withValues(alpha: 0.3)),
      ),
      child: Text(_errorMessage!, style: const TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
    );
  }

  Widget _buildDxyCompactCard(DXYMetricsModel dxy) {
    final isBull = dxy.trend == 'BULLISH';
    final isBear = dxy.trend == 'BEARISH';
    final c = isBull ? AppTheme.upGreen : (isBear ? AppTheme.downRed : AppTheme.textSecondary);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Row(
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('DXY BASKET', style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: AppTheme.textMuted)),
              const SizedBox(height: 2),
              Text(
                dxy.value > 0 ? dxy.value.toStringAsFixed(2) : '--',
                style: const TextStyle(fontFamily: 'monospace', fontSize: 16, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
              ),
            ],
          ),
          const SizedBox(width: 14),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
            decoration: BoxDecoration(
              color: c.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(4),
              border: Border.all(color: c.withValues(alpha: 0.4)),
            ),
            child: Text(
              dxy.trend,
              style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: c),
            ),
          ),
          const Spacer(),
          Text(
            dxy.marketRegime,
            style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppTheme.textSecondary),
          ),
        ],
      ),
    );
  }

  Widget _buildCmeFedWatchCard(EconomicEventModel? activeEv) {
    final isLive = _fedWatchData?['is_live'] == true;
    final leftPct = (_fedWatchData?['left_pct'] as num?)?.toDouble();
    final rightPct = (_fedWatchData?['right_pct'] as num?)?.toDouble();
    final leftLabel = (_fedWatchData?['left_label'] ?? 'Left').toString();
    final rightLabel = (_fedWatchData?['right_label'] ?? 'Right').toString();
    final comparison = _fedWatchData?['comparison'] as Map<String, dynamic>?;
    final verdict = comparison?['verdict']?.toString();
    final combinedBias = (comparison?['combined_xauusd_bias'] ?? _fedWatchData?['xauusd_bias'] ?? 'NEUTRAL').toString();
    final status = (comparison?['status'] ?? '').toString();

    Color verdictColor = AppTheme.textSecondary;
    if (combinedBias == 'BEARISH') {
      verdictColor = AppTheme.downRed;
    } else if (combinedBias == 'BULLISH') {
      verdictColor = AppTheme.upGreen;
    } else if (status == 'MIXED_CONFLICT') {
      verdictColor = const Color(0xFFF59E0B);
    }

    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: AppTheme.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  'CME FEDWATCH LIVE CONFLUENCE',
                  style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.textMuted, letterSpacing: 0.6),
                ),
              ),
              InkWell(
                onTap: _openCmeFedWatchWebView,
                borderRadius: BorderRadius.circular(6),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: AppTheme.accent.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: AppTheme.accent.withValues(alpha: 0.4)),
                  ),
                  child: const Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.open_in_new_rounded, size: 12, color: AppTheme.accent),
                      SizedBox(width: 4),
                      Text('Open CME Tool', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.accent)),
                    ],
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (isLive && leftPct != null && rightPct != null) ...[
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Left ($leftLabel): ${leftPct.toStringAsFixed(1)}%',
                    style: const TextStyle(fontFamily: 'monospace', fontSize: 10.5, fontWeight: FontWeight.w600, color: AppTheme.textSecondary),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Right ($rightLabel): ${rightPct.toStringAsFixed(1)}%',
                    textAlign: TextAlign.end,
                    style: const TextStyle(fontFamily: 'monospace', fontSize: 10.5, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: Row(
                children: [
                  Expanded(
                    flex: leftPct.round().clamp(1, 99),
                    child: Container(height: 8, color: AppTheme.upGreen.withValues(alpha: 0.75)),
                  ),
                  Expanded(
                    flex: rightPct.round().clamp(1, 99),
                    child: Container(height: 8, color: AppTheme.downRed.withValues(alpha: 0.85)),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 8),
          ] else ...[
            Text(
              _fedWatchData?['summary']?.toString() ?? 'Loading live CME 30-Day Fed Funds Futures (ZQ=F)...',
              style: const TextStyle(fontSize: 11, color: AppTheme.textMuted),
            ),
            const SizedBox(height: 8),
          ],
          if (verdict != null && verdict.isNotEmpty)
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              decoration: BoxDecoration(
                color: verdictColor.withValues(alpha: 0.13),
                borderRadius: BorderRadius.circular(6),
                border: Border.all(color: verdictColor.withValues(alpha: 0.45)),
              ),
              child: Text(
                verdict,
                style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, color: verdictColor, height: 1.35),
              ),
            ),
          if (widget.onSelectInstrumentForAnalysis != null) ...[
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton.icon(
                onPressed: () => widget.onSelectInstrumentForAnalysis!('XAUUSD'),
                icon: const Icon(Icons.candlestick_chart_outlined, size: 15, color: AppTheme.accent),
                label: const Text(
                  'Check XAUUSD Technicals',
                  style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, color: AppTheme.accent),
                ),
                style: TextButton.styleFrom(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  minimumSize: Size.zero,
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildStreamSelectorTabs() {
    return Row(
      children: [
        _streamTabBtn('Forex Factory Events', 0),
        const SizedBox(width: 8),
        _streamTabBtn('Financial Wire', 1),
      ],
    );
  }

  Widget _streamTabBtn(String label, int index) {
    final selected = _activeStreamTab == index;
    return Expanded(
      child: InkWell(
        onTap: () => setState(() => _activeStreamTab = index),
        borderRadius: BorderRadius.circular(6),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 8),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: selected ? AppTheme.accent : AppTheme.surface,
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: selected ? AppTheme.accent : AppTheme.border),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 11.5,
              fontWeight: FontWeight.w700,
              color: selected ? Colors.white : AppTheme.textSecondary,
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildFilterBar() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          height: 32,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: _currencyPresets.length,
            separatorBuilder: (_, _) => const SizedBox(width: 6),
            itemBuilder: (context, idx) {
              final item = _currencyPresets[idx];
              final sel = _selectedCurrencyFilter == item['id'];
              return ChoiceChip(
                label: Text(item['label']!),
                selected: sel,
                selectedColor: AppTheme.accent,
                backgroundColor: AppTheme.surface,
                side: BorderSide(color: sel ? AppTheme.accent : AppTheme.border),
                labelStyle: TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: sel ? Colors.white : AppTheme.textSecondary,
                ),
                onSelected: (_) {
                  setState(() {
                    _selectedCurrencyFilter = item['id']!;
                    _selectedEventId = null;
                  });
                },
              );
            },
          ),
        ),
        const SizedBox(height: 6),
        SizedBox(
          height: 30,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: _impactPresets.length,
            separatorBuilder: (_, _) => const SizedBox(width: 6),
            itemBuilder: (context, idx) {
              final item = _impactPresets[idx];
              final sel = _selectedImpactFilter == item['id'];
              return ChoiceChip(
                label: Text(item['label']!),
                selected: sel,
                selectedColor: AppTheme.surfaceSubtle,
                backgroundColor: AppTheme.surface,
                side: BorderSide(color: sel ? AppTheme.accent : AppTheme.border),
                labelStyle: TextStyle(
                  fontSize: 10.5,
                  fontWeight: FontWeight.w600,
                  color: sel ? AppTheme.textPrimary : AppTheme.textMuted,
                ),
                onSelected: (_) => setState(() => _selectedImpactFilter = item['id']!),
              );
            },
          ),
        ),
      ],
    );
  }

  Widget _buildEventsList(List<EconomicEventModel> events) {
    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Column(
        children: events.take(15).map((ev) {
          final isSelected = ev.id == (_activeEvent?.id);
          final bias = _evaluateEventBias(ev);
          final impColor = ev.impact.toUpperCase() == 'HIGH' ? AppTheme.downRed : const Color(0xFFF59E0B);
          final biasColor = bias.isXauSell == true
              ? AppTheme.downRed
              : (bias.isXauSell == false ? AppTheme.upGreen : AppTheme.textSecondary);

          return InkWell(
            onTap: () {
              setState(() => _selectedEventId = ev.id);
              _refreshFedWatchComparison(ev.id);
            },
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                color: isSelected ? AppTheme.surfaceSubtle : Colors.transparent,
                border: const Border(bottom: BorderSide(color: AppTheme.borderSubtle)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                        decoration: BoxDecoration(
                          color: impColor.withValues(alpha: 0.14),
                          borderRadius: BorderRadius.circular(4),
                        ),
                        child: Text(
                          '${ev.currency} · ${ev.impact}',
                          style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: impColor),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          ev.title,
                          style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      const SizedBox(width: 6),
                      Text(
                        _formatEventCountdown(ev.eventTimeUtc),
                        style: const TextStyle(fontFamily: 'monospace', fontSize: 10.5, color: AppTheme.textMuted),
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Row(
                    children: [
                      Text(
                        'Prev: ${ev.rawPrevious ?? (ev.previous != null ? '${ev.previous}${ev.unit}' : '--')}',
                        style: const TextStyle(fontFamily: 'monospace', fontSize: 11, color: AppTheme.textSecondary),
                      ),
                      const SizedBox(width: 12),
                      Text(
                        'Fcst: ${ev.rawForecast ?? (ev.forecast != null ? '${ev.forecast}${ev.unit}' : '--')}',
                        style: const TextStyle(fontFamily: 'monospace', fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
                      ),
                      if (ev.actual != null || ev.rawActual != null) ...[
                        const SizedBox(width: 12),
                        Text(
                          'Act: ${ev.rawActual ?? '${ev.actual}${ev.unit}'}',
                          style: TextStyle(fontFamily: 'monospace', fontSize: 11, fontWeight: FontWeight.w700, color: biasColor),
                        ),
                      ],
                      const Spacer(),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                        decoration: BoxDecoration(
                          color: biasColor.withValues(alpha: 0.12),
                          borderRadius: BorderRadius.circular(4),
                        ),
                        child: Text(
                          bias.xauBias,
                          style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: biasColor),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          );
        }).toList(),
      ),
    );
  }

  Widget _buildSelectedEventDetailCard(EconomicEventModel ev) {
    final bias = _evaluateEventBias(ev);
    final biasColor = bias.isXauSell == true
        ? AppTheme.downRed
        : (bias.isXauSell == false ? AppTheme.upGreen : AppTheme.textSecondary);

    return Container(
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
            '${ev.currency} • ${ev.title}',
            style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
          ),
          const SizedBox(height: 6),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(
              color: biasColor.withValues(alpha: 0.1),
              borderRadius: BorderRadius.circular(6),
            ),
            child: Text(
              bias.summary,
              style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: biasColor),
            ),
          ),
          if (ev.meaning.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              ev.meaning,
              style: const TextStyle(fontSize: 11.5, color: AppTheme.textSecondary, height: 1.35),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildBreakingNewsList() {
    final list = _filteredNews;
    if (list.isEmpty) {
      return _buildEmptyCard('No breaking financial wire headlines for this filter.');
    }
    return Column(
      children: list.take(12).map((item) {
        return Container(
          margin: const EdgeInsets.only(bottom: 8),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: AppTheme.surface,
            borderRadius: BorderRadius.circular(8),
            border: Border.all(color: AppTheme.border),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    '${item.source} · ${item.currencies.join(', ')}',
                    style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: AppTheme.accent),
                  ),
                  Text(
                    item.sentiment,
                    style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: AppTheme.textMuted),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                item.title,
                style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
              ),
              if (item.summary.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  item.summary,
                  style: const TextStyle(fontSize: 11.5, color: AppTheme.textSecondary),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ],
          ),
        );
      }).toList(),
    );
  }

  Widget _buildEmptyCard(String msg) {
    return Container(
      padding: const EdgeInsets.all(20),
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Text(msg, style: const TextStyle(fontSize: 12, color: AppTheme.textMuted)),
    );
  }
}

class _BiasResult {
  final String currencyDir;
  final String xauBias;
  final String summary;
  final bool? isXauSell;

  const _BiasResult({
    required this.currencyDir,
    required this.xauBias,
    required this.summary,
    required this.isXauSell,
  });
}
