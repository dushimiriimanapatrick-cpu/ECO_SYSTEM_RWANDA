import 'package:intl/intl.dart';

double toDouble(dynamic v, [double fallback = 0]) {
  if (v == null) return fallback;
  if (v is num) return v.toDouble();
  return double.tryParse(v.toString()) ?? fallback;
}

DateTime? toDate(dynamic v) => v == null ? null : DateTime.tryParse(v.toString())?.toLocal();

String fmtKg(dynamic v) => v == null ? '—' : '${NumberFormat('#,##0.##').format(toDouble(v))} kg';

String fmtRwf(dynamic v) => v == null ? '—' : '${NumberFormat('#,##0').format(toDouble(v))} RWF';

String fmtPct(dynamic v) => v == null ? '—' : '${toDouble(v).toStringAsFixed(0)}%';

String fmtDateTime(DateTime? d) => d == null ? '—' : DateFormat('d MMM yyyy, HH:mm').format(d);

String fmtDate(DateTime? d) => d == null ? '—' : DateFormat('d MMM yyyy').format(d);

String timeAgo(DateTime? d) {
  if (d == null) return 'never';
  final diff = DateTime.now().difference(d);
  if (diff.inSeconds < 60) return '${diff.inSeconds}s ago';
  if (diff.inMinutes < 60) return '${diff.inMinutes} min ago';
  if (diff.inHours < 24) return '${diff.inHours} h ago';
  return '${diff.inDays} d ago';
}

String greeting([DateTime? now]) {
  final h = (now ?? DateTime.now()).hour;
  if (h < 12) return 'Good morning';
  if (h < 17) return 'Good afternoon';
  return 'Good evening';
}
