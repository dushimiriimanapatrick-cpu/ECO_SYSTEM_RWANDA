import '../core/formatters.dart';

class Bin {
  final int id;
  final String code;
  final String category; // HOUSEHOLD | MAIN
  final String wasteType;
  final String label;
  final int zoneId;
  final String zoneName;
  final String? householdName;
  final String? collectionPointName;
  final double? latitude;
  final double? longitude;
  final double maxWeightKg;
  final double heightCm;
  final double weightKg;
  final double fillPercent;
  final double weightUtilization;
  final double? temperature;
  final String status;
  final String levelStatus;
  final String colorState;
  final DateTime? lastReadingAt;
  final DateTime? lastCollectedAt;
  final double ledgerWeightKg;
  final String? deviceId;
  final String? deviceStatus;
  final Map<String, dynamic>? openRequest;

  Bin.fromJson(Map<String, dynamic> j)
      : id = j['id'] as int,
        code = j['code'] ?? '',
        category = j['category'] ?? 'HOUSEHOLD',
        wasteType = j['waste_type'] ?? '',
        label = j['label'] ?? '',
        zoneId = j['zone'] as int? ?? 0,
        zoneName = j['zone_name'] ?? '',
        householdName = j['household_name'],
        collectionPointName = j['collection_point_name'],
        latitude = j['latitude'] == null ? null : toDouble(j['latitude']),
        longitude = j['longitude'] == null ? null : toDouble(j['longitude']),
        maxWeightKg = toDouble(j['max_weight_kg']),
        heightCm = toDouble(j['height_cm']),
        weightKg = toDouble(j['current_weight_kg']),
        fillPercent = toDouble(j['fill_level_percent']),
        weightUtilization = toDouble(j['weight_utilization_percent']),
        temperature = j['temperature_c'] == null ? null : toDouble(j['temperature_c']),
        status = j['status'] ?? '',
        levelStatus = j['level_status'] ?? '',
        colorState = j['color_state'] ?? 'green',
        lastReadingAt = toDate(j['last_reading_at']),
        lastCollectedAt = toDate(j['last_collected_at']),
        ledgerWeightKg = toDouble(j['ledger_weight_kg']),
        deviceId = j['device_id'],
        deviceStatus = j['device_status'],
        openRequest = (j['open_request'] as Map?)?.cast<String, dynamic>();

  bool get isPerishable => wasteType == 'PERISHABLE';
  bool get isMain => category == 'MAIN';
  String get wasteLabel => isPerishable ? 'Perishable' : 'Non-perishable';
  String get title => isMain ? (collectionPointName ?? code) : wasteLabel;
}

class Reading {
  final DateTime? recordedAt;
  final double? weightKg;
  final double? fillPercent;
  final double? temperature;
  final String disposition;
  final List<String> issues;

  Reading.fromJson(Map<String, dynamic> j)
      : recordedAt = toDate(j['recorded_at']),
        weightKg = j['weight_kg'] == null ? null : toDouble(j['weight_kg']),
        fillPercent = j['fill_level_percent'] == null ? null : toDouble(j['fill_level_percent']),
        temperature = j['temperature_c'] == null ? null : toDouble(j['temperature_c']),
        disposition = j['disposition'] ?? '',
        issues = ((j['issues'] as List?) ?? []).map((e) => e.toString()).toList();

  bool get valid => disposition == 'ACCEPTED' || disposition == 'OUT_OF_ORDER';
}
