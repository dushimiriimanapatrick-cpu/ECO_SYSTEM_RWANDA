import 'package:flutter/material.dart';

/// ECOSMART RWANDA visual identity.
class EcoColors {
  static const green = Color(0xFF16A34A);
  static const darkGreen = Color(0xFF14532D);
  static const white = Color(0xFFFFFFFF);
  static const background = Color(0xFFF5F7F6);
  static const text = Color(0xFF1F2937);
  static const muted = Color(0xFF6B7280);
  static const warning = Color(0xFFF59E0B);
  static const danger = Color(0xFFDC2626);
  static const info = Color(0xFF0EA5E9);
  static const gray = Color(0xFF9CA3AF);
  static const softGreen = Color(0xFFDCFCE7);
}

ThemeData buildTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: EcoColors.green,
    primary: EcoColors.green,
    secondary: EcoColors.darkGreen,
    error: EcoColors.danger,
    surface: EcoColors.white,
  );
  final base = ThemeData(useMaterial3: true, colorScheme: scheme, scaffoldBackgroundColor: EcoColors.background);
  return base.copyWith(
    appBarTheme: const AppBarTheme(
      backgroundColor: EcoColors.darkGreen,
      foregroundColor: Colors.white,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(fontSize: 19, fontWeight: FontWeight.w700, color: Colors.white),
    ),
    textTheme: base.textTheme.apply(bodyColor: EcoColors.text, displayColor: EcoColors.text),
    cardTheme: CardThemeData(
      color: Colors.white,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16), side: const BorderSide(color: Color(0xFFE5E7EB))),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: EcoColors.green,
        minimumSize: const Size.fromHeight(50),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        textStyle: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size.fromHeight(48),
        foregroundColor: EcoColors.darkGreen,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFD1D5DB))),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFD1D5DB))),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: EcoColors.green, width: 2)),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Colors.white,
      indicatorColor: EcoColors.softGreen,
      labelTextStyle: WidgetStateProperty.all(const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
    ),
    snackBarTheme: const SnackBarThemeData(behavior: SnackBarBehavior.floating),
  );
}

/// Colour for a status value (bins, requests, devices, vehicles).
Color statusColor(String? status) {
  switch (status) {
    case 'EMPTY':
    case 'NORMAL':
    case 'COMPLETED':
    case 'ONLINE':
    case 'AVAILABLE':
    case 'TRANSFERRED':
    case 'COLLECTED':
    case 'DELIVERED':
    case 'RESOLVED':
    case 'PAID':
    case 'SUCCESSFUL':
      return EcoColors.green;
    case 'UNPAID':
      return EcoColors.warning;
    case 'OVERDUE':
      return EcoColors.danger;
    case 'FILLING':
    case 'ALMOST_FULL':
    case 'PENDING':
    case 'ASSIGNED':
    case 'TRUCK_REQUESTED':
    case 'HIGH':
    case 'MAINTENANCE':
    case 'IN_PROGRESS':
      return EcoColors.warning;
    case 'FULL':
    case 'COLLECTION_REQUESTED':
    case 'FAILED':
    case 'CANCELLED':
    case 'URGENT':
    case 'OFFLINE':
      return EcoColors.danger;
    case 'ACCEPTED':
    case 'ON_THE_WAY':
    case 'ON_ROUTE':
    case 'COLLECTION_ASSIGNED':
    case 'PICKED_UP':
      return EcoColors.info;
    default:
      return EcoColors.gray;
  }
}

Color fillColor(double percent) {
  if (percent >= 95) return EcoColors.danger;
  if (percent >= 80) return EcoColors.warning;
  return EcoColors.green;
}

String humanize(String? value) {
  if (value == null || value.isEmpty) return '—';
  final s = value.replaceAll('_', ' ').toLowerCase();
  return s[0].toUpperCase() + s.substring(1);
}
