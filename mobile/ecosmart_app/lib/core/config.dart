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
  static const Duration connectTimeout = Duration(seconds: 8);
  static const Duration requestTimeout = Duration(seconds: 25);
  static const String appName = 'ECO SMART RWANDA';
  static const String tagline = 'Smart waste. Clean Rwanda.';
  static const String supportEmail = 'support@ecosmart.example';
  static const String supportPhone = '+250 700 000 000';
}
