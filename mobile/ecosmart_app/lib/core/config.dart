import 'package:flutter/foundation.dart' show kIsWeb;

/// App configuration.
///
/// The server address can be changed inside the app (login screen → server icon), so the
/// same APK works on the Android emulator (http://10.0.2.2:8000) and on a real phone on
/// the same Wi-Fi as the computer (http://COMPUTER-LAN-IP:8000). The build-time default:
///   flutter run --dart-define=API_BASE_URL=https://api.ecosmart.rw
class AppConfig {
  static const String _envApiBaseUrl = String.fromEnvironment('API_BASE_URL');

  /// Build-time address, else: browser (flutter run -d chrome/edge) → the Django server on this
  /// computer; Android → the emulator's alias for the host computer.
  static String get defaultApiBaseUrl =>
      _envApiBaseUrl.isNotEmpty ? _envApiBaseUrl : (kIsWeb ? 'http://127.0.0.1:8000' : 'http://10.0.2.2:8000');

  /// Current server address (loaded from settings at start-up, see ServerSettings).
  static String apiBaseUrl = defaultApiBaseUrl;

  /// Time to establish the TCP connection. Kept short so an unreachable address fails fast.
  static const Duration connectTimeout = Duration(seconds: 15);

  /// Time to wait for an answer. A hosted server on a free plan (Render) sleeps after 15 min
  /// without traffic and needs up to ~1 min to wake up, so a cloud address gets a long wait.
  static Duration get requestTimeout => isCloudServer ? const Duration(seconds: 90) : const Duration(seconds: 25);

  /// True for an HTTPS address that is not on the local network (e.g. https://…onrender.com).
  static bool get isCloudServer => isCloudAddress(apiBaseUrl);

  static bool isCloudAddress(String url) {
    final uri = Uri.tryParse(url);
    if (uri == null || uri.scheme != 'https') return false;
    final h = uri.host;
    final local = h == 'localhost' || h == '10.0.2.2' || h.startsWith('127.') || h.startsWith('192.168.') ||
        h.startsWith('10.') || RegExp(r'^172\.(1[6-9]|2\d|3[01])\.').hasMatch(h);
    return !local;
  }
  static const String appName = 'ECO SMART RWANDA';
  static const String tagline = 'Smart waste. Clean Rwanda.';
  static const String supportEmail = 'support@ecosmart.example';
  static const String supportPhone = '+250 700 000 000';
}
