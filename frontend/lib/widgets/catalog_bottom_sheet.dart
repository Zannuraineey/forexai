import 'package:flutter/material.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';

class CatalogBottomSheet extends StatefulWidget {
  final VoidCallback onToggled;
  final bool rbpMode;

  const CatalogBottomSheet({
    super.key,
    required this.onToggled,
    this.rbpMode = false,
  });

  @override
  State<CatalogBottomSheet> createState() => _CatalogBottomSheetState();
}

class _CatalogBottomSheetState extends State<CatalogBottomSheet> {
  bool _isLoading = true;
  List<dynamic> _items = [];
  String _selectedCategory = 'all';
  String _searchQuery = '';
  final TextEditingController _searchController = TextEditingController();

  final List<Map<String, String>> _categories = const [
    {'id': 'all', 'label': 'All Pairs'},
    {'id': 'metals', 'label': 'Metals (4)'},
    {'id': 'major_pairs', 'label': 'Forex Majors (9)'},
    {'id': 'volatility', 'label': 'Volatility 2s (5)'},
    {'id': 'volatility_1s', 'label': 'Volatility 1s (10)'},
    {'id': 'jump', 'label': 'Jump (5)'},
    {'id': 'step', 'label': 'Step (5)'},
    {'id': 'crypto', 'label': 'Crypto (2)'},
  ];

  @override
  void initState() {
    super.initState();
    _fetchCatalog();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _fetchCatalog() async {
    setState(() => _isLoading = true);
    try {
      final res = widget.rbpMode
          ? await ApiService.getRbpCatalog()
          : await ApiService.getInstrumentCatalog();
      if (mounted) {
        setState(() {
          _items = res['items'] ?? [];
          _isLoading = false;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() => _isLoading = false);
      }
    }
  }

  Future<void> _toggle(String symbol) async {
    try {
      if (widget.rbpMode) {
        await ApiService.toggleRbpInstrument(symbol);
      } else {
        await ApiService.toggleInstrument(symbol);
      }
      await _fetchCatalog();
      widget.onToggled();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to toggle: $e'), backgroundColor: AppTheme.downRed),
        );
      }
    }
  }

  List<dynamic> get _filteredItems {
    return _items.where((i) {
      final market = (i['market'] ?? '').toString();
      final submarket = (i['submarket'] ?? '').toString();
      final sym = (i['symbol'] ?? '').toString().toUpperCase();
      final name = (i['display_name'] ?? '').toString().toUpperCase();

      if (_searchQuery.isNotEmpty) {
        final q = _searchQuery.toUpperCase();
        if (!sym.contains(q) && !name.contains(q)) {
          return false;
        }
      }

      if (_selectedCategory == 'all') return true;

      if (_selectedCategory == 'metals') {
        return submarket == 'metals' ||
            sym.startsWith('XAU') ||
            sym.startsWith('XAG') ||
            sym.startsWith('XPT') ||
            sym.startsWith('XPD');
      }
      if (_selectedCategory == 'major_pairs') {
        return submarket == 'major_pairs' || (market == 'forex' && !sym.startsWith('X'));
      }
      if (_selectedCategory == 'volatility') {
        return (submarket == 'volatility' && !sym.startsWith('1HZ')) ||
            (sym.startsWith('R_') && !sym.contains('HZ'));
      }
      if (_selectedCategory == 'volatility_1s') {
        return submarket == 'volatility_1s' || sym.startsWith('1HZ');
      }
      if (_selectedCategory == 'jump') {
        return submarket == 'jump' ||
            (submarket == 'jump_step' && sym.startsWith('JD')) ||
            sym.startsWith('JD');
      }
      if (_selectedCategory == 'step') {
        const stepSymbols = {'STPRNG', 'STPRNG2', 'STPRNG3', 'STPRNG4', 'STPRNG5'};
        return submarket == 'step' || stepSymbols.contains(sym);
      }
      if (_selectedCategory == 'crypto') {
        return market == 'cryptocurrency' ||
            submarket == 'crypto' ||
            sym.startsWith('BTC') ||
            sym.startsWith('ETH');
      }
      return market == _selectedCategory || submarket == _selectedCategory;
    }).toList();
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      height: MediaQuery.of(context).size.height * 0.85,
      padding: const EdgeInsets.only(top: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        widget.rbpMode ? 'RBP Instrument Catalog' : 'Instrument Catalog',
                        style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                      ),
                      Text(
                        widget.rbpMode
                            ? 'Toggle independent pairs for RBP scanning & alerts'
                            : 'Toggle instruments to monitor Markets & receive alerts',
                        style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                  ),
                ),
                IconButton(
                  icon: const Icon(Icons.close_rounded, color: AppTheme.textMuted),
                  onPressed: () => Navigator.pop(context),
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: TextField(
              controller: _searchController,
              onChanged: (val) => setState(() => _searchQuery = val.trim()),
              style: const TextStyle(fontSize: 13, color: AppTheme.textPrimary),
              decoration: InputDecoration(
                hintText: 'Search symbol or name (e.g. XAUUSD, STPRNG, EURUSD)...',
                hintStyle: const TextStyle(fontSize: 12, color: AppTheme.textMuted),
                prefixIcon: const Icon(Icons.search_rounded, size: 18, color: AppTheme.textMuted),
                suffixIcon: _searchQuery.isNotEmpty
                    ? IconButton(
                        icon: const Icon(Icons.clear_rounded, size: 16, color: AppTheme.textMuted),
                        onPressed: () {
                          _searchController.clear();
                          setState(() => _searchQuery = '');
                        },
                      )
                    : null,
                filled: true,
                fillColor: AppTheme.surfaceSubtle,
                isDense: true,
                contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(10),
                  borderSide: const BorderSide(color: AppTheme.border),
                ),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(10),
                  borderSide: const BorderSide(color: AppTheme.border),
                ),
                focusedBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(10),
                  borderSide: const BorderSide(color: AppTheme.accent),
                ),
              ),
            ),
          ),
          const SizedBox(height: 10),
          SizedBox(
            height: 38,
            child: ListView.separated(
              padding: const EdgeInsets.symmetric(horizontal: 16),
              scrollDirection: Axis.horizontal,
              itemCount: _categories.length,
              separatorBuilder: (_, _) => const SizedBox(width: 8),
              itemBuilder: (context, idx) {
                final cat = _categories[idx];
                final isSelected = _selectedCategory == cat['id'];
                return ChoiceChip(
                  label: Text(cat['label']!),
                  selected: isSelected,
                  selectedColor: AppTheme.primary,
                  backgroundColor: AppTheme.surfaceLight,
                  labelStyle: TextStyle(
                    fontSize: 12,
                    fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
                    color: isSelected ? Colors.white : AppTheme.textSecondary,
                  ),
                  onSelected: (_) {
                    setState(() => _selectedCategory = cat['id']!);
                  },
                );
              },
            ),
          ),
          const Divider(color: AppTheme.border, height: 24),
          Expanded(
            child: _isLoading
                ? const Center(child: CircularProgressIndicator(color: AppTheme.primaryLight))
                : _filteredItems.isEmpty
                    ? const Center(
                        child: Text(
                          'No instruments in this category.',
                          style: TextStyle(color: AppTheme.textMuted, fontSize: 13),
                        ),
                      )
                    : ListView.builder(
                        itemCount: _filteredItems.length,
                        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                        itemBuilder: (context, idx) {
                          final item = _filteredItems[idx];
                          final sym = item['symbol'] as String;
                          final name = item['display_name'] as String;
                          final sub = item['submarket'] as String;
                          final isActive = item['is_active'] as bool? ?? false;

                          return Container(
                            margin: const EdgeInsets.only(bottom: 8),
                            decoration: BoxDecoration(
                              color: AppTheme.surface,
                              borderRadius: BorderRadius.circular(12),
                              border: Border.all(
                                color: isActive
                                    ? AppTheme.primaryLight.withValues(alpha: 0.4)
                                    : AppTheme.border,
                              ),
                            ),
                            child: ListTile(
                              title: Text(
                                sym,
                                style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14),
                              ),
                              subtitle: Text(
                                '$name • ${sub.toUpperCase()}',
                                style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary),
                              ),
                              trailing: Switch.adaptive(
                                value: isActive,
                                activeThumbColor: AppTheme.primaryLight,
                                onChanged: (_) => _toggle(sym),
                              ),
                            ),
                          );
                        },
                      ),
          ),
        ],
      ),
    );
  }
}
