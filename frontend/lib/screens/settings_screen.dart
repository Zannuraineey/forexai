import 'package:flutter/material.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../models/session_state.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  CurrentSessionState? _currentSession;
  bool _isLoadingSession = false;

  // Notification Preferences matching current engines
  bool _notifyJudasFalseMove = true;
  bool _notifyDailyProfileSignal = true;
  bool _notifySessionAlarms = true;
  bool _notifyRbpAlerts = true;
  bool _notifyNewsEvents = true;

  bool _isDeviceRegistered = false;
  bool _isSendingTestPush = false;

  @override
  void initState() {
    super.initState();
    _loadAllSettingsData();
  }

  Future<void> _loadAllSettingsData() async {
    _loadSessionInfo();
    _silentlySyncDeviceToken();
  }

  Future<void> _silentlySyncDeviceToken() async {
    try {
      final messaging = FirebaseMessaging.instance;
      await messaging.requestPermission(
        alert: true,
        badge: true,
        sound: true,
      );
      final token = await messaging.getToken();
      if (token != null && mounted) {
        await ApiService.registerDevice(
          fcmToken: token,
          platform: 'android',
        );
        if (mounted) {
          setState(() => _isDeviceRegistered = true);
        }
      }
    } catch (e) {
      debugPrint('Device token sync notice: $e');
    }
  }

  Future<void> _loadSessionInfo() async {
    setState(() => _isLoadingSession = true);
    try {
      final sess = await ApiService.getCurrentSession(forceRefresh: true);
      if (mounted) {
        setState(() {
          _currentSession = sess;
          _isLoadingSession = false;
        });
      }
    } catch (_) {
      if (mounted) setState(() => _isLoadingSession = false);
    }
  }

  Future<void> _sendTestPush() async {
    setState(() => _isSendingTestPush = true);
    try {
      final res = await ApiService.testNotificationDispatch();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: AppTheme.surfaceSubtle,
          content: Text(
            res != null
                ? 'Test push alert sent! Check your notification bar.'
                : 'Test alert submitted to backend.',
            style: const TextStyle(color: AppTheme.upGreen),
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: AppTheme.surfaceSubtle,
          content: Text('Test dispatch failed: $e', style: const TextStyle(color: AppTheme.downRed)),
        ),
      );
    } finally {
      if (mounted) setState(() => _isSendingTestPush = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        title: const Text('Settings'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back_ios_new_rounded, size: 18),
          onPressed: () => Navigator.of(context).pop(),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded, size: 20),
            tooltip: 'Reload Settings',
            onPressed: _loadAllSettingsData,
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        children: [
          _buildSectionHeader('1. TRADING SESSIONS (NY CLOCK & LOCAL TIME)'),
          _buildSessionsCard(),
          const SizedBox(height: 18),
          _buildSectionHeader('2. NOTIFICATION PREFERENCES (FCM & TELEGRAM)'),
          _buildNotificationPreferencesCard(),
          const SizedBox(height: 18),
          _buildSectionHeader('3. SERVER & ENGINE CONNECTION'),
          _buildServerCard(),
          const SizedBox(height: 24),
        ],
      ),
    );
  }

  Widget _buildSectionHeader(String title) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Text(
        title,
        style: const TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w700,
          color: AppTheme.textMuted,
          letterSpacing: 1.0,
        ),
      ),
    );
  }

  Widget _buildSessionsCard() {
    final active = _currentSession?.activeSessions ?? [];
    final windows = _currentSession?.sessionWindows ?? {};
    final judasWin = windows['judas_swing'];
    final londonWin = windows['london'];
    final nyWin = windows['new_york'];
    final asiaWin = windows['asia'];

    String subtitleFor(SessionWindowInfo? win, String fallback) {
      if (win == null) return fallback;
      return '${win.userLocalRange} Local (${win.startUtc}–${win.endUtc} UTC)';
    }

    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: _isLoadingSession
          ? const Center(
              child: Padding(
                padding: EdgeInsets.all(8.0),
                child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.textSecondary),
              ),
            )
          : Column(
              children: [
                _buildSessionRow(
                  'Asia Session',
                  subtitleFor(asiaWin, '00:00–07:00 UTC (Accumulation)'),
                  active.contains('asia'),
                ),
                const Divider(height: 16, color: AppTheme.borderSubtle),
                _buildSessionRow(
                  'Judas Swing Window (00:00–05:00 NY)',
                  subtitleFor(judasWin, '00:00–05:00 America/New_York'),
                  _currentSession?.judasSwingWindowActive ?? false,
                ),
                const Divider(height: 16, color: AppTheme.borderSubtle),
                _buildSessionRow(
                  'London Session (03:00–08:00 NY)',
                  subtitleFor(londonWin, '03:00–08:00 America/New_York'),
                  active.contains('london'),
                ),
                const Divider(height: 16, color: AppTheme.borderSubtle),
                _buildSessionRow(
                  'New York Session (07:00–16:00 NY)',
                  subtitleFor(nyWin, '07:00–16:00 America/New_York'),
                  active.contains('new_york'),
                ),
              ],
            ),
    );
  }

  Widget _buildSessionRow(String name, String timeText, bool isActive) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(name, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.textPrimary)),
              const SizedBox(height: 2),
              Text(timeText, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 11, color: AppTheme.textSecondary)),
            ],
          ),
        ),
        const SizedBox(width: 8),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
          decoration: BoxDecoration(
            color: isActive ? AppTheme.upGreen.withValues(alpha: 0.12) : AppTheme.surfaceSubtle,
            borderRadius: BorderRadius.circular(4),
            border: Border.all(color: isActive ? AppTheme.upGreen.withValues(alpha: 0.4) : AppTheme.border),
          ),
          child: Text(
            isActive ? 'ACTIVE' : 'UPCOMING',
            style: TextStyle(
              fontSize: 10,
              fontWeight: FontWeight.w700,
              color: isActive ? AppTheme.upGreen : AppTheme.textMuted,
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildNotificationPreferencesCard() {
    return Container(
      padding: const EdgeInsets.all(14),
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
              const Text('FCM Push Delivery', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.textPrimary)),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: (_isDeviceRegistered ? AppTheme.upGreen : AppTheme.accent).withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(4),
                  border: Border.all(color: (_isDeviceRegistered ? AppTheme.upGreen : AppTheme.accent).withValues(alpha: 0.4)),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.circle, size: 7, color: _isDeviceRegistered ? AppTheme.upGreen : AppTheme.accent),
                    const SizedBox(width: 4),
                    Text(
                      _isDeviceRegistered ? 'CONNECTED' : 'STANDBY',
                      style: TextStyle(
                        fontSize: 10,
                        fontWeight: FontWeight.w700,
                        color: _isDeviceRegistered ? AppTheme.upGreen : AppTheme.accent,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          const Text(
            '24/7 scanners push alerts to your phone and Telegram topics across all active watchlist pairs.',
            style: TextStyle(fontSize: 11, color: AppTheme.textSecondary, height: 1.3),
          ),
          const Divider(height: 18, color: AppTheme.borderSubtle),
          _buildPrefToggle(
            'Judas False Move (Stage 1)',
            'Early alert when 00:00 NY Open or Asia/London H/L sweep forms',
            _notifyJudasFalseMove,
            (v) => setState(() => _notifyJudasFalseMove = v),
          ),
          const Divider(height: 12, color: AppTheme.borderSubtle),
          _buildPrefToggle(
            'Daily Profile & Judas Signal (Stage 2)',
            'BUY/SELL trigger after 15m/5m/1m MSS + FVG/OB retrace',
            _notifyDailyProfileSignal,
            (v) => setState(() => _notifyDailyProfileSignal = v),
          ),
          const Divider(height: 12, color: AppTheme.borderSubtle),
          _buildPrefToggle(
            'Session Open Alarms',
            '00:00 NY Judas · 03:00 NY London · 07:00 NY New York',
            _notifySessionAlarms,
            (v) => setState(() => _notifySessionAlarms = v),
          ),
          const Divider(height: 12, color: AppTheme.borderSubtle),
          _buildPrefToggle(
            'RBP Alerts (WRW · DRD · 4R4)',
            'Key Level Rejected (QM/V/A/RBS/SBR) & Breakout (BO) Formed',
            _notifyRbpAlerts,
            (v) => setState(() => _notifyRbpAlerts = v),
          ),
          const Divider(height: 12, color: AppTheme.borderSubtle),
          _buildPrefToggle(
            'News & CME FedWatch',
            'USD / CAD / AUD Forex Factory events & daily macro briefing',
            _notifyNewsEvents,
            (v) => setState(() => _notifyNewsEvents = v),
          ),
          const SizedBox(height: 14),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton.icon(
              icon: const Icon(Icons.notifications_active_rounded, size: 16, color: AppTheme.upGreen),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppTheme.upGreen.withValues(alpha: 0.12),
                foregroundColor: AppTheme.upGreen,
                side: BorderSide(color: AppTheme.upGreen.withValues(alpha: 0.4)),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(6)),
                padding: const EdgeInsets.symmetric(vertical: 10),
              ),
              onPressed: _isSendingTestPush ? null : _sendTestPush,
              label: Text(
                _isSendingTestPush ? 'Dispatching Test Notification...' : 'Send Test Push Alert',
                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildPrefToggle(String title, String subtitle, bool val, ValueChanged<bool> onChanged) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.textPrimary)),
              const SizedBox(height: 2),
              Text(subtitle, style: const TextStyle(fontSize: 11, color: AppTheme.textMuted)),
            ],
          ),
        ),
        const SizedBox(width: 8),
        Switch(
          value: val,
          activeTrackColor: AppTheme.accent,
          onChanged: onChanged,
        ),
      ],
    );
  }

  Widget _buildServerCard() {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppTheme.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _kvRow('Backend API', ApiService.baseUrl),
          const Divider(height: 14, color: AppTheme.borderSubtle),
          _kvRow('NY Clock', _currentSession?.nyTime ?? 'Syncing...'),
          const Divider(height: 14, color: AppTheme.borderSubtle),
          _kvRow('Primary Session', _currentSession?.primarySession ?? '—'),
        ],
      ),
    );
  }

  Widget _kvRow(String label, String value) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(label, style: const TextStyle(fontSize: 12, color: AppTheme.textSecondary)),
        const SizedBox(width: 12),
        Flexible(
          child: Text(
            value,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(fontSize: 11.5, fontFamily: 'monospace', fontWeight: FontWeight.w600, color: AppTheme.textPrimary),
          ),
        ),
      ],
    );
  }
}
