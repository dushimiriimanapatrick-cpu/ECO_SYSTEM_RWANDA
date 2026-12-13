import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';

import '../core/config.dart';
import 'server_settings.dart';

/// Error returned by the backend (validation / business rule) or the network.
class ApiException implements Exception {
  final int status; // 0 = network
  final String message;
  final Map<String, dynamic>? fields;
  ApiException(this.status, this.message, [this.fields]);

  bool get isNetwork => status == 0;
  bool get isAuth => status == 401;

  @override
  String toString() => message;

  static ApiException fromResponse(http.Response r) {
    String msg = 'Request failed (${r.statusCode}).';
    Map<String, dynamic>? fields;
    try {
      final body = jsonDecode(utf8.decode(r.bodyBytes));
      if (body is Map<String, dynamic>) {
        fields = body;
        if (body['detail'] != null) {
          msg = body['detail'].toString();
        } else {
          fields = body;
          msg = body.entries.map((e) => '${e.key == 'non_field_errors' ? '' : '${e.key}: '}${e.value is List ? (e.value as List).join(' ') : e.value}').join('\n');
        }
      } else if (body is List) {
        msg = body.join(' ');
      }
    } catch (_) {}
    return ApiException(r.statusCode, msg, fields);
  }
}

/// JSON REST client: attaches the JWT access token and refreshes it transparently.
/// Tokens are kept in encrypted secure storage, never in plain preferences.
class ApiClient {
  ApiClient({http.Client? client, FlutterSecureStorage? storage})
      : _http = client ?? _defaultClient(),
        _storage = storage ?? const FlutterSecureStorage();

  final http.Client _http;
  final FlutterSecureStorage _storage;
  String? _access;
  String? _refresh;
  Future<bool>? _refreshing;
  void Function()? onSessionExpired;

  static const _kAccess = 'eco_access';
  static const _kRefresh = 'eco_refresh';

  Future<void> loadTokens() async {
    _access = await _storage.read(key: _kAccess);
    _refresh = await _storage.read(key: _kRefresh);
  }

  bool get hasSession => _refresh != null;
  String? get refreshToken => _refresh;

  Future<void> saveTokens(String access, String refresh) async {
    _access = access;
    _refresh = refresh;
    await _storage.write(key: _kAccess, value: access);
    await _storage.write(key: _kRefresh, value: refresh);
  }

  Future<void> clearTokens() async {
    _access = null;
    _refresh = null;
    await _storage.delete(key: _kAccess);
    await _storage.delete(key: _kRefresh);
  }

  Uri _uri(String path, [Map<String, dynamic>? query]) {
    final q = <String, String>{};
    query?.forEach((k, v) {
      if (v != null && v.toString().isNotEmpty) q[k] = v.toString();
    });
    return Uri.parse('${AppConfig.apiBaseUrl}$path').replace(queryParameters: q.isEmpty ? null : q);
  }

  Map<String, String> _headers(bool auth) => {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        if (auth && _access != null) 'Authorization': 'Bearer $_access',
      };

  Future<bool> _doRefresh() async {
    if (_refresh == null) return false;
    try {
      final r = await _http
          .post(_uri('/api/auth/refresh/'), headers: _headers(false), body: jsonEncode({'refresh': _refresh}))
          .timeout(AppConfig.requestTimeout);
      if (r.statusCode == 200) {
        final body = jsonDecode(r.body) as Map<String, dynamic>;
        await saveTokens(body['access'] as String, (body['refresh'] ?? _refresh) as String);
        return true;
      }
    } on SocketException {
      return false;
    } on TimeoutException {
      return false;
    }
    await clearTokens();
    onSessionExpired?.call();
    return false;
  }

  Future<dynamic> request(String method, String path, {Object? body, Map<String, dynamic>? query, bool auth = true, bool retry = true}) async {
    http.Response r;
    try {
      final req = http.Request(method, _uri(path, query))..headers.addAll(_headers(auth));
      if (body != null) req.body = jsonEncode(body);
      r = await http.Response.fromStream(await _http.send(req).timeout(AppConfig.requestTimeout));
    } on SocketException catch (e) {
      throw ApiException(0, _networkHelp(e.message));
    } on TimeoutException {
      throw ApiException(0, _networkHelp('timeout'));
    } on http.ClientException catch (e) {
      throw ApiException(0, _networkHelp(e.message));
    } on StateError catch (e) {
      // dart:io refuses plain HTTP when the Android build only allows HTTPS.
      throw ApiException(0, 'This app build only allows HTTPS connections (${e.message}). '
          'Use a debug build or set ecosmart.allowCleartextHttp=true in android/gradle.properties.');
    }
    if (r.statusCode == 401 && auth && retry) {
      _refreshing ??= _doRefresh().whenComplete(() => _refreshing = null);
      if (await _refreshing!) return request(method, path, body: body, query: query, auth: auth, retry: false);
    }
    if (r.statusCode >= 200 && r.statusCode < 300) {
      if (r.bodyBytes.isEmpty) return null;
      return jsonDecode(utf8.decode(r.bodyBytes));
    }
    throw ApiException.fromResponse(r);
  }

  /// Mobile/desktop: dart:io client with a short connect timeout. Web: the browser client
  /// (dart:io HttpClient does not exist in the browser).
  static http.Client _defaultClient() =>
      kIsWeb ? http.Client() : IOClient(HttpClient()..connectionTimeout = AppConfig.connectTimeout);

  static String _networkHelp(String detail) {
    final d = detail.toLowerCase();
    if (kIsWeb) {
      return 'Cannot reach the ECOSMART server at ${AppConfig.apiBaseUrl}.\n'
          '• Start it on this computer: python manage.py runserver 0.0.0.0:8000\n'
          '• The server must run with DJANGO_DEBUG=True (it then allows the browser app to call it).\n'
          'Tap the server icon on the sign-in screen to change the address.';
    }
    if (d.contains('refused') && !AppConfig.isCloudServer) {
      return 'The ECOSMART server at ${AppConfig.apiBaseUrl} refused the connection. '
          'Start it with: python manage.py runserver 0.0.0.0:8000';
    }
    if (d.contains('failed host lookup') || d.contains('network is unreachable')) {
      return 'No network connection. Check Wi-Fi or mobile data and try again.';
    }
    return 'Cannot reach the ECOSMART server.\n${ServerSettings.unreachableHelp(AppConfig.apiBaseUrl)}\n'
        'Tap the server icon on the sign-in screen to change the address.';
  }

  Future<dynamic> get(String path, {Map<String, dynamic>? query}) => request('GET', path, query: query);
  Future<dynamic> post(String path, [Object? body]) => request('POST', path, body: body ?? {});
  Future<dynamic> patch(String path, Object body) => request('PATCH', path, body: body);

  /// Returns the `results` list for paginated endpoints, or the list itself.
  Future<List<Map<String, dynamic>>> list(String path, {Map<String, dynamic>? query}) async {
    final data = await get(path, query: query);
    final items = data is Map<String, dynamic> ? (data['results'] as List? ?? []) : (data as List? ?? []);
    return items.cast<Map<String, dynamic>>();
  }
}
