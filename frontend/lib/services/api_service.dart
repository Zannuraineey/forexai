import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../models/session_state.dart';
import '../models/candle_model.dart';
import '../models/market_item.dart';
import '../models/market_context_model.dart';
import '../models/news_intelligence.dart';
import '../models/macro_ai_config.dart';
import '../models/rbp_model.dart';
import '../models/daily_profile.dart';

class _CacheEntry {
  final dynamic data;
  final DateTime timestamp;
  _CacheEntry(this.data, this.timestamp);
}

class ApiService {
  static String baseUrl = 'https://forexai.up.railway.app';

  static final List<String> candidateUrls = ['https://forexai.up.railway.app'];

  static final Map<String, Future<dynamic>> _inFlight = {};
  static final Map<String, _CacheEntry> _cache = {};

  static void invalidateCache() {
    _cache.clear();
  }

  static Future<T> _dedupedGet<T>(
    String path,
    T Function(dynamic json) parser, {
    Duration ttl = const Duration(seconds: 20),
    bool forceRefresh = false,
  }) async {
    final now = DateTime.now();
    if (!forceRefresh && _cache.containsKey(path)) {
      final entry = _cache[path]!;
      if (now.difference(entry.timestamp) < ttl) {
        return entry.data as T;
      }
    }

    if (_inFlight.containsKey(path)) {
      return await _inFlight[path] as T;
    }

    final future = () async {
      try {
        final res = await _get(path);
        if (res.statusCode == 200) {
          final parsed = parser(jsonDecode(res.body));
          _cache[path] = _CacheEntry(parsed, DateTime.now());
          return parsed;
        }
        throw Exception('Request failed [$path]: ${res.statusCode}');
      } finally {
        _inFlight.remove(path);
      }
    }();

    _inFlight[path] = future;
    return await future;
  }

  /// Internal resilient GET wrapper
  static Future<http.Response> _get(
    String path, {
    Duration timeout = const Duration(seconds: 15),
  }) async {
    try {
      final res = await http.get(Uri.parse('$baseUrl$path')).timeout(timeout);
      return res;
    } catch (_) {
      for (final candidate in candidateUrls) {
        if (candidate == baseUrl) continue;
        try {
          final res = await http
              .get(Uri.parse('$candidate$path'))
              .timeout(const Duration(seconds: 4));
          if (res.statusCode == 200 || res.statusCode == 404) {
            baseUrl = candidate;
            return res;
          }
        } catch (_) {}
      }
      rethrow;
    }
  }

  /// Internal resilient POST wrapper
  static Future<http.Response> _post(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration timeout = const Duration(seconds: 20),
  }) async {
    try {
      final res = await http
          .post(Uri.parse('$baseUrl$path'), headers: headers, body: body)
          .timeout(timeout);
      return res;
    } catch (_) {
      for (final candidate in candidateUrls) {
        if (candidate == baseUrl) continue;
        try {
          final res = await http
              .post(Uri.parse('$candidate$path'), headers: headers, body: body)
              .timeout(const Duration(seconds: 5));
          baseUrl = candidate;
          return res;
        } catch (_) {}
      }
      rethrow;
    }
  }



  // ─── 1. Session ───────────────────────────────────────────────────────────
  static Future<CurrentSessionState> getCurrentSession({
    bool forceRefresh = false,
  }) async {
    try {
      return await _dedupedGet<CurrentSessionState>(
        '/api/v1/sessions/current',
        (json) => CurrentSessionState.fromJson(json),
        ttl: const Duration(seconds: 30),
        forceRefresh: forceRefresh,
      );
    } catch (_) {
      return CurrentSessionState.now();
    }
  }

  // ─── 2. Notifications ─────────────────────────────────────────────────────
  static Future<void> registerDevice({
    required String fcmToken,
    required String platform,
  }) async {
    final response = await _post(
      '/api/v1/devices/register',
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'fcm_token': fcmToken,
        'device_platform': platform,
        'user_id': 1,
      }),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to register device: ${response.statusCode}');
    }
  }

  static Future<List<dynamic>> getNotifications() async {
    final response = await _get('/api/v1/notifications');
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as List<dynamic>;
    }
    throw Exception('Failed to get notifications');
  }

  static Future<Map<String, dynamic>?> testNotificationDispatch({
    String symbol = 'XAUUSD',
    String timeframe = '15m',
  }) async {
    final response = await _post(
      '/api/v1/notifications/test-dispatch?symbol=$symbol&timeframe=$timeframe',
    );
    if (response.statusCode == 200) {
      if (response.body.isNotEmpty && response.body != 'null') {
        return jsonDecode(response.body);
      }
      return null;
    }
    throw Exception('Failed to dispatch test notification: ${response.statusCode}');
  }

  // ─── 3. Instrument Catalog & Watchlist ────────────────────────────────────
  static Future<Map<String, dynamic>> getInstrumentCatalog([
    String? category,
  ]) async {
    var url = '/api/v1/instruments/catalog';
    if (category != null) url += '?category=$category';
    final response = await _get(url);
    if (response.statusCode == 200) {
      return jsonDecode(response.body);
    }
    throw Exception('Failed to fetch instrument catalog: ${response.statusCode}');
  }

  static Future<Map<String, dynamic>> toggleInstrument(String symbol) async {
    final response = await _post('/api/v1/instruments/$symbol/toggle');
    if (response.statusCode == 200) {
      invalidateCache();
      return jsonDecode(response.body);
    }
    throw Exception('Failed to toggle instrument: ${response.statusCode}');
  }

  static Future<List<String>> getActiveSymbols({
    bool forceRefresh = false,
  }) async {
    try {
      return await _dedupedGet<List<String>>(
        '/api/v1/instruments?active_only=true',
        (json) => (json as List<dynamic>).map((e) => e['symbol'].toString()).toList(),
        ttl: const Duration(seconds: 30),
        forceRefresh: forceRefresh,
      );
    } catch (_) {
      // Default watchlist fallback
      return ['XAUUSD', 'XAGUSD'];
    }
  }

  // ─── 4. Candles & Watchlist ───────────────────────────────────────────────
  static Future<List<MarketItem>> getWatchlistSummary({
    bool forceRefresh = false,
  }) async {
    return _dedupedGet<List<MarketItem>>(
      '/api/v1/candles/summary/watchlist',
      (json) => (json as List<dynamic>).map((e) => MarketItem.fromJson(e)).toList(),
      ttl: const Duration(seconds: 2),
      forceRefresh: forceRefresh,
    );
  }

  static Future<List<CandleModel>> getCandles(
    String symbol,
    String timeframe, {
    int limit = 60,
  }) async {
    final response = await _get(
      '/api/v1/candles/$symbol?timeframe=$timeframe&limit=$limit',
    );
    if (response.statusCode == 200) {
      final list = jsonDecode(response.body) as List<dynamic>;
      return list.map((e) => CandleModel.fromJson(e)).toList();
    }
    throw Exception('Failed to fetch candles: ${response.statusCode}');
  }

  static Future<MarketContextData> getMarketContext(
    String symbol, {
    String timeframe = '15m',
    bool forceRefresh = false,
  }) async {
    return _dedupedGet<MarketContextData>(
      '/api/v1/context/$symbol?timeframe=$timeframe',
      (json) => MarketContextData.fromJson(json),
      ttl: const Duration(seconds: 20),
      forceRefresh: forceRefresh,
    );
  }

  // ─── 5. Daily Session Profiles (Asia / London / New York) ─────────────────
  static Future<DailyProfile> getDailyProfile(
    String symbol, {
    String timeframe = '15m',
    bool forceRefresh = false,
  }) async {
    return _dedupedGet<DailyProfile>(
      '/api/v1/profiles/daily/${symbol.toUpperCase()}?timeframe=$timeframe',
      (json) => DailyProfile.fromJson(json as Map<String, dynamic>),
      ttl: const Duration(seconds: 15),
      forceRefresh: forceRefresh,
    );
  }

  static Future<List<DailyProfile>> getWatchlistDailyProfiles({
    String timeframe = '15m',
    bool forceRefresh = false,
  }) async {
    return _dedupedGet<List<DailyProfile>>(
      '/api/v1/profiles/daily?timeframe=$timeframe',
      (json) => (json as List<dynamic>)
          .map((e) => DailyProfile.fromJson(e as Map<String, dynamic>))
          .toList(),
      ttl: const Duration(seconds: 15),
      forceRefresh: forceRefresh,
    );
  }

  // ─── 6. News Intelligence & DXY ───────────────────────────────────────────
  static Future<List<EconomicEventModel>> getEconomicEvents({
    String? currency,
    String? impact,
    bool forceRefresh = false,
  }) async {
    final queryParams = <String>[];
    if (currency != null && currency.isNotEmpty && currency != 'ALL') {
      queryParams.add('currency=$currency');
    }
    if (impact != null && impact.isNotEmpty && impact != 'ALL') {
      queryParams.add('impact=$impact');
    }
    if (forceRefresh) {
      queryParams.add('force_refresh=true');
    }

    final path = queryParams.isEmpty
        ? '/api/v1/news/events'
        : '/api/v1/news/events?${queryParams.join('&')}';

    final response = await _get(path, timeout: const Duration(seconds: 30));
    if (response.statusCode == 200) {
      final list = jsonDecode(response.body) as List<dynamic>;
      return list.map((e) => EconomicEventModel.fromJson(e)).toList();
    }
    throw Exception('Failed to fetch economic events: ${response.statusCode}');
  }

  static Future<List<BreakingNewsItemModel>> getBreakingNews({
    String? currency,
    bool forceRefresh = false,
  }) async {
    final queryParams = <String>[];
    if (currency != null && currency.isNotEmpty && currency != 'ALL') {
      queryParams.add('currency=$currency');
    }
    if (forceRefresh) {
      queryParams.add('force_refresh=true');
    }

    final path = queryParams.isEmpty
        ? '/api/v1/news/breaking'
        : '/api/v1/news/breaking?${queryParams.join('&')}';

    final response = await _get(path, timeout: const Duration(seconds: 30));
    if (response.statusCode == 200) {
      final list = jsonDecode(response.body) as List<dynamic>;
      return list.map((e) => BreakingNewsItemModel.fromJson(e)).toList();
    }
    throw Exception('Failed to fetch breaking news: ${response.statusCode}');
  }

  static Future<Map<String, dynamic>> getFedWatchData({String? eventId, bool forceRefresh = false}) async {
    var path = '/api/v1/news/fedwatch';
    if (eventId != null && eventId.isNotEmpty) {
      path += '?event_id=${Uri.encodeComponent(eventId)}';
    }
    return _dedupedGet<Map<String, dynamic>>(
      path,
      (json) => json as Map<String, dynamic>,
      ttl: const Duration(seconds: 30),
      forceRefresh: forceRefresh,
    );
  }

  static Future<DXYMetricsModel> getDxyMetrics() async {
    final response = await _get('/api/v1/news/dxy');
    if (response.statusCode == 200) {
      return DXYMetricsModel.fromJson(jsonDecode(response.body));
    }
    throw Exception('Failed to fetch DXY metrics: ${response.statusCode}');
  }

  static Future<NewsIntelligenceReportModel> getNewsIntelligence({
    String? eventId,
    bool forceRefresh = false,
  }) async {
    var path = '/api/v1/news/intelligence';
    if (eventId != null && eventId.isNotEmpty) {
      path += '?event_id=$eventId';
    }
    return _dedupedGet<NewsIntelligenceReportModel>(
      path,
      (json) => NewsIntelligenceReportModel.fromJson(json),
      ttl: const Duration(seconds: 30),
      forceRefresh: forceRefresh,
    );
  }

  static Future<NewsIntelligenceReportModel> evaluateNewsIntelligence({
    String? eventId,
    List<String>? userPairs,
    String? customNotes,
    String? customQuery,
    String? customApiKey,
    String? aiModel,
  }) async {
    final bodyMap = <String, dynamic>{
      'user_pairs': userPairs ?? ['XAUUSD', 'XAGUSD'],
    };
    if (eventId != null) bodyMap['event_id'] = eventId;
    if (customNotes != null) bodyMap['custom_notes'] = customNotes;
    if (customQuery != null) bodyMap['custom_query'] = customQuery;
    if (customApiKey != null) bodyMap['custom_api_key'] = customApiKey;
    if (aiModel != null) bodyMap['ai_model'] = aiModel;

    final response = await _post(
      '/api/v1/news/intelligence/evaluate',
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(bodyMap),
    );
    if (response.statusCode == 200) {
      return NewsIntelligenceReportModel.fromJson(jsonDecode(response.body));
    }
    throw Exception('Failed to evaluate news intelligence: ${response.statusCode}');
  }

  static Future<AIQueryResponseModel> askAiMacroAnalyst({
    required String query,
    List<String>? userPairs,
    String? customApiKey,
    String? aiModel,
  }) async {
    final bodyMap = <String, dynamic>{
      'query': query,
      'user_pairs': userPairs ?? ['XAUUSD', 'XAGUSD'],
    };
    if (customApiKey != null) bodyMap['custom_api_key'] = customApiKey;
    if (aiModel != null) bodyMap['ai_model'] = aiModel;

    final response = await _post(
      '/api/v1/news/intelligence/query',
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(bodyMap),
    );
    if (response.statusCode == 200) {
      return AIQueryResponseModel.fromJson(jsonDecode(response.body));
    }
    throw Exception('Failed to query AI macro analyst: ${response.statusCode}');
  }

  // ─── 7. AI Macro Reasoning Provider Configuration (Settings) ─────────────
  static Future<List<SupportedProvider>> getMacroAiProviders() async {
    final response = await _get('/api/v1/macro-ai/providers');
    if (response.statusCode == 200) {
      final list = jsonDecode(response.body) as List<dynamic>;
      return list.map((e) => SupportedProvider.fromJson(e as Map<String, dynamic>)).toList();
    }
    throw Exception('Failed to fetch AI providers: ${response.statusCode}');
  }

  static String userToken = 'user_default';

  static Future<MacroAiConfigSafe> getMacroAiConfig() async {
    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/macro-ai/config'),
      headers: {
        'Authorization': 'Bearer $userToken',
        'Accept': 'application/json',
      },
    );
    if (response.statusCode == 200) {
      return MacroAiConfigSafe.fromJson(jsonDecode(response.body));
    }
    throw Exception('Failed to fetch AI configuration: ${response.statusCode}');
  }

  static Future<MacroAiConfigSafe> saveMacroAiConfig({
    required String provider,
    required String model,
    required bool isEnabled,
    String? apiKey,
    String? apiBaseUrl,
  }) async {
    final body = <String, dynamic>{
      'provider': provider,
      'model': model,
      'is_enabled': isEnabled,
    };
    if (apiKey != null && apiKey.isNotEmpty) {
      body['api_key'] = apiKey;
    }
    if (apiBaseUrl != null && apiBaseUrl.isNotEmpty) {
      body['api_base_url'] = apiBaseUrl;
    }

    final response = await http.post(
      Uri.parse('$baseUrl/api/v1/macro-ai/config'),
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $userToken',
      },
      body: jsonEncode(body),
    );
    if (response.statusCode == 200) {
      return MacroAiConfigSafe.fromJson(jsonDecode(response.body));
    }
    throw Exception('Failed to save AI configuration: ${response.statusCode}');
  }

  static Future<MacroAiTestResult> testMacroAiConnection({
    String? provider,
    String? model,
    String? apiKey,
    String? apiBaseUrl,
  }) async {
    final body = <String, dynamic>{};
    if (provider != null) body['provider'] = provider;
    if (model != null) body['model'] = model;
    if (apiKey != null && apiKey.isNotEmpty) body['api_key'] = apiKey;
    if (apiBaseUrl != null && apiBaseUrl.isNotEmpty) body['api_base_url'] = apiBaseUrl;

    final response = await http.post(
      Uri.parse('$baseUrl/api/v1/macro-ai/test'),
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $userToken',
      },
      body: jsonEncode(body),
    );
    if (response.statusCode == 200) {
      return MacroAiTestResult.fromJson(jsonDecode(response.body));
    }
    throw Exception('Failed to test AI provider connection: ${response.statusCode}');
  }

  static Future<void> removeMacroAiCredentials() async {
    final response = await http.delete(
      Uri.parse('$baseUrl/api/v1/macro-ai/credentials'),
      headers: {
        'Authorization': 'Bearer $userToken',
      },
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to remove AI credentials: ${response.statusCode}');
    }
  }

  // ─── 7. RBP (Rejected Breakout & Pullback) ───────────────────────────────
  static Future<Map<String, dynamic>> getRbpCatalog([String? category]) async {
    var url = '/api/v1/rbp/catalog';
    if (category != null) url += '?category=$category';
    final response = await _get(url);
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception('Failed to fetch RBP catalog: ${response.statusCode}');
  }

  static Future<Map<String, dynamic>> toggleRbpInstrument(String symbol) async {
    final response = await _post('/api/v1/rbp/instruments/${symbol.toUpperCase()}/toggle');
    if (response.statusCode == 200) {
      invalidateCache();
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception('Failed to toggle RBP instrument: ${response.statusCode}');
  }

  static Future<List<String>> getRbpActiveSymbols({bool forceRefresh = false}) async {
    try {
      return await _dedupedGet<List<String>>(
        '/api/v1/rbp/instruments',
        (json) => (json as List<dynamic>).map((e) => e['symbol'].toString()).toList(),
        ttl: const Duration(seconds: 20),
        forceRefresh: forceRefresh,
      );
    } catch (_) {
      return ['XAUUSD', 'XAGUSD'];
    }
  }

  static Future<RBPAnalysisResponse> getRbpAnalysis(String symbol) async {
    return _dedupedGet<RBPAnalysisResponse>(
      '/api/v1/rbp/${symbol.toUpperCase()}',
      (json) => RBPAnalysisResponse.fromJson(json as Map<String, dynamic>),
      ttl: const Duration(seconds: 15),
    );
  }

  static Future<List<RBPAnalysisResponse>> getRbpWatchlist() async {
    return _dedupedGet<List<RBPAnalysisResponse>>(
      '/api/v1/rbp',
      (json) => (json as List<dynamic>)
          .map((e) => RBPAnalysisResponse.fromJson(e as Map<String, dynamic>))
          .toList(),
      ttl: const Duration(seconds: 15),
    );
  }
}
