import 'dart:async';
import 'dart:convert';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';

import 'api_client.dart';

/// One field action recorded while offline (or that failed for network reasons).
class PendingAction {
  final String id; // = client_event_id sent to the server (idempotency key)
  final String method;
  final String path;
  final Map<String, dynamic> body;
  final String label;
  final DateTime createdAt; // original event time
  String state; // PENDING | FAILED
  String? error;

  PendingAction({required this.id, required this.method, required this.path, required this.body, required this.label, required this.createdAt, this.state = 'PENDING', this.error});

  Map<String, dynamic> toJson() => {'id': id, 'method': method, 'path': path, 'body': body, 'label': label, 'created_at': createdAt.toIso8601String(), 'state': state, 'error': error};

  factory PendingAction.fromJson(Map<String, dynamic> j) => PendingAction(
        id: j['id'], method: j['method'], path: j['path'], body: (j['body'] as Map).cast<String, dynamic>(), label: j['label'] ?? '',
        createdAt: DateTime.parse(j['created_at']), state: j['state'] ?? 'PENDING', error: j['error'],
      );
}

/// Stores collection/transfer/pickup actions locally and replays them in order when
/// connectivity returns. Every action carries a client_event_id so the backend
/// ignores duplicates; the original event time is sent (collected_at, transferred_at…)
/// while the server records its own synchronisation time.
class OfflineQueue extends ChangeNotifier {
  OfflineQueue(this.api);

  final ApiClient api;
  static const _key = 'eco_offline_queue_v1';
  final List<PendingAction> _items = [];
  bool _syncing = false;
  bool online = true;
  StreamSubscription? _sub;
  DateTime? lastSync;

  List<PendingAction> get items => List.unmodifiable(_items);
  int get pendingCount => _items.where((a) => a.state == 'PENDING').length;
  int get failedCount => _items.where((a) => a.state == 'FAILED').length;
  bool get syncing => _syncing;

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_key);
    if (raw != null) {
      _items.addAll((jsonDecode(raw) as List).map((e) => PendingAction.fromJson((e as Map).cast<String, dynamic>())));
    }
    final initial = await Connectivity().checkConnectivity();
    online = !initial.contains(ConnectivityResult.none);
    _sub = Connectivity().onConnectivityChanged.listen((results) {
      final wasOnline = online;
      online = !results.contains(ConnectivityResult.none);
      notifyListeners();
      if (online && !wasOnline) sync();
    });
    notifyListeners();
    if (online) unawaited(sync());
  }

  Future<void> _persist() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_key, jsonEncode(_items.map((e) => e.toJson()).toList()));
  }

  static String newEventId() => const Uuid().v4();

  /// Try to send now; on a network failure keep it for later.
  /// Returns the server response, or null when the action was queued.
  Future<dynamic> submit({required String method, required String path, required Map<String, dynamic> body, required String label, String? eventId}) async {
    final id = eventId ?? newEventId();
    final payload = {...body, 'client_event_id': id};
    try {
      final res = await api.request(method, path, body: payload);
      return res;
    } on ApiException catch (e) {
      if (!e.isNetwork) rethrow; // business-rule errors are shown to the user immediately
      _items.add(PendingAction(id: id, method: method, path: path, body: payload, label: label, createdAt: DateTime.now()));
      await _persist();
      notifyListeners();
      return null;
    }
  }

  /// Queue an action without trying first (e.g. accept/start when known to be offline).
  Future<void> enqueue({required String method, required String path, required Map<String, dynamic> body, required String label}) async {
    final id = newEventId();
    _items.add(PendingAction(id: id, method: method, path: path, body: {...body, 'client_event_id': id}, label: label, createdAt: DateTime.now()));
    await _persist();
    notifyListeners();
  }

  Future<void> sync() async {
    if (_syncing || pendingCount == 0) return;
    _syncing = true;
    notifyListeners();
    try {
      for (final a in _items.where((x) => x.state == 'PENDING').toList()) {
        try {
          await api.request(a.method, a.path, body: a.body);
          _items.remove(a);
        } on ApiException catch (e) {
          if (e.isNetwork) break; // still offline – keep order, retry later
          a.state = 'FAILED';
          a.error = e.message;
        }
        await _persist();
      }
      lastSync = DateTime.now();
    } finally {
      _syncing = false;
      notifyListeners();
    }
  }

  Future<void> retry(PendingAction a) async {
    a.state = 'PENDING';
    a.error = null;
    await _persist();
    await sync();
  }

  Future<void> discard(PendingAction a) async {
    _items.remove(a);
    await _persist();
    notifyListeners();
  }

  @override
  void dispose() {
    _sub?.cancel();
    super.dispose();
  }
}
