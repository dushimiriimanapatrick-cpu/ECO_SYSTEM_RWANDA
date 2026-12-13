import '../models/billing.dart';
import '../models/bin.dart';
import '../models/collection.dart';
import 'api_client.dart';
import 'offline_queue.dart';

/// Typed access to the ECOSMART REST API. Field actions go through the offline queue.
class Repository {
  Repository(this.api, this.queue);
  final ApiClient api;
  final OfflineQueue queue;

  String _now() => DateTime.now().toUtc().toIso8601String();

  // ---------------------------------------------------------------- dashboard
  Future<Map<String, dynamic>> dashboard() async => (await api.get('/api/dashboard/summary/')) as Map<String, dynamic>;

  /// Map layers for the user's role: bins, open pickups, collectors sharing their location, trucks, zones.
  Future<List<Map<String, dynamic>>> mapFeatures() async =>
      (((await api.get('/api/map/features/')) as Map)['features'] as List? ?? []).cast<Map<String, dynamic>>();

  // ---------------------------------------------------------------- household registration (sign-up → admin approval)
  Future<List<Map<String, dynamic>>> registrationZones() async {
    final d = (await api.request('GET', '/api/auth/register/options/', auth: false)) as Map<String, dynamic>;
    return ((d['zones'] as List?) ?? []).map((e) => (e as Map).cast<String, dynamic>()).toList();
  }

  Future<Map<String, dynamic>?> myRegistration() async =>
      ((await api.get('/api/auth/registration/')) as Map)['registration'] as Map<String, dynamic>?;

  Future<Map<String, dynamic>?> updateRegistration(Map<String, dynamic> fields) async =>
      ((await api.patch('/api/auth/registration/', fields)) as Map)['registration'] as Map<String, dynamic>?;

  // ---------------------------------------------------------------- bins
  Future<Bin> bin(int id) async => Bin.fromJson(await api.get('/api/bins/$id/'));
  Future<List<Bin>> bins({Map<String, dynamic>? query}) async => (await api.list('/api/bins/', query: {'page_size': 100, ...?query})).map(Bin.fromJson).toList();
  Future<List<Bin>> mainBins({int? zone, String? wasteType}) async =>
      (await api.list('/api/main-bins/', query: {'zone': zone, 'waste_type': wasteType, 'page_size': 100})).map(Bin.fromJson).toList();
  Future<List<Reading>> readings(int binId, {int days = 7}) async => (await api.list('/api/bins/$binId/readings/', query: {
        'page_size': 200,
        'since': DateTime.now().subtract(Duration(days: days)).toUtc().toIso8601String(),
      }))
          .map(Reading.fromJson)
          .toList();

  // ---------------------------------------------------------------- household collections
  Future<List<CollectionRequest>> requests({Map<String, dynamic>? query}) async =>
      (await api.list('/api/collections/requests/', query: {'page_size': 100, ...?query})).map(CollectionRequest.fromJson).toList();
  Future<CollectionRequest> requestDetail(int id) async => CollectionRequest.fromJson(await api.get('/api/collections/requests/$id/'));
  Future<List<CollectionRecord>> records({Map<String, dynamic>? query}) async =>
      (await api.list('/api/collections/records/', query: {'page_size': 100, ...?query})).map(CollectionRecord.fromJson).toList();
  Future<List<Schedule>> schedules() async => (await api.list('/api/collections/schedules/', query: {'is_active': 'true'})).map(Schedule.fromJson).toList();

  Future<CollectionRequest> requestPickup(int binId, {String notes = ''}) async =>
      CollectionRequest.fromJson(await api.post('/api/collections/requests/', {'bin_id': binId, 'notes': notes}));

  /// accept / start / collect / transfer: queued when offline, de-duplicated server side.
  Future<dynamic> accept(CollectionRequest r) =>
      queue.submit(method: 'POST', path: '/api/collections/requests/${r.id}/accept/', body: {}, label: 'Accept ${r.code}');
  Future<dynamic> decline(CollectionRequest r, String reason) => api.post('/api/collections/requests/${r.id}/decline/', {'reason': reason});
  Future<dynamic> start(CollectionRequest r) =>
      queue.submit(method: 'POST', path: '/api/collections/requests/${r.id}/start/', body: {}, label: 'On the way ${r.code}');
  Future<dynamic> collect(CollectionRequest r, {double? weightKg, String? qrCode, String notes = ''}) => queue.submit(
        method: 'POST',
        path: '/api/collections/requests/${r.id}/collect/',
        label: 'Collected ${r.code}',
        body: {'collected_at': _now(), if (weightKg != null) 'weight_kg': weightKg.toStringAsFixed(2), 'qr_code': ?qrCode, 'notes': notes},
      );
  Future<dynamic> transfer(CollectionRequest r, int mainBinId, {double? weightKg, String? qrCode, String notes = ''}) => queue.submit(
        method: 'POST',
        path: '/api/transfers/',
        label: 'Transfer ${r.code}',
        body: {
          'collection_request': r.id, 'destination_main_bin': mainBinId, 'transferred_at': _now(), 'notes': notes,
          if (weightKg != null) 'weight_kg': weightKg.toStringAsFixed(2), 'qr_code': ?qrCode,
        },
      );
  Future<dynamic> fail(CollectionRequest r, String reason) => api.post('/api/collections/requests/${r.id}/fail/', {'reason': reason});
  Future<dynamic> assign(CollectionRequest r, int collectorId) => api.post('/api/collections/requests/${r.id}/assign/', {'collector': collectorId});
  Future<dynamic> cancel(CollectionRequest r, String reason) => api.post('/api/collections/requests/${r.id}/cancel/', {'reason': reason});
  Future<List<Map<String, dynamic>>> zoneCollectors(int zoneId) => api.list('/api/zones/$zoneId/collectors/');
  Future<List<WasteTransfer>> transfers({Map<String, dynamic>? query}) async =>
      (await api.list('/api/transfers/', query: {'page_size': 100, ...?query})).map(WasteTransfer.fromJson).toList();

  // ---------------------------------------------------------------- main bins & trucks
  Future<List<MainBinRequest>> truckRequests({Map<String, dynamic>? query}) async =>
      (await api.list('/api/collections/main-bin-requests/', query: {'page_size': 100, ...?query})).map(MainBinRequest.fromJson).toList();
  Future<MainBinRequest> truckRequest(int id) async => MainBinRequest.fromJson(await api.get('/api/collections/main-bin-requests/$id/'));
  Future<dynamic> requestTruckForBin(int mainBinId, {String notes = ''}) => api.post('/api/main-bins/$mainBinId/request-truck/', {'notes': notes});
  Future<dynamic> requestTruck(MainBinRequest m) => api.post('/api/collections/main-bin-requests/${m.id}/request-truck/');
  Future<dynamic> driverAccept(MainBinRequest m) =>
      queue.submit(method: 'POST', path: '/api/collections/main-bin-requests/${m.id}/accept/', body: {}, label: 'Accept ${m.code}');
  Future<dynamic> driverDepart(MainBinRequest m) =>
      queue.submit(method: 'POST', path: '/api/collections/main-bin-requests/${m.id}/depart/', body: {}, label: 'Depart ${m.code}');
  Future<dynamic> pickup(MainBinRequest m, {double? weightKg, String notes = ''}) => queue.submit(
        method: 'POST',
        path: '/api/collections/main-bin-requests/${m.id}/pickup/',
        label: 'Pickup ${m.code}',
        body: {'picked_up_at': _now(), 'notes': notes, if (weightKg != null) 'pickup_weight_kg': weightKg.toStringAsFixed(2)},
      );
  Future<dynamic> deliver(MainBinRequest m, int facilityId, {double? weightKg}) => queue.submit(
        method: 'POST',
        path: '/api/collections/main-bin-requests/${m.id}/deliver/',
        label: 'Deliver ${m.code}',
        body: {'destination': facilityId, 'delivered_at': _now(), if (weightKg != null) 'delivered_weight_kg': weightKg.toStringAsFixed(2)},
      );
  Future<List<Map<String, dynamic>>> facilities() => api.list('/api/facilities/', query: {'is_active': 'true'});

  // ---------------------------------------------------------------- notifications, complaints, reports
  Future<List<AppNotification>> notifications() async => (await api.list('/api/notifications/', query: {'page_size': 50})).map(AppNotification.fromJson).toList();
  Future<int> unreadCount() async => ((await api.get('/api/notifications/unread-count/')) as Map)['unread'] as int;
  Future<void> markRead(int id) async => api.post('/api/notifications/$id/read/');
  Future<void> markAllRead() async => api.post('/api/notifications/read-all/');

  Future<List<Complaint>> complaints() async => (await api.list('/api/complaints/', query: {'page_size': 50})).map(Complaint.fromJson).toList();
  Future<void> submitComplaint({required String kind, required String subject, required String description, int? binId}) async =>
      api.post('/api/complaints/', {'kind': kind, 'subject': subject, 'description': description, 'bin': ?binId});

  Future<Map<String, dynamic>> report(String name, {Map<String, dynamic>? query}) async => (await api.get('/api/reports/$name/', query: query)) as Map<String, dynamic>;
  Future<List<Map<String, dynamic>>> households({int? zone}) => api.list('/api/households/', query: {'zone': zone, 'page_size': 100});

  // ---------------------------------------------------------------- billing (households)
  Future<BillingSummary> billingSummary() async => BillingSummary.fromJson((await api.get('/api/billing/summary/')) as Map<String, dynamic>);
  Future<List<Bill>> bills() async => (await api.list('/api/billing/bills/', query: {'page_size': 50})).map(Bill.fromJson).toList();
  Future<List<PaymentItem>> payments() async => (await api.list('/api/billing/payments/', query: {'page_size': 50})).map(PaymentItem.fromJson).toList();

  /// Pays the full balance of a bill. A declined mobile-money payment comes back as HTTP 402
  /// and is returned (status FAILED) instead of thrown, so the app can show the reason.
  Future<PaymentItem> payBill(int billId, {required String method, required String phone}) async {
    try {
      return PaymentItem.fromJson((await api.post('/api/billing/bills/$billId/pay/', {'method': method, 'phone_number': phone})) as Map<String, dynamic>);
    } on ApiException catch (e) {
      if (e.status == 402 && e.fields != null) return PaymentItem.fromJson(e.fields!);
      rethrow;
    }
  }

  Future<void> shareLocation(double lat, double lng) async =>
      api.post('/api/auth/location/', {'latitude': lat.toStringAsFixed(6), 'longitude': lng.toStringAsFixed(6)});
}
