import 'dart:convert';
import 'dart:io';

import 'package:ecosmart_app/core/formatters.dart';
import 'package:ecosmart_app/models/billing.dart';
import 'package:ecosmart_app/models/bin.dart';
import 'package:ecosmart_app/models/collection.dart';
import 'package:ecosmart_app/models/user.dart';
import 'package:ecosmart_app/providers/auth_provider.dart';
import 'package:ecosmart_app/providers/billing_provider.dart';
import 'package:ecosmart_app/screens/common/home_shell.dart';
import 'package:ecosmart_app/screens/common/login_screen.dart';
import 'package:ecosmart_app/screens/common/splash_screen.dart';
import 'package:ecosmart_app/services/api_client.dart';
import 'package:ecosmart_app/services/offline_queue.dart';
import 'package:ecosmart_app/services/push_service.dart';
import 'package:ecosmart_app/services/repository.dart';
import 'package:ecosmart_app/services/server_settings.dart';
import 'package:ecosmart_app/widgets/common.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// In-memory replacement for the platform secure storage.
class MemoryStorage extends FlutterSecureStorage {
  MemoryStorage();
  final Map<String, String> data = {};

  @override
  Future<String?> read({required String key, AppleOptions? iOptions, AndroidOptions? aOptions, LinuxOptions? lOptions,
          WebOptions? webOptions, AppleOptions? mOptions, WindowsOptions? wOptions}) async => data[key];

  @override
  Future<void> write({required String key, required String? value, AppleOptions? iOptions, AndroidOptions? aOptions, LinuxOptions? lOptions,
      WebOptions? webOptions, AppleOptions? mOptions, WindowsOptions? wOptions}) async {
    if (value == null) {
      data.remove(key);
    } else {
      data[key] = value;
    }
  }

  @override
  Future<void> delete({required String key, AppleOptions? iOptions, AndroidOptions? aOptions, LinuxOptions? lOptions,
      WebOptions? webOptions, AppleOptions? mOptions, WindowsOptions? wOptions}) async => data.remove(key);
}

Map<String, dynamic> userJson(String role) => {
      'id': 7, 'username': 'u7', 'full_name': 'Test User', 'email': '', 'phone_number': '', 'role': role, 'must_change_password': false,
      'profile': {'location_sharing_enabled': false, 'receive_push_notifications': true},
      'zones': [{'id': 1, 'code': 'ZONE-000001', 'name': 'Kimironko A'}], 'households': [], 'vehicle': null,
    };

http.Response json(Object body, [int status = 200]) => http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json'});

final overdueBilling = <String, dynamic>{
  'linked': true, 'alert': 'overdue', 'alert_title': 'Payment overdue', 'alert_message': 'Unpaid: October 2026.',
  'monthly_fee': '3000.00', 'outstanding_amount': '3000.00', 'total_paid': '6000.00', 'grace_days': 5,
  'zone': {'id': 1, 'name': 'Kimironko Zone A'}, 'household': {'id': 1, 'code': 'HH-000001', 'name': 'Uwase household'},
  'open_bills': [
    {'id': 4, 'code': 'BILL-000004', 'period': '2026-10-01', 'period_label': 'October 2026', 'amount': '3000.00', 'amount_paid': '0.00',
     'balance': '3000.00', 'status': 'OVERDUE', 'alert_level': 'overdue', 'due_date': '2026-10-31', 'grace_until': '2026-11-05',
     'zone_name': 'Kimironko Zone A', 'payments': []},
  ],
  'current_bill': null,
};

/// A fake backend answering the endpoints the screens call.
MockClient fakeBackend({Map<String, dynamic>? billing}) => MockClient((req) async {
      final p = req.url.path;
      if (p.endsWith('/unread-count/')) return json({'unread': 3});
      if (p == '/api/billing/summary/') return json(billing ?? {'linked': true, 'alert': 'none', 'open_bills': [], 'monthly_fee': '3000.00'});
      if (p == '/api/dashboard/summary/') return json({'role': 'WASTE_COLLECTOR', 'tasks': [], 'completed_today': 2, 'main_bins': [], 'zones': []});
      return json({'count': 0, 'results': []});
    });

void main() {
  group('models', () {
    test('user role parsing and permissions', () {
      final u = AppUser.fromJson(userJson('ZONE_MANAGER'));
      expect(u.role, UserRole.zoneManager);
      expect(u.isSupervisor, isTrue);
      expect(u.isMonitor, isFalse);
      expect(u.zones.single.code, 'ZONE-000001');
      expect(roleFrom('SOMETHING'), UserRole.unknown);
    });

    test('bin parsing keeps fill level and weight utilisation separate', () {
      final b = Bin.fromJson({
        'id': 1, 'code': 'BIN-000001', 'category': 'HOUSEHOLD', 'waste_type': 'PERISHABLE', 'zone': 1,
        'fill_level_percent': '85.00', 'weight_utilization_percent': '40.00', 'current_weight_kg': '16.00', 'max_weight_kg': '40.00',
        'height_cm': '60.0', 'status': 'ALMOST_FULL', 'color_state': 'orange', 'ledger_weight_kg': '0',
      });
      expect(b.fillPercent, 85);
      expect(b.weightUtilization, 40);
      expect(b.isPerishable, isTrue);
      expect(b.wasteLabel, 'Perishable');
    });

    test('collection request open states', () {
      final r = CollectionRequest.fromJson({'id': 2, 'code': 'CR-000002', 'status': 'ON_THE_WAY', 'waste_type': 'NON_PERISHABLE'});
      expect(r.isOpen, isTrue);
      expect(CollectionRequest.fromJson({'id': 3, 'status': 'COMPLETED'}).isOpen, isFalse);
    });
  });

  group('offline queue', () {
    setUp(() => SharedPreferences.setMockInitialValues({}));

    test('queues on network failure and replays once with the same client_event_id', () async {
      var online = false;
      final sent = <Map<String, dynamic>>[];
      final client = MockClient((req) async {
        if (!online) throw const SocketException('offline');
        sent.add(jsonDecode(req.body) as Map<String, dynamic>);
        return json({'status': 'COLLECTED'});
      });
      final queue = OfflineQueue(ApiClient(client: client, storage: MemoryStorage()));
      final res = await queue.submit(method: 'POST', path: '/api/collections/requests/5/collect/', body: {'weight_kg': '12.00'}, label: 'Collected CR-5');
      expect(res, isNull); // saved offline
      expect(queue.pendingCount, 1);
      final eventId = queue.items.single.id;

      online = true;
      await queue.sync();
      expect(queue.pendingCount, 0);
      expect(sent.single['client_event_id'], eventId);
      expect(sent.single['weight_kg'], '12.00');
    });

    test('business-rule errors are not queued', () async {
      final client = MockClient((req) async => json({'detail': 'Not your task', 'code': 'forbidden'}, 403));
      final queue = OfflineQueue(ApiClient(client: client, storage: MemoryStorage()));
      expect(() => queue.submit(method: 'POST', path: '/x/', body: {}, label: 'x'), throwsA(isA<ApiException>()));
      await Future<void>.delayed(Duration.zero);
      expect(queue.pendingCount, 0);
    });

    test('failed replay is kept for review instead of being dropped', () async {
      var attempt = 0;
      final client = MockClient((req) async {
        attempt++;
        if (attempt == 1) throw const SocketException('offline');
        return json({'detail': 'Request was cancelled'}, 409);
      });
      final queue = OfflineQueue(ApiClient(client: client, storage: MemoryStorage()));
      await queue.submit(method: 'POST', path: '/y/', body: {}, label: 'y');
      await queue.sync();
      expect(queue.failedCount, 1);
      expect(queue.items.single.error, 'Request was cancelled');
    });
  });

  group('api client', () {
    test('refreshes an expired access token and retries', () async {
      final storage = MemoryStorage();
      var calls = 0;
      final client = MockClient((req) async {
        calls++;
        if (req.url.path == '/api/auth/refresh/') return json({'access': 'new-access', 'refresh': 'new-refresh'});
        if (req.headers['Authorization'] == 'Bearer new-access') return json({'ok': true});
        return json({'detail': 'Token expired'}, 401);
      });
      final api = ApiClient(client: client, storage: storage);
      await api.saveTokens('old-access', 'old-refresh');
      final res = await api.get('/api/bins/');
      expect(res, {'ok': true});
      expect(calls, 3);
      expect(storage.data['eco_refresh'], 'new-refresh');
    });

    test('field validation errors are readable', () {
      final e = ApiException.fromResponse(http.Response(jsonEncode({'weight_kg': ['Must be positive.']}), 400));
      expect(e.message, contains('weight_kg: Must be positive.'));
      expect(e.fields, isNotNull);
    });
  });

  group('widgets', () {
    testWidgets('fill gauge and status chip', (tester) async {
      await tester.pumpWidget(const MaterialApp(home: Scaffold(body: Column(children: [FillGauge(percent: 85), StatusChip('ALMOST_FULL')]))));
      expect(find.text('85%'), findsOneWidget);
      expect(find.text('Almost full'), findsOneWidget);
    });

    Widget app(Widget home, ApiClient api, {AppUser? user}) {
      final queue = OfflineQueue(api);
      final push = PushService(api);
      final auth = AuthProvider(api, push);
      if (user != null) {
        auth.user = user;
        auth.status = AuthStatus.signedIn;
      }
      return MultiProvider(
        providers: [
          Provider.value(value: api),
          Provider.value(value: push),
          ChangeNotifierProvider.value(value: queue),
          Provider(create: (_) => Repository(api, queue)),
          ChangeNotifierProvider.value(value: auth),
          ChangeNotifierProvider(create: (c) => BillingState(c.read<Repository>())),
        ],
        child: MaterialApp(home: home),
      );
    }

    testWidgets('app opens on the logo, then goes straight to sign-in (no extra step)', (tester) async {
      await tester.pumpWidget(app(const SplashScreen(), ApiClient(client: fakeBackend(), storage: MemoryStorage())));
      expect(find.byType(EcoLogo), findsOneWidget); // splash logo
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.text('Welcome back'), findsOneWidget);
      expect(find.text('Sign in'), findsOneWidget);
      expect(find.text('Get started'), findsNothing);
    });

    testWidgets('login form validates required fields', (tester) async {
      await tester.pumpWidget(app(const LoginScreen(), ApiClient(client: fakeBackend(), storage: MemoryStorage())));
      await tester.tap(find.text('Sign in'));
      await tester.pump();
      expect(find.text('Enter your username'), findsOneWidget);
      expect(find.text('Enter your password'), findsOneWidget);
    });

    testWidgets('collector gets collector navigation only', (tester) async {
      SharedPreferences.setMockInitialValues({});
      final api = ApiClient(client: fakeBackend(), storage: MemoryStorage());
      await tester.pumpWidget(app(const HomeShell(), api, user: AppUser.fromJson(userJson('WASTE_COLLECTOR'))));
      await tester.pump(const Duration(milliseconds: 100));
      final nav = find.byType(NavigationBar);
      expect(find.descendant(of: nav, matching: find.text('Tasks')), findsOneWidget);
      expect(find.descendant(of: nav, matching: find.text('Map')), findsOneWidget);
      expect(find.descendant(of: nav, matching: find.text('Main bins')), findsOneWidget);
      expect(find.descendant(of: nav, matching: find.text('Payments')), findsNothing);
      expect(find.descendant(of: nav, matching: find.text('Households')), findsNothing);
      expect(find.descendant(of: nav, matching: find.text('Assignments')), findsNothing);
      expect(find.text('3'), findsOneWidget); // unread badge from the API
    });

    testWidgets('household gets household navigation only', (tester) async {
      SharedPreferences.setMockInitialValues({});
      final api = ApiClient(client: fakeBackend(), storage: MemoryStorage());
      await tester.pumpWidget(app(const HomeShell(), api, user: AppUser.fromJson(userJson('HOUSEHOLD'))));
      await tester.pump(const Duration(milliseconds: 100));
      final nav = find.byType(NavigationBar);
      expect(find.descendant(of: nav, matching: find.text('Home')), findsOneWidget);
      expect(find.descendant(of: nav, matching: find.text('Payments')), findsOneWidget);
      expect(find.descendant(of: nav, matching: find.text('Tasks')), findsNothing);
      expect(find.textContaining('Payment overdue'), findsNothing); // fake backend: nothing to pay
    });

    testWidgets('overdue household sees the payment alert and can open Payments', (tester) async {
      SharedPreferences.setMockInitialValues({});
      final api = ApiClient(client: fakeBackend(billing: overdueBilling), storage: MemoryStorage());
      await tester.pumpWidget(app(const HomeShell(), api, user: AppUser.fromJson(userJson('HOUSEHOLD'))));
      await tester.pump(const Duration(milliseconds: 100));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Payment overdue'), findsWidgets); // one-time dialog
      await tester.tap(find.text('Later'));
      await tester.pumpAndSettle(const Duration(milliseconds: 100));
      expect(find.text('Payment overdue · 3,000 RWF'), findsOneWidget); // account-wide banner
      await tester.tap(find.widgetWithText(TextButton, 'Pay now').first);
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.text('Bills to pay'), findsOneWidget);
      expect(find.text('October 2026'), findsOneWidget);
    });
  });

  group('billing & settings', () {
    test('billing summary parsing', () {
      final s = BillingSummary.fromJson(overdueBilling);
      expect(s.alert, BillingAlert.overdue);
      expect(s.needsAttention, isTrue);
      expect(s.outstanding, 3000);
      expect(s.nextToPay!.periodLabel, 'October 2026');
      expect(fmtRwf(3000), '3,000 RWF');
      expect(BillingSummary.fromJson({'alert': 'due', 'open_bills': []}).needsAttention, isFalse);
    });

    test('server address normalisation', () {
      expect(ServerSettings.normalize('192.168.1.20'), 'http://192.168.1.20:8000');
      expect(ServerSettings.normalize(' http://10.0.2.2:8000/ '), 'http://10.0.2.2:8000');
      expect(ServerSettings.normalize('https://api.ecosmart.rw'), 'https://api.ecosmart.rw');
    });

    test('next collection date from the weekly schedule', () {
      final monday = Schedule.fromJson({'weekday': 0, 'weekday_name': 'Monday', 'start_time': '07:00:00', 'end_time': '11:00:00', 'waste_type': 'PERISHABLE'});
      final wedMorning = DateTime(2026, 11, 18, 9); // a Wednesday
      expect(monday.nextOccurrence(wedMorning), DateTime(2026, 11, 23, 7));
      final wed = Schedule.fromJson({'weekday': 2, 'start_time': '07:00', 'end_time': '11:00', 'waste_type': 'PERISHABLE'});
      expect(wed.nextOccurrence(wedMorning), DateTime(2026, 11, 18, 7)); // still today
      expect(wed.nextOccurrence(DateTime(2026, 11, 18, 12)), DateTime(2026, 11, 25, 7)); // window over: next week
    });
  });
}
