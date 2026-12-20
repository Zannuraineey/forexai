import 'dart:async';
import 'package:flutter/material.dart';
import '../models/daily_profile.dart';
import '../models/market_item.dart';
import '../models/session_state.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import 'settings_screen.dart';

class MarketsScreen extends StatefulWidget {
  final Function(String symbol) onSelectInstrumentForAnalysis;

  const MarketsScreen({
    Key? key,
    required this.onSelectInstrumentForAnalysis,
  }) : super(key: key);

  @override
  State<MarketsScreen> createState() => _MarketsScreenState();
}

class _MarketsScreenState extends State<MarketsScreen> {
  List<MarketItem> _items = [];
  Map<String, DailyProfile> _profilesBySymbol = {};
  CurrentSessionState? _sessionState;
  bool _isLoading = true;
  String? _errorMessage;
  Timer? _refreshTimer;

  @override
  void initState() {
    super.initState();
    _loadData();
    _refreshTimer = Timer.periodic(const Duration(seconds: 4), (_) {
      if (mounted) _autoRefreshData();
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    super.dispose();
  }

  Future<void> _autoRefreshData() async {
    try {
      final items = await ApiService.getWatchlistSummary(forceRefresh: true);
      Map<String, DailyProfile> profiles = Map.of(_profilesBySymbol);
      try {
        final list = await ApiService.getWatchlistDailyProfiles(forceRefresh: true);
        profiles = {for (final p in list) p.symbol.toUpperCase(): p};
      } catch (_) {}
      if (mounted) {
        setState(() {
          _items = items;
          _profilesBySymbol = profiles;
          _errorMessage = null;
        });
      }
    } catch (_) {}
  }

  Future<void> _loadData() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final sessionFuture = ApiService.getCurrentSession(forceRefresh: true);
      final watchlistFuture = ApiService.getWatchlistSummary(forceRefresh: true);
      final profilesFuture = ApiService.getWatchlistDailyProfiles(forceRefresh: true)
          .catchError((_) => <DailyProfile>[]);

      final results = await Future.wait([sessionFuture, watchlistFuture, profilesFuture]);
      if (mounted) {
        final profiles = results[2] as List<DailyProfile>;
        setState(() {
          _sessionState = results[0] as CurrentSessionState;
          _items = results[1] as List<MarketItem>;
          _profilesBySymbol = {for (final p in profiles) p.symbol.toUpperCase(): p};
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

  Future<void> _showAddSymbolDialog() async {
    final controller = TextEditingController();
    final symbol = await showDialog<String>(
      context: context,
      builder: (ctx) {
        return AlertDialog(
          backgroundColor: AppTheme.surface,
          title: const Text(
            'Add symbol',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppTheme.textPrimary),
          ),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Defaults are XAUUSD and XAGUSD. Add any catalog symbol you want to monitor (e.g. EURUSD, STPRNG, BTCUSD).',
                style: TextStyle(fontSize: 12, color: AppTheme.textSecondary, height: 1.35),
              ),
              const SizedBox(height: 14),
              TextField(
                controller: controller,
                autofocus: true,
                textCapitalization: TextCapitalization.characters,
                style: const TextStyle(
                  fontFamily: 'monospace',
                  fontSize: 15,
                  fontWeight: FontWeight.w600,
                  color: AppTheme.textPrimary,
                ),
                decoration: InputDecoration(
                  hintText: 'e.g. EURUSD',
                  hintStyle: const TextStyle(color: AppTheme.textMuted, fontSize: 14),
                  filled: true,
                  fillColor: AppTheme.surfaceSubtle,
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(8),
                    borderSide: const BorderSide(color: AppTheme.border),
                  ),
                  enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(8),
                    borderSide: const BorderSide(color: AppTheme.border),
                  ),
                  focusedBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(8),
                    borderSide: const BorderSide(color: AppTheme.accent),
                  ),
                  contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                ),
                onSubmitted: (v) => Navigator.pop(ctx, v.trim().toUpperCase()),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Cancel', style: TextStyle(color: AppTheme.textMuted)),
            ),
            TextButton(
              onPressed: () => Navigator.pop(ctx, controller.text.trim().toUpperCase()),
              child: const Text('Add', style: TextStyle(color: AppTheme.accent, fontWeight: FontWeight.w700)),
            ),
          ],
        );
      },
    );

    if (symbol == null || symbol.isEmpty) return;

    try {
      final result = await ApiService.toggleInstrument(symbol);
      final isActive = result['is_active'] == true;
      // If it was already active and toggle turned it off, turn it back on
      if (!isActive) {
        await ApiService.toggleInstrument(symbol);
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('$symbol added to watchlist'),
            backgroundColor: AppTheme.surfaceSubtle,
          ),
        );
        await _loadData();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Could not add $symbol. Use a catalog symbol (e.g. EURUSD, STPRNG).'),
            backgroundColor: AppTheme.downRed,
          ),
        );
      }
    }
  }

  Future<void> _removeSymbol(String symbol) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppTheme.surface,
        title: const Text('Remove from watchlist?', style: TextStyle(fontSize: 16, color: AppTheme.textPrimary)),
        content: Text(
          'Stop monitoring $symbol for daily-profile signals?',
          style: const TextStyle(fontSize: 13, color: AppTheme.textSecondary),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel', style: TextStyle(color: AppTheme.textMuted)),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Remove', style: TextStyle(color: AppTheme.downRed, fontWeight: FontWeight.w700)),
          ),
        ],
      ),
    );
    if (confirm != true) return;

    try {
      await ApiService.toggleInstrument(symbol);
      if (mounted) await _loadData();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to remove: $e'), backgroundColor: AppTheme.downRed),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        title: const Text('Markets'),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded, size: 20),
            onPressed: _loadData,
          ),
          IconButton(
            icon: const Icon(Icons.add_rounded, size: 22),
            tooltip: 'Add symbol',
            onPressed: _showAddSymbolDialog,
          ),
          IconButton(
            icon: const Icon(Icons.settings_outlined, size: 20),
            tooltip: 'Settings',
            onPressed: () {
              Navigator.push(
                context,
                MaterialPageRoute(builder: (_) => const SettingsScreen()),
              );
            },
          ),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.textSecondary))
          : RefreshIndicator(
              onRefresh: _loadData,
              color: AppTheme.textPrimary,
              backgroundColor: AppTheme.surface,
              child: ListView(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                children: [
                  if (_errorMessage != null) _buildOfflineBanner(),
                  _buildSessionBar(),
                  const SizedBox(height: 10),
                  const Text(
                    'Watchlist · defaults XAUUSD & XAGUSD · add your own anytime',
                    style: TextStyle(fontSize: 11, color: AppTheme.textMuted),
                  ),
                  const SizedBox(height: 12),
                  _buildWatchlistTable(),
                ],
              ),
            ),
    );
  }

  Widget _buildOfflineBanner() {
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: AppTheme.invalidated.withOpacity(0.1),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.invalidated.withOpacity(0.3)),
      ),
      child: Text(
        'Connecting to backend at ${ApiService.baseUrl}... Pull down to refresh.',
        style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary),
      ),
    );
  }

  Widget _buildSessionBar() {
    final active = _sessionState?.activeSessions ?? [];
    final activeStr = active.isEmpty ? 'Off-Session' : active.join(' • ').toUpperCase();
    final isOverlap = _sessionState?.isOverlap ?? false;

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Row(
        children: [
          Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: active.isNotEmpty ? AppTheme.upGreen : AppTheme.textMuted,
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              'Session: $activeStr',
              style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppTheme.textPrimary),
              overflow: TextOverflow.ellipsis,
            ),
          ),
          if (isOverlap) ...[
            const SizedBox(width: 8),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
              decoration: BoxDecoration(
                color: AppTheme.accent.withValues(alpha: 0.15),
                borderRadius: BorderRadius.circular(4),
              ),
              child: const Text(
                'OVERLAP',
                style: TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: AppTheme.accent),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildWatchlistTable() {
    if (_items.isEmpty) {
      return Container(
        padding: const EdgeInsets.all(24),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: AppTheme.border),
        ),
        child: Column(
          children: [
            const Text(
              'No symbols on your watchlist',
              style: TextStyle(color: AppTheme.textSecondary, fontSize: 13),
            ),
            const SizedBox(height: 8),
            const Text(
              'Defaults seed XAUUSD & XAGUSD. Add any symbol you want to monitor.',
              textAlign: TextAlign.center,
              style: TextStyle(color: AppTheme.textMuted, fontSize: 11),
            ),
            const SizedBox(height: 12),
            OutlinedButton(
              onPressed: _showAddSymbolDialog,
              style: OutlinedButton.styleFrom(
                side: const BorderSide(color: AppTheme.border),
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              ),
              child: const Text('Add symbol', style: TextStyle(color: AppTheme.textPrimary, fontSize: 12)),
            ),
          ],
        ),
      );
    }

    return Container(
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Column(
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
            decoration: const BoxDecoration(
              border: Border(bottom: BorderSide(color: AppTheme.border)),
            ),
            child: const Row(
              children: [
                Expanded(
                  flex: 3,
                  child: Text('SYMBOL', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.textMuted)),
                ),
                Expanded(
                  flex: 3,
                  child: Text('PROFILE', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.textMuted)),
                ),
                Expanded(
                  flex: 3,
                  child: Text('LAST', textAlign: TextAlign.right, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.textMuted)),
                ),
                Expanded(
                  flex: 2,
                  child: Text('CHG %', textAlign: TextAlign.right, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.textMuted)),
                ),
              ],
            ),
          ),
          ListView.separated(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            itemCount: _items.length,
            separatorBuilder: (_, __) => const Divider(height: 1, color: AppTheme.borderSubtle),
            itemBuilder: (context, idx) {
              final item = _items[idx];
              final isPositive = item.isPositive;
              final chgColor = isPositive ? AppTheme.upGreen : AppTheme.downRed;
              final profile = _profilesBySymbol[item.symbol.toUpperCase()];
              final signal = profile?.signal;
              final hasSignal = signal != null && (signal.isBuy || signal.isSell);
              final profileLabel = hasSignal
                  ? '${signal.action} · ${profile!.shortProfileLabel}'
                  : (profile?.shortProfileLabel ?? 'Monitoring');
              final profileColor = hasSignal
                  ? (signal.isBuy ? AppTheme.upGreen : AppTheme.downRed)
                  : AppTheme.textMuted;

              return InkWell(
                onTap: () => widget.onSelectInstrumentForAnalysis(item.symbol),
                onLongPress: () => _removeSymbol(item.symbol),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
                  child: Row(
                    children: [
                      Expanded(
                        flex: 3,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              item.symbol,
                              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14, color: AppTheme.textPrimary),
                            ),
                            Text(
                              item.baseAsset.isNotEmpty && item.quoteAsset.isNotEmpty
                                  ? '${item.baseAsset}/${item.quoteAsset}'
                                  : item.symbol,
                              style: const TextStyle(fontSize: 11, color: AppTheme.textMuted),
                            ),
                          ],
                        ),
                      ),
                      Expanded(
                        flex: 3,
                        child: Row(
                          children: [
                            Container(
                              width: 6,
                              height: 6,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: hasSignal
                                    ? profileColor
                                    : (item.marketStatus == 'Open' ? AppTheme.upGreen : AppTheme.textMuted),
                              ),
                            ),
                            const SizedBox(width: 6),
                            Expanded(
                              child: Text(
                                profileLabel,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontSize: 11,
                                  fontWeight: hasSignal ? FontWeight.w700 : FontWeight.w500,
                                  color: profileColor,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      Expanded(
                        flex: 3,
                        child: Text(
                          item.formattedPrice,
                          textAlign: TextAlign.right,
                          style: const TextStyle(
                            fontFamily: 'monospace',
                            fontWeight: FontWeight.w600,
                            fontSize: 14,
                            color: AppTheme.textPrimary,
                          ),
                        ),
                      ),
                      Expanded(
                        flex: 2,
                        child: Text(
                          item.formattedChange,
                          textAlign: TextAlign.right,
                          style: TextStyle(
                            fontFamily: 'monospace',
                            fontWeight: FontWeight.w600,
                            fontSize: 13,
                            color: chgColor,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
        ],
      ),
    );
  }
}
