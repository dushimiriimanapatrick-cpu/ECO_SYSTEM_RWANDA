import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../core/config.dart';

/// Result of a "Test connection" check.
class ConnectionCheck {
  final bool ok;
  final String message;
  const ConnectionCheck(this.ok, this.message);
}

/// Stores the ECOSMART server address chosen in the app.
class ServerSettings {
  static const _key = 'server_url';

  static Future<void> load() async {
    final prefs = await SharedPreferences.getInstance();
    final saved = prefs.getString(_key);
    if (saved != null && saved.isNotEmpty) AppConfig.apiBaseUrl = saved;
  }

  static Future<void> save(String url) async {
    final normalized = normalize(url);
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_key, normalized);
    AppConfig.apiBaseUrl = normalized;
  }

  static Future<void> reset() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_key);
    AppConfig.apiBaseUrl = AppConfig.defaultApiBaseUrl;
  }

  /// "192.168.1.20" → "http://192.168.1.20:8000"; trims spaces and trailing slashes.
  static String normalize(String input) {
    var url = input.trim();
    while (url.endsWith('/')) {
      url = url.substring(0, url.length - 1);
    }
    if (url.isEmpty) return AppConfig.defaultApiBaseUrl;
    if (!url.startsWith('http://') && !url.startsWith('https://')) url = 'http://$url';
    final uri = Uri.tryParse(url);
    if (uri != null && uri.scheme == 'http' && !uri.hasPort) url = '${uri.scheme}://${uri.host}:8000${uri.path}';
    return url;
  }

  /// Calls GET /api/health/ and explains what went wrong in plain language.
  static Future<ConnectionCheck> test(String input) async {
    final base = normalize(input);
    final client = http.Client();
    try {
      final wait = AppConfig.isCloudAddress(base) ? const Duration(seconds: 90) : const Duration(seconds: 8);
      final r = await client.get(Uri.parse('$base/api/health/')).timeout(wait);
      if (r.statusCode == 200 && (jsonDecode(r.body) as Map)['status'] == 'ok') {
        return ConnectionCheck(true, 'Connected to the ECOSMART server at $base.');
      }
      if (r.statusCode == 400) {
        return ConnectionCheck(false, 'The server answered "Bad Request": add this address to DJANGO_ALLOWED_HOSTS '
            '(or run the server with DJANGO_DEBUG=True).');
      }
      return ConnectionCheck(false, 'A server answered at $base but it is not the ECOSMART API (HTTP ${r.statusCode}).');
    } on TimeoutException {
      return ConnectionCheck(false, unreachableHelp(base));
    } on SocketException catch (e) {
      final refused = e.osError?.errorCode == 111 || e.message.toLowerCase().contains('refused');
      return ConnectionCheck(false, refused
          ? 'The computer at $base refused the connection. Start the server with:\npython manage.py runserver 0.0.0.0:8000'
          : unreachableHelp(base));
    } catch (e) {
      final text = e.toString();
      if (kIsWeb) {
        return ConnectionCheck(false, 'No answer from $base (browser).\n'
            '• Start the server: python manage.py runserver 0.0.0.0:8000 (with DJANGO_DEBUG=True)\n'
            '• Use http://127.0.0.1:8000 when the browser runs on the same computer.');
      }
      if (text.contains('Insecure HTTP') || text.contains('Cleartext')) {
        return const ConnectionCheck(false, 'This app build only allows HTTPS. Use a debug build, or build with '
            'ecosmart.allowCleartextHttp=true (android/gradle.properties) for a local HTTP server.');
      }
      return ConnectionCheck(false, 'Could not connect: $text');
    } finally {
      client.close();
    }
  }

  static String unreachableHelp(String base) {
    if (AppConfig.isCloudAddress(base)) {
      return 'No answer from $base.\n'
          '• The server may be waking up (it sleeps after 15 minutes without use and needs up to 1 minute '
          'to start). Wait a moment and try again.\n'
          '• Check that the phone has internet (Wi-Fi or mobile data).\n'
          '• Some Wi-Fi networks block this server: switch to mobile data and try again.';
    }
    final emulatorAddress = base.contains('10.0.2.2');
    return 'No answer from $base.\n'
        '${emulatorAddress ? '• 10.0.2.2 only works on the Android emulator. On a real phone enter your computer\'s Wi-Fi IP, e.g. http://192.168.1.20:8000\n' : ''}'
        '• Phone and computer must be on the same Wi-Fi (some school/office Wi-Fi blocks this; a phone hotspot works).\n'
        '• Start the server with: python manage.py runserver 0.0.0.0:8000\n'
        '• Allow Python through the Windows firewall (Private and Public networks).';
  }
}
