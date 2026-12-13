import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import 'api_client.dart';

/// Firebase Cloud Messaging integration.
///
/// FCM only works after the project owner adds `android/app/google-services.json`
/// (from their own Firebase project) and enables the Google Services Gradle plugin
/// (see docs/deployment.md). Without it, initialisation fails gracefully and the app
/// relies on in-app notifications fetched from the API. No Firebase server
/// credentials are ever stored in the app.
class PushService {
  PushService(this.api);
  final ApiClient api;
  bool available = false;
  String? token;
  void Function(RemoteMessage message)? onForegroundMessage;

  Future<void> init() async {
    try {
      await Firebase.initializeApp();
      final messaging = FirebaseMessaging.instance;
      final settings = await messaging.requestPermission();
      if (settings.authorizationStatus == AuthorizationStatus.denied) return;
      // getToken/onTokenRefresh remain supported in firebase_messaging 17; migrate to register() when upgrading.
      // ignore: deprecated_member_use
      token = await messaging.getToken();
      available = token != null;
      FirebaseMessaging.onMessage.listen((m) => onForegroundMessage?.call(m));
      // ignore: deprecated_member_use
      messaging.onTokenRefresh.listen((t) {
        token = t;
        registerToken();
      });
    } catch (e) {
      available = false;
      debugPrint('FCM not configured: $e');
    }
  }

  Future<void> registerToken() async {
    if (token == null) return;
    try {
      await api.post('/api/notifications/register-device/', {'token': token, 'platform': 'ANDROID'});
    } catch (e) {
      debugPrint('FCM token registration failed: $e');
    }
  }
}
