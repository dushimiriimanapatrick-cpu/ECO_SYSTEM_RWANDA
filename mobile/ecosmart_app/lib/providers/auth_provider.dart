import 'package:flutter/foundation.dart';

import '../models/user.dart';
import '../services/api_client.dart';
import '../services/push_service.dart';

enum AuthStatus { unknown, signedOut, signedIn }

class AuthProvider extends ChangeNotifier {
  AuthProvider(this.api, this.push) {
    api.onSessionExpired = () {
      user = null;
      status = AuthStatus.signedOut;
      notifyListeners();
    };
  }

  final ApiClient api;
  final PushService push;
  AuthStatus status = AuthStatus.unknown;
  AppUser? user;

  Future<void> restore() async {
    await api.loadTokens();
    if (!api.hasSession) {
      status = AuthStatus.signedOut;
      notifyListeners();
      return;
    }
    try {
      await refreshProfile();
      status = AuthStatus.signedIn;
      push.registerToken();
    } on ApiException catch (e) {
      // Offline at start-up with a saved session: keep the user signed in only if we
      // previously loaded a profile; otherwise ask to sign in again.
      status = e.isNetwork && user != null ? AuthStatus.signedIn : AuthStatus.signedOut;
      if (!e.isNetwork) await api.clearTokens();
    }
    notifyListeners();
  }

  Future<void> refreshProfile() async {
    user = AppUser.fromJson((await api.get('/api/auth/profile/')) as Map<String, dynamic>);
    notifyListeners();
  }

  Future<void> login(String username, String password) async {
    final data = await api.request('POST', '/api/auth/login/', body: {'username': username.trim(), 'password': password}, auth: false) as Map<String, dynamic>;
    await api.saveTokens(data['access'] as String, data['refresh'] as String);
    user = AppUser.fromJson(data['user'] as Map<String, dynamic>);
    status = AuthStatus.signedIn;
    notifyListeners();
    push.registerToken();
  }

  /// Returns the server response (registration_status APPROVED = household and bins already created).
  Future<Map<String, dynamic>> register(Map<String, dynamic> fields) async {
    final res = await api.request('POST', '/api/auth/register/', body: fields, auth: false);
    return res is Map ? res.cast<String, dynamic>() : <String, dynamic>{};
  }

  Future<void> requestPasswordReset(String email) async {
    await api.request('POST', '/api/auth/password-reset/', body: {'email': email.trim()}, auth: false);
  }

  /// [code] is the 6-digit code from the e-mail.
  Future<void> confirmPasswordReset(String email, String code, String password) async {
    await api.request('POST', '/api/auth/password-reset/confirm/',
        body: {'email': email.trim(), 'code': code.replaceAll(RegExp(r'\D'), ''), 'new_password': password}, auth: false);
  }

  Future<void> changePassword(String current, String next) async {
    await api.post('/api/auth/change-password/', {'current_password': current, 'new_password': next});
    await refreshProfile();
  }

  Future<void> updateProfile(Map<String, dynamic> fields) async {
    user = AppUser.fromJson((await api.patch('/api/auth/profile/', fields)) as Map<String, dynamic>);
    notifyListeners();
  }

  Future<void> logout() async {
    final refresh = api.refreshToken;
    if (refresh != null) {
      try {
        await api.post('/api/auth/logout/', {'refresh': refresh, if (push.token != null) 'fcm_token': push.token});
      } catch (_) {/* best effort: tokens are cleared locally anyway */}
    }
    await api.clearTokens();
    user = null;
    status = AuthStatus.signedOut;
    notifyListeners();
  }
}
