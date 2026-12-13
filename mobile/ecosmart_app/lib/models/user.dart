enum UserRole { superAdmin, admin, platformStaff, zoneManager, wasteCollector, mainBinManager, driver, household, unknown }

UserRole roleFrom(String? r) {
  switch (r) {
    case 'SUPER_ADMIN':
      return UserRole.superAdmin;
    case 'ADMIN':
      return UserRole.admin;
    case 'PLATFORM_STAFF':
      return UserRole.platformStaff;
    case 'ZONE_MANAGER':
      return UserRole.zoneManager;
    case 'WASTE_COLLECTOR':
      return UserRole.wasteCollector;
    case 'MAIN_BIN_MANAGER':
      return UserRole.mainBinManager;
    case 'DRIVER':
      return UserRole.driver;
    case 'HOUSEHOLD':
      return UserRole.household;
    default:
      return UserRole.unknown;
  }
}

String roleLabel(UserRole r) => const {
      UserRole.superAdmin: 'Super Admin',
      UserRole.admin: 'Admin',
      UserRole.platformStaff: 'Platform Staff',
      UserRole.zoneManager: 'Zone Manager',
      UserRole.wasteCollector: 'Waste Collector',
      UserRole.mainBinManager: 'Main Bin Manager',
      UserRole.driver: 'Driver',
      UserRole.household: 'Household',
      UserRole.unknown: 'User',
    }[r]!;

class ZoneRef {
  final int id;
  final String code;
  final String name;
  ZoneRef(this.id, this.code, this.name);
  factory ZoneRef.fromJson(Map<String, dynamic> j) => ZoneRef(j['id'] as int, j['code'] ?? '', j['name'] ?? '');
}

class AppUser {
  final int id;
  final String username;
  final String fullName;
  final String email;
  final String phone;
  final UserRole role;
  final bool mustChangePassword;
  final bool locationSharing;
  final bool pushEnabled;
  final List<ZoneRef> zones;
  final List<Map<String, dynamic>> households;
  final Map<String, dynamic>? vehicle;

  AppUser({
    required this.id,
    required this.username,
    required this.fullName,
    required this.email,
    required this.phone,
    required this.role,
    required this.mustChangePassword,
    required this.locationSharing,
    required this.pushEnabled,
    required this.zones,
    required this.households,
    required this.vehicle,
  });

  factory AppUser.fromJson(Map<String, dynamic> j) {
    final profile = (j['profile'] as Map?)?.cast<String, dynamic>() ?? {};
    return AppUser(
      id: j['id'] as int,
      username: j['username'] ?? '',
      fullName: (j['full_name'] ?? j['username'] ?? '') as String,
      email: j['email'] ?? '',
      phone: j['phone_number'] ?? '',
      role: roleFrom(j['role']),
      mustChangePassword: j['must_change_password'] == true,
      locationSharing: profile['location_sharing_enabled'] == true,
      pushEnabled: profile['receive_push_notifications'] != false,
      zones: ((j['zones'] as List?) ?? []).map((e) => ZoneRef.fromJson(e as Map<String, dynamic>)).toList(),
      households: ((j['households'] as List?) ?? []).cast<Map<String, dynamic>>(),
      vehicle: (j['vehicle'] as Map?)?.cast<String, dynamic>(),
    );
  }

  bool get isSupervisor => const {UserRole.superAdmin, UserRole.admin, UserRole.platformStaff, UserRole.zoneManager}.contains(role);
  bool get isMonitor => const {UserRole.superAdmin, UserRole.admin, UserRole.platformStaff}.contains(role);
  bool get canShareLocation => role == UserRole.wasteCollector || role == UserRole.driver;
}
