import '../core/formatters.dart';

class CollectionRequest {
  final int id;
  final String code;
  final int binId;
  final String binCode;
  final String householdName;
  final String householdCode;
  final String? householdAddress;
  final String? householdContact;
  final double? latitude;
  final double? longitude;
  final int zoneId;
  final String zoneName;
  final String wasteType;
  final double fillAtRequest;
  final double currentFill;
  final double currentWeightKg;
  final String status;
  final String priority;
  final int? collectorId;
  final String? collectorName;
  final DateTime? deadline;
  final bool isDelayed;
  final DateTime? createdAt;
  final DateTime? collectedAt;
  final DateTime? completedAt;
  final Map<String, dynamic>? record;
  final String notes;

  CollectionRequest.fromJson(Map<String, dynamic> j)
      : id = j['id'] as int,
        code = j['code'] ?? '',
        binId = j['bin'] as int? ?? 0,
        binCode = j['bin_code'] ?? '',
        householdName = j['household_name'] ?? '',
        householdCode = j['household_code'] ?? '',
        householdAddress = j['household_address'],
        householdContact = j['household_contact'],
        latitude = j['latitude'] == null ? null : toDouble(j['latitude']),
        longitude = j['longitude'] == null ? null : toDouble(j['longitude']),
        zoneId = j['zone'] as int? ?? 0,
        zoneName = j['zone_name'] ?? '',
        wasteType = j['waste_type'] ?? '',
        fillAtRequest = toDouble(j['fill_level_at_request']),
        currentFill = toDouble(j['current_fill_level']),
        currentWeightKg = toDouble(j['current_weight_kg']),
        status = j['status'] ?? '',
        priority = j['priority'] ?? 'NORMAL',
        collectorId = j['assigned_collector'] as int?,
        collectorName = j['collector_name'],
        deadline = toDate(j['deadline']),
        isDelayed = j['is_delayed'] == true,
        createdAt = toDate(j['created_at']),
        collectedAt = toDate(j['collected_at']),
        completedAt = toDate(j['completed_at']),
        record = (j['record'] as Map?)?.cast<String, dynamic>(),
        notes = j['notes'] ?? '';

  bool get isOpen => const {'PENDING', 'ASSIGNED', 'ACCEPTED', 'ON_THE_WAY'}.contains(status);
  bool get isPerishable => wasteType == 'PERISHABLE';
}

class MainBinRequest {
  final int id;
  final String code;
  final int mainBinId;
  final String mainBinCode;
  final String collectionPointName;
  final double? latitude;
  final double? longitude;
  final String zoneName;
  final String wasteType;
  final String status;
  final double? weightAtRequest;
  final double currentWeightKg;
  final double currentFill;
  final String? vehicleRegistration;
  final String? driverName;
  final double? pickupWeightKg;
  final String? destinationName;
  final DateTime? createdAt;
  final DateTime? pickedUpAt;
  final DateTime? completedAt;

  MainBinRequest.fromJson(Map<String, dynamic> j)
      : id = j['id'] as int,
        code = j['code'] ?? '',
        mainBinId = j['main_bin'] as int? ?? 0,
        mainBinCode = j['main_bin_code'] ?? '',
        collectionPointName = j['collection_point_name'] ?? '',
        latitude = j['latitude'] == null ? null : toDouble(j['latitude']),
        longitude = j['longitude'] == null ? null : toDouble(j['longitude']),
        zoneName = j['zone_name'] ?? '',
        wasteType = j['waste_type'] ?? '',
        status = j['status'] ?? '',
        weightAtRequest = j['weight_at_request_kg'] == null ? null : toDouble(j['weight_at_request_kg']),
        currentWeightKg = toDouble(j['current_weight_kg']),
        currentFill = toDouble(j['current_fill_level']),
        vehicleRegistration = j['vehicle_registration'],
        driverName = j['driver_name'],
        pickupWeightKg = j['pickup_weight_kg'] == null ? null : toDouble(j['pickup_weight_kg']),
        destinationName = j['destination_name'],
        createdAt = toDate(j['created_at']),
        pickedUpAt = toDate(j['picked_up_at']),
        completedAt = toDate(j['completed_at']);
}

class CollectionRecord {
  final String requestCode;
  final String binCode;
  final String householdName;
  final String collectorName;
  final String wasteType;
  final double weightKg;
  final DateTime? collectedAt;
  final String? transferCode;

  CollectionRecord.fromJson(Map<String, dynamic> j)
      : requestCode = j['request_code'] ?? '',
        binCode = j['bin_code'] ?? '',
        householdName = j['household_name'] ?? '',
        collectorName = j['collector_name'] ?? '',
        wasteType = j['waste_type'] ?? '',
        weightKg = toDouble(j['weight_kg']),
        collectedAt = toDate(j['collected_at']),
        transferCode = j['transfer_code'];
}

class WasteTransfer {
  final String code;
  final String requestCode;
  final String sourceBinCode;
  final String destinationCode;
  final String collectorName;
  final String wasteType;
  final double weightKg;
  final DateTime? transferredAt;

  WasteTransfer.fromJson(Map<String, dynamic> j)
      : code = j['code'] ?? '',
        requestCode = j['request_code'] ?? '',
        sourceBinCode = j['source_bin_code'] ?? '',
        destinationCode = j['destination_code'] ?? '',
        collectorName = j['collector_name'] ?? '',
        wasteType = j['waste_type'] ?? '',
        weightKg = toDouble(j['weight_kg']),
        transferredAt = toDate(j['transferred_at']);
}

class Schedule {
  final String weekday;
  final String start;
  final String end;
  final String wasteType;
  final String zoneName;

  final int? weekdayIndex; // 0 = Monday (backend convention)

  Schedule.fromJson(Map<String, dynamic> j)
      : weekday = j['weekday_name'] ?? '',
        start = (j['start_time'] ?? '').toString(),
        end = (j['end_time'] ?? '').toString(),
        wasteType = j['waste_type'] ?? '',
        zoneName = j['zone_name'] ?? '',
        weekdayIndex = (j['weekday'] as num?)?.toInt();

  String get window => '${start.length >= 5 ? start.substring(0, 5) : start} – ${end.length >= 5 ? end.substring(0, 5) : end}';

  /// Start of the next collection window from [now] (today counts until the window ends).
  DateTime? nextOccurrence([DateTime? now]) {
    if (weekdayIndex == null) return null;
    final n = now ?? DateTime.now();
    int part(String t, int i) => int.tryParse(t.split(':').elementAtOrNull(i) ?? '') ?? 0;
    var days = (weekdayIndex! + 1 - n.weekday) % 7;
    final endToday = DateTime(n.year, n.month, n.day, part(end, 0), part(end, 1));
    if (days == 0 && n.isAfter(endToday)) days = 7;
    final d = n.add(Duration(days: days));
    return DateTime(d.year, d.month, d.day, part(start, 0), part(start, 1));
  }
}

class AppNotification {
  final int id;
  final String title;
  final String message;
  final String category;
  final String severity;
  final bool isRead;
  final DateTime? createdAt;
  final int? collectionRequestId;
  final int? mainBinRequestId;

  AppNotification.fromJson(Map<String, dynamic> j)
      : id = j['id'] as int,
        title = j['title'] ?? '',
        message = j['message'] ?? '',
        category = j['category'] ?? '',
        severity = j['severity'] ?? 'INFO',
        isRead = j['is_read'] == true,
        createdAt = toDate(j['created_at']),
        collectionRequestId = j['related_collection_request'] as int?,
        mainBinRequestId = j['related_main_bin_request'] as int?;
}

class Complaint {
  final String code;
  final String kind;
  final String subject;
  final String description;
  final String status;
  final String resolution;
  final DateTime? createdAt;

  Complaint.fromJson(Map<String, dynamic> j)
      : code = j['code'] ?? '',
        kind = j['kind'] ?? '',
        subject = j['subject'] ?? '',
        description = j['description'] ?? '',
        status = j['status'] ?? '',
        resolution = j['resolution'] ?? '',
        createdAt = toDate(j['created_at']);
}
