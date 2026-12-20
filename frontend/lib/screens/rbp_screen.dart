import 'dart:async';
import 'package:flutter/material.dart';
import '../models/rbp_model.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';

class RbpScreen extends StatefulWidget {
  final String initialSymbol;
  final void Function(String symbol)? onOpenChart;

  const RbpScreen({
    super.key,
    this.initialSymbol = 'XAUUSD',
    this.onOpenChart,
  });

  @override
  State<RbpScreen> createState() => _RbpScreenState();
}

class _RbpScreenState extends State<RbpScreen> {
  late String _selectedSymbol;
  List<String> _symbols = ['XAUUSD', 'XAGUSD'];
  RBPAnalysisResponse? _analysis;
  bool _isLoading = true;
  String? _errorMessage;
  Timer? _refreshTimer;

  @override
  void initState() {
    super.initState();
    _selectedSymbol = widget.initialSymbol;
    _initAndLoad();
    _refreshTimer = Timer.periodic(const Duration(seconds: 20), (_) {
      if (mounted) _loadRbp(silent: true);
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
      final active = await ApiService.getActiveSymbols();
      if (mounted && active.isNotEmpty) {
        _symbols = active;
        if (!_symbols.contains(_selectedSymbol)) {
          _selectedSymbol = _symbols.first;
        }
      }
    } catch (_) {}
    await _loadRbp();
  }

  Future<void> _loadRbp({bool silent = false}) async {
    if (!silent && mounted) {
      setState(() {
        _isLoading = true;
        _errorMessage = null;
      });
    }
    try {
      final res = await ApiService.getRbpAnalysis(_selectedSymbol);
      if (mounted) {
        setState(() {
          _analysis = res;
          _isLoading = false;
          _errorMessage = null;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _isLoading = false;
          _errorMessage = 'Unable to load RBP analysis ($e)';
        });
      }
    }
  }

  String _fmtPrice(double price) {
    if (price >= 1000) return price.toStringAsFixed(2);
    if (price >= 10) return price.toStringAsFixed(3);
    return price.toStringAsFixed(5);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        title: const Text('RBP • Rejected Breakout'),
        actions: [
          if (widget.onOpenChart != null)
            IconButton(
              icon: const Icon(Icons.candlestick_chart_outlined, size: 20),
              tooltip: 'Open Chart',
              onPressed: () => widget.onOpenChart!(_selectedSymbol),
            ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded, size: 20),
            onPressed: () => _loadRbp(),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => _loadRbp(),
        color: AppTheme.textPrimary,
        backgroundColor: AppTheme.surface,
        child: ListView(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          children: [
            _buildSymbolBar(),
            const SizedBox(height: 12),
            _buildRulesBanner(),
            const SizedBox(height: 14),
            if (_errorMessage != null) _buildErrorCard(),
            if (_isLoading && _analysis == null)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 48),
                child: Center(
                  child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.textSecondary),
                ),
              )
            else if (_analysis != null) ...[
              if (_analysis!.activeSignal != null) ...[
                _buildActiveSignalCard(_analysis!.activeSignal!),
                const SizedBox(height: 16),
              ],
              _buildSectionTitle('MULTI-TIMEFRAME RBP MODELS'),
              const SizedBox(height: 8),
              ..._analysis!.variants.map(_buildVariantCard),
              const SizedBox(height: 16),
              _buildSectionTitle('MSNR KEY LEVELS (QM • V • A • RBS • SBR)'),
              const SizedBox(height: 8),
              _buildKeyLevelsCard(_analysis!.keyLevels),
              const SizedBox(height: 24),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildSymbolBar() {
    return SizedBox(
      height: 36,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: _symbols.length,
        separatorBuilder: (_, _) => const SizedBox(width: 8),
        itemBuilder: (context, idx) {
          final sym = _symbols[idx];
          final selected = sym == _selectedSymbol;
          return ChoiceChip(
            label: Text(sym),
            selected: selected,
            selectedColor: AppTheme.accent,
            backgroundColor: AppTheme.surface,
            side: BorderSide(color: selected ? AppTheme.accent : AppTheme.border),
            labelStyle: TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: selected ? Colors.white : AppTheme.textSecondary,
            ),
            onSelected: (_) {
              if (_selectedSymbol != sym) {
                setState(() => _selectedSymbol = sym);
                _loadRbp();
              }
            },
          );
        },
      ),
    );
  }

  Widget _buildRulesBanner() {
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
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'RBP = Rejected Breakout & Pullback',
                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
              ),
              if (_analysis != null)
                Text(
                  '${_analysis!.symbol} · ${_fmtPrice(_analysis!.currentPrice)}',
                  style: const TextStyle(
                    fontFamily: 'monospace',
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: AppTheme.accent,
                  ),
                ),
            ],
          ),
          const SizedBox(height: 6),
          const Text(
            'WRW (1D BO)  ·  DRD (4H / 2H BO)  ·  4R4 (1H / 15m BO)\nKey Levels: QM (use CE), V Shape, A Shape, RBS, SBR',
            style: TextStyle(fontSize: 11, color: AppTheme.textMuted, height: 1.4),
          ),
        ],
      ),
    );
  }

  Widget _buildErrorCard() {
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppTheme.downRed.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.downRed.withValues(alpha: 0.4)),
      ),
      child: Text(_errorMessage!, style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
    );
  }

  Widget _buildActiveSignalCard(RBPSignalSetup sig) {
    final isBuy = sig.action.toUpperCase() == 'BUY';
    final color = isBuy ? AppTheme.upGreen : AppTheme.downRed;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: color.withValues(alpha: 0.55)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: color,
                  borderRadius: BorderRadius.circular(4),
                ),
                child: Text(
                  '${sig.action} · ${sig.variant}',
                  style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w800, color: Colors.white),
                ),
              ),
              const SizedBox(width: 8),
              Text(
                '${sig.boTimeframe} · ${sig.keyLevelType}',
                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
              ),
              const Spacer(),
              Text(
                sig.status == 'SIGNAL_READY' ? 'READY' : 'PULLBACK',
                style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: color),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(sig.summary, style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary, height: 1.35)),
          const SizedBox(height: 12),
          Row(
            children: [
              _metricCell('ENTRY (CE)', _fmtPrice(sig.entryPrice), AppTheme.textPrimary),
              _metricCell('SL', _fmtPrice(sig.stopLoss), AppTheme.downRed),
              _metricCell('TP1', _fmtPrice(sig.tp1), AppTheme.upGreen),
              _metricCell('TP2 EXT', _fmtPrice(sig.tp2Extreme), AppTheme.upGreen),
            ],
          ),
        ],
      ),
    );
  }

  Widget _metricCell(String label, String value, Color valColor) {
    return Expanded(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: const TextStyle(fontSize: 10, color: AppTheme.textMuted, fontWeight: FontWeight.w600)),
          const SizedBox(height: 2),
          Text(
            value,
            style: TextStyle(fontFamily: 'monospace', fontSize: 12, fontWeight: FontWeight.w700, color: valColor),
          ),
        ],
      ),
    );
  }

  Widget _buildVariantCard(RBPVariantResult v) {
    Color statusColor;
    switch (v.status) {
      case 'SIGNAL_READY':
        statusColor = AppTheme.upGreen;
        break;
      case 'WAITING_PULLBACK':
        statusColor = AppTheme.accent;
        break;
      case 'WAITING_BO':
        statusColor = const Color(0xFFF59E0B);
        break;
      default:
        statusColor = AppTheme.textMuted;
    }

    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: v.signal != null ? statusColor.withValues(alpha: 0.5) : AppTheme.border,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  v.title,
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: statusColor.withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(4),
                  border: Border.all(color: statusColor.withValues(alpha: 0.45)),
                ),
                child: Text(
                  v.status.replaceAll('_', ' '),
                  style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: statusColor),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          _stepRow(
            done: v.rejectionDetected,
            text: v.rejectedKeyLevel != null
                ? '1. ${v.htfTimeframe.toUpperCase()} Rejected ${v.rejectedKeyLevel!.levelType} @ ${_fmtPrice(v.rejectedKeyLevel!.price)} (${v.rejectionDirection})'
                : '1. ${v.htfTimeframe.toUpperCase()} Key Level Rejection: scanning QM / V / A / RBS / SBR',
          ),
          const SizedBox(height: 4),
          _stepRow(
            done: v.confirmedBo != null,
            text: v.confirmedBo != null
                ? '2. ${v.confirmedBo!.label} @ ${_fmtPrice(v.confirmedBo!.boLevel ?? 0)}'
                : '2. LTF Breakout: ${v.ltfBoOptions.join(' or ')}',
          ),
          const SizedBox(height: 4),
          _stepRow(
            done: v.signal != null,
            text: v.signal != null
                ? '3. Pullback QML CE @ ${_fmtPrice(v.signal!.entryPrice)} · SL ${_fmtPrice(v.signal!.stopLoss)} · TP1 ${_fmtPrice(v.signal!.tp1)} · TP2 ${_fmtPrice(v.signal!.tp2Extreme)}'
                : '3. Pullback Entry (QML • use CE) after BO',
          ),
          if (v.boChecks.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: v.boChecks.map((b) {
                final c = b.confirmed ? AppTheme.upGreen : AppTheme.textMuted;
                return Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: AppTheme.surfaceSubtle,
                    borderRadius: BorderRadius.circular(5),
                    border: Border.all(color: b.confirmed ? AppTheme.upGreen.withValues(alpha: 0.45) : AppTheme.border),
                  ),
                  child: Text(
                    b.label,
                    style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: c),
                  ),
                );
              }).toList(),
            ),
          ],
        ],
      ),
    );
  }

  Widget _stepRow({required bool done, required String text}) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(
          done ? Icons.check_circle_rounded : Icons.radio_button_unchecked_rounded,
          size: 14,
          color: done ? AppTheme.upGreen : AppTheme.textMuted,
        ),
        const SizedBox(width: 6),
        Expanded(
          child: Text(
            text,
            style: TextStyle(
              fontSize: 11.5,
              color: done ? AppTheme.textPrimary : AppTheme.textSecondary,
              height: 1.3,
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildKeyLevelsCard(List<RBPKeyLevel> levels) {
    if (levels.isEmpty) {
      return Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: AppTheme.border),
        ),
        child: const Text(
          'No MSNR Key Levels detected yet for this symbol.',
          style: TextStyle(fontSize: 12, color: AppTheme.textMuted),
        ),
      );
    }

    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: AppTheme.border),
      ),
      child: Column(
        children: levels.take(10).map((lv) {
          final isBull = lv.direction == 'BULLISH';
          final c = isBull ? AppTheme.upGreen : AppTheme.downRed;
          return Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
            decoration: const BoxDecoration(
              border: Border(bottom: BorderSide(color: AppTheme.border, width: 0.6)),
            ),
            child: Row(
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                    color: c.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: Text(
                    '${lv.timeframe.toUpperCase()} ${lv.levelType}',
                    style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: c),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    '${lv.label} · ${lv.freshness}',
                    style: const TextStyle(fontSize: 11, color: AppTheme.textSecondary),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                Text(
                  _fmtPrice(lv.cePrice),
                  style: const TextStyle(
                    fontFamily: 'monospace',
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: AppTheme.textPrimary,
                  ),
                ),
              ],
            ),
          );
        }).toList(),
      ),
    );
  }

  Widget _buildSectionTitle(String title) {
    return Text(
      title,
      style: const TextStyle(
        fontSize: 11,
        fontWeight: FontWeight.w700,
        letterSpacing: 0.8,
        color: AppTheme.textMuted,
      ),
    );
  }
}
