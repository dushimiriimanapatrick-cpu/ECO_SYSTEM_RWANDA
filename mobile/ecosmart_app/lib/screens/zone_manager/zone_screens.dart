import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart';
import 'package:provider/provider.dart';

import '../../core/formatters.dart';
import '../../core/theme.dart';
import '../../models/collection.dart';
import '../../providers/auth_provider.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';

const _distance = Distance();

String _km(LatLng a, LatLng b) {
  final m = _distance.as(LengthUnit.Meter, a, b);
  return m < 1000 ? '${m.round()} m' : '${(m / 1000).toStringAsFixed(1)} km';
}

/// Lets a zone manager pick a collector for [r]. Collectors who share their live location are
/// listed nearest first, with their distance to the pickup. Returns true when assigned.
Future<bool> assignCollector(BuildContext context, CollectionRequest r, {Map<int, LatLng> positions = const {}}) async {
  final repo = context.read<Repository>();
  final collectors = await repo.zoneCollectors(r.zoneId);
  if (!context.mounted) return false;
  final target = r.latitude != null && r.longitude != null ? LatLng(r.latitude!, r.longitude!) : null;
  double? metres(Map<String, dynamic> c) {
    final p = positions[c['id']];
    return p == null || target == null ? null : _distance.as(LengthUnit.Meter, p, target);
  }

  collectors.sort((a, b) => (metres(a) ?? double.infinity).compareTo(metres(b) ?? double.infinity));
  final chosen = await showModalBottomSheet<int>(
    context: context,
    builder: (c) => SafeArea(
      child: ListView(shrinkWrap: true, children: [
        ListTile(
          title: Text(r.collectorName == null ? 'Assign collector' : 'Reassign collector', style: const TextStyle(fontWeight: FontWeight.w800)),
          subtitle: Text('${r.code} · ${r.householdName}'),
        ),
        if (collectors.isEmpty) const ListTile(title: Text('No collector assigned to this zone')),
        ...collectors.map((col) {
          final p = positions[col['id']];
          final away = p != null && target != null ? '${_km(p, target)} away · ' : '';
          return ListTile(
            leading: Icon(p != null ? Icons.person_pin_circle : Icons.person, color: p != null ? EcoColors.info : null),
            title: Text(col['name'] as String),
            subtitle: Text('$away${col['phone_number'] as String? ?? ''}'),
            trailing: col['id'] == r.collectorId ? const Icon(Icons.check, color: EcoColors.green) : null,
            onTap: () => Navigator.pop(c, col['id'] as int),
          );
        }),
      ]),
    ),
  );
  if (chosen == null || !context.mounted) return false;
  return runAction(context, () => repo.assign(r, chosen), success: 'Collector assigned');
}

/// Zone manager (and admin/staff) overview: KPIs, alerts, waste report summary.
class ZoneOverviewScreen extends StatelessWidget {
  const ZoneOverviewScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final repo = context.read<Repository>();
    final user = context.read<AuthProvider>().user!;
    return AsyncView<(Map<String, dynamic>, Map<String, dynamic>)>(
      load: () async {
        final r = await Future.wait([repo.dashboard(), repo.report('collections')]);
        return (r[0], r[1]);
      },
      refreshEvery: const Duration(seconds: 30),
      builder: (context, data, _) {
        final (d, perf) = data;
        final k = (d['kpis'] as Map).cast<String, dynamic>();
        String n(String key) => '${k[key] ?? 0}';
        return ListView(padding: const EdgeInsets.all(16), children: [
          if (user.zones.isNotEmpty) Text('Zones: ${user.zones.map((z) => z.name).join(', ')}', style: const TextStyle(color: EcoColors.muted)),
          if (user.isMonitor) const Text('All zones', style: TextStyle(color: EcoColors.muted)),
          const SizedBox(height: 8),
          GridView.count(
            crossAxisCount: 2,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            mainAxisSpacing: 10,
            crossAxisSpacing: 10,
            childAspectRatio: 2.1,
            children: [
              KpiTile(label: 'Households', value: n('households'), icon: Icons.home_outlined),
              KpiTile(label: 'Bins full', value: n('bins_full'), icon: Icons.warning_amber, color: EcoColors.danger),
              KpiTile(label: 'Pending collections', value: n('pending_requests'), icon: Icons.hourglass_top, color: EcoColors.warning),
              KpiTile(label: 'Delayed', value: n('delayed_requests'), icon: Icons.alarm, color: EcoColors.danger),
              KpiTile(label: 'Collectors', value: n('active_collectors'), icon: Icons.directions_walk, color: EcoColors.info),
              KpiTile(label: 'Main bins', value: n('main_bins'), icon: Icons.inventory_2_outlined, color: EcoColors.darkGreen),
              KpiTile(label: 'Devices offline', value: n('devices_offline'), icon: Icons.sensors_off, color: EcoColors.gray),
              KpiTile(label: 'Completed', value: n('completed_collections'), icon: Icons.task_alt),
            ],
          ),
          const SectionTitle('Waste collected'),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Row(children: [
                _stat('Total', fmtKg(k['total_collected_kg'])),
                _stat('Perishable', fmtKg(k['perishable_kg'])),
                _stat('Non-perishable', fmtKg(k['non_perishable_kg'])),
              ]),
            ),
          ),
          const SectionTitle('Collection performance'),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Row(children: [
                _stat('Completion', '${perf['completion_rate']}%'),
                _stat('Avg response', perf['avg_response_minutes'] == null ? '—' : '${perf['avg_response_minutes']} min'),
                _stat('Failed', '${perf['failed']}'),
              ]),
            ),
          ),
          const SectionTitle('Collectors'),
          ...((perf['collectors'] as List?) ?? []).map((c) => Card(
                child: ListTile(
                  leading: const CircleAvatar(child: Icon(Icons.person)),
                  title: Text(c['collector'] as String),
                  subtitle: Text('${c['collections']} collections'),
                  trailing: Text(fmtKg(c['total_kg']), style: const TextStyle(fontWeight: FontWeight.w700)),
                ),
              )),
        ]);
      },
    );
  }

  Widget _stat(String label, String value) => Expanded(
        child: Column(children: [
          Text(value, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
          Text(label, style: const TextStyle(color: EcoColors.muted, fontSize: 12)),
        ]),
      );
}

class ZoneRequestsScreen extends StatefulWidget {
  const ZoneRequestsScreen({super.key});

  @override
  State<ZoneRequestsScreen> createState() => _ZoneRequestsScreenState();
}

class _ZoneRequestsScreenState extends State<ZoneRequestsScreen> {
  bool _openOnly = true;

  @override
  Widget build(BuildContext context) {
    final repo = context.read<Repository>();
    return AsyncView<List<CollectionRequest>>(
      key: ValueKey(_openOnly),
      load: () => repo.requests(query: _openOnly ? {'open': 'true'} : null),
      refreshEvery: const Duration(seconds: 30),
      builder: (context, items, reload) => ListView(padding: const EdgeInsets.all(16), children: [
        SegmentedButton<bool>(
          segments: const [ButtonSegment(value: true, label: Text('Open')), ButtonSegment(value: false, label: Text('All'))],
          selected: {_openOnly},
          onSelectionChanged: (s) => setState(() => _openOnly = s.first),
        ),
        const SizedBox(height: 12),
        if (items.isEmpty) const EmptyState(icon: Icons.task_alt, title: 'No collection requests'),
        ...items.map((r) => Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Card(
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      Icon(r.isPerishable ? Icons.eco : Icons.recycling, color: r.isPerishable ? EcoColors.green : EcoColors.info),
                      const SizedBox(width: 8),
                      Expanded(child: Text('${r.code} · ${r.householdName}', style: const TextStyle(fontWeight: FontWeight.w700))),
                      StatusChip(r.status, dense: true),
                    ]),
                    const SizedBox(height: 4),
                    Text('${r.zoneName} · ${fmtPct(r.fillAtRequest)} at request · ${timeAgo(r.createdAt)}${r.isDelayed ? ' · DELAYED' : ''}',
                        style: TextStyle(fontSize: 12, color: r.isDelayed ? EcoColors.danger : EcoColors.muted)),
                    Text(r.collectorName == null ? 'Unassigned' : 'Collector: ${r.collectorName}', style: const TextStyle(fontSize: 13)),
                    if (r.isOpen)
                      Row(mainAxisAlignment: MainAxisAlignment.end, children: [
                        TextButton.icon(
                          icon: const Icon(Icons.person_add_alt),
                          label: Text(r.collectorName == null ? 'Assign' : 'Reassign'),
                          onPressed: () async {
                            if (await assignCollector(context, r)) reload();
                          },
                        ),
                        TextButton.icon(
                          style: TextButton.styleFrom(foregroundColor: EcoColors.danger),
                          icon: const Icon(Icons.cancel_outlined),
                          label: const Text('Cancel'),
                          onPressed: () async {
                            final reason = await askText(context, 'Cancel ${r.code}');
                            if (reason == null || !context.mounted) return;
                            await runAction(context, () => repo.cancel(r, reason), success: 'Request cancelled');
                            reload();
                          },
                        ),
                      ]),
                  ]),
                ),
              ),
            )),
      ]),
    );
  }
}

class ZoneHouseholdsScreen extends StatelessWidget {
  const ZoneHouseholdsScreen({super.key});

  @override
  Widget build(BuildContext context) => AsyncView<List<Map<String, dynamic>>>(
        load: () => context.read<Repository>().households(),
        builder: (context, items, _) => items.isEmpty
            ? ListView(children: const [EmptyState(icon: Icons.home_outlined, title: 'No households')])
            : ListView.separated(
                padding: const EdgeInsets.all(16),
                itemCount: items.length,
                separatorBuilder: (_, _) => const SizedBox(height: 8),
                itemBuilder: (_, i) {
                  final h = items[i];
                  return Card(
                    child: ListTile(
                      leading: const CircleAvatar(backgroundColor: EcoColors.softGreen, child: Icon(Icons.home, color: EcoColors.green)),
                      title: Text('${h['name']}'),
                      subtitle: Text('${h['code']} · ${h['zone_name']}\n${h['address_line'] ?? ''}'),
                      isThreeLine: true,
                      trailing: StatusChip(h['status'] as String?, dense: true),
                    ),
                  );
                },
              ),
      );
}

/// Zone manager map: open pickups (tap to assign a collector, nearest first), collectors sharing
/// their live position, trucks, main bins, zone boundaries and the manager's own GPS position.
class ZoneMapScreen extends StatefulWidget {
  const ZoneMapScreen({super.key});

  @override
  State<ZoneMapScreen> createState() => _ZoneMapScreenState();
}

class _ZoneMapScreenState extends State<ZoneMapScreen> {
  static const _kigali = LatLng(-1.9441, 30.0619);
  final _map = MapController();
  LatLng? _me;
  String? _locationNote;
  bool _fitted = false;
  bool _unassignedOnly = false;

  @override
  void initState() {
    super.initState();
    _locate();
  }

  Future<void> _locate() async {
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        if (mounted) setState(() => _locationNote = 'Turn on location to see your position.');
        return;
      }
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) perm = await Geolocator.requestPermission();
      if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
        if (mounted) setState(() => _locationNote = 'Location permission denied: your position is not shown.');
        return;
      }
      final pos = await Geolocator.getCurrentPosition(
          locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 20)));
      if (!mounted) return;
      setState(() {
        _me = LatLng(pos.latitude, pos.longitude);
        _locationNote = null;
      });
    } catch (_) {
      if (mounted) setState(() => _locationNote = 'Could not get your position.');
    }
  }

  Future<(List<CollectionRequest>, List<Map<String, dynamic>>)> _load() async {
    final repo = context.read<Repository>();
    final r = await Future.wait([repo.requests(query: {'open': 'true'}), repo.mapFeatures()]);
    return (r[0] as List<CollectionRequest>, r[1] as List<Map<String, dynamic>>);
  }

  void _fit(List<LatLng> points) {
    if (points.isEmpty) return;
    if (points.length == 1) {
      _map.move(points.first, 16);
      return;
    }
    _map.fitCamera(CameraFit.coordinates(coordinates: points, padding: const EdgeInsets.all(56), maxZoom: 16));
  }

  static LatLng _at(Map<String, dynamic> f) => LatLng(toDouble(f['lat']), toDouble(f['lng']));

  static List<LatLng> _ring(dynamic geometry) {
    try {
      final g = (geometry as Map).cast<String, dynamic>();
      final coords = g['type'] == 'MultiPolygon' ? (g['coordinates'] as List).first : g['coordinates'];
      return ((coords as List).first as List).map((p) => LatLng(toDouble((p as List)[1]), toDouble(p[0]))).toList();
    } catch (_) {
      return const [];
    }
  }

  Color _requestColor(CollectionRequest r) {
    if (r.isDelayed) return EcoColors.danger;
    if (r.collectorId == null) return EcoColors.warning;
    if (r.status == 'ON_THE_WAY') return EcoColors.info;
    return EcoColors.green;
  }

  void _showRequest(CollectionRequest r, Map<int, LatLng> positions, Future<void> Function() reload) => showModalBottomSheet(
        context: context,
        showDragHandle: true,
        builder: (c) => SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Row(children: [
                Expanded(child: Text(r.householdName, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800))),
                StatusChip(r.status, dense: true),
              ]),
              Text('${r.code} · ${r.householdAddress ?? r.zoneName}', style: const TextStyle(color: EcoColors.muted)),
              const SizedBox(height: 8),
              Text(
                [
                  '${fmtPct(r.fillAtRequest)} at request',
                  timeAgo(r.createdAt),
                  if (_me != null && r.latitude != null) '${_km(_me!, LatLng(r.latitude!, r.longitude!))} from you',
                  if (r.isDelayed) 'DELAYED',
                ].join(' · '),
                style: TextStyle(color: r.isDelayed ? EcoColors.danger : EcoColors.muted),
              ),
              const SizedBox(height: 4),
              Text(r.collectorName == null ? 'Not assigned yet' : 'Collector: ${r.collectorName}', style: const TextStyle(fontWeight: FontWeight.w600)),
              const SizedBox(height: 14),
              FilledButton.icon(
                icon: const Icon(Icons.person_add_alt),
                label: Text(r.collectorName == null ? 'Assign collector' : 'Reassign collector'),
                onPressed: () async {
                  Navigator.pop(c);
                  if (await assignCollector(context, r, positions: positions)) reload();
                },
              ),
            ]),
          ),
        ),
      );

  Widget _pin(IconData icon, Color color, {double size = 34}) =>
      Icon(icon, color: color, size: size, shadows: const [Shadow(blurRadius: 4, color: Colors.white)]);

  @override
  Widget build(BuildContext context) => AsyncView<(List<CollectionRequest>, List<Map<String, dynamic>>)>(
        load: _load,
        refreshEvery: const Duration(seconds: 30),
        builder: (context, data, reload) {
          final (allRequests, features) = data;
          final requests = allRequests
              .where((r) => r.latitude != null && r.longitude != null && (!_unassignedOnly || r.collectorId == null))
              .toList();
          List<Map<String, dynamic>> ofType(String t) =>
              features.where((f) => f['type'] == t && (t == 'zone' || (f['lat'] != null && f['lng'] != null))).toList();
          final collectors = ofType('collector');
          final vehicles = ofType('vehicle');
          final mainBins = ofType('main_bin');
          final zones = ofType('zone').map((z) => _ring(z['geometry'])).where((r) => r.length > 2).toList();
          final positions = {for (final c in collectors) c['id'] as int: _at(c)};
          final unassigned = allRequests.where((r) => r.collectorId == null).length;

          final points = [
            ...requests.map((r) => LatLng(r.latitude!, r.longitude!)),
            ...collectors.map(_at),
            ...vehicles.map(_at),
            ...mainBins.map(_at),
            ?_me,
          ];
          if (!_fitted && points.isNotEmpty) {
            _fitted = true;
            WidgetsBinding.instance.addPostFrameCallback((_) => _fit(points));
          }

          return Stack(children: [
            FlutterMap(
              mapController: _map,
              options: MapOptions(initialCenter: points.isEmpty ? _kigali : points.first, initialZoom: points.isEmpty ? 12 : 14),
              children: [
                TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'rw.ecosmart.ecosmart_app'),
                if (zones.isNotEmpty)
                  PolygonLayer(polygons: [
                    for (final ring in zones)
                      Polygon(points: ring, color: EcoColors.green.withValues(alpha: 0.08), borderColor: EcoColors.darkGreen, borderStrokeWidth: 2),
                  ]),
                MarkerLayer(markers: [
                  for (final b in mainBins)
                    Marker(
                      point: _at(b),
                      width: 36,
                      height: 36,
                      child: GestureDetector(
                        onTap: () => showMessage(context, '${b['label']}: ${fmtPct(b['fill'])} full'),
                        child: Container(
                          decoration: BoxDecoration(color: EcoColors.darkGreen, borderRadius: BorderRadius.circular(9), border: Border.all(color: Colors.white, width: 2)),
                          child: const Icon(Icons.inventory_2, color: Colors.white, size: 18),
                        ),
                      ),
                    ),
                  for (final v in vehicles)
                    Marker(
                      point: _at(v),
                      width: 38,
                      height: 38,
                      child: GestureDetector(
                        onTap: () => showMessage(context, 'Truck ${v['label']} · ${humanize('${v['status'] ?? ''}')}'),
                        child: _pin(Icons.local_shipping, EcoColors.gray),
                      ),
                    ),
                  for (final c in collectors)
                    Marker(
                      point: _at(c),
                      width: 40,
                      height: 40,
                      child: GestureDetector(
                        onTap: () => showMessage(context, '${c['label']} · position ${timeAgo(DateTime.tryParse('${c['at']}'))}'),
                        child: _pin(Icons.person_pin_circle, EcoColors.info, size: 38),
                      ),
                    ),
                  for (final r in requests)
                    Marker(
                      point: LatLng(r.latitude!, r.longitude!),
                      width: 46,
                      height: 46,
                      child: GestureDetector(
                        onTap: () => _showRequest(r, positions, reload),
                        child: _pin(Icons.location_on, _requestColor(r), size: 46),
                      ),
                    ),
                  if (_me != null) Marker(point: _me!, width: 40, height: 40, child: _pin(Icons.my_location, EcoColors.info)),
                ]),
              ],
            ),
            Positioned(
              left: 12,
              right: 64,
              top: 12,
              child: Card(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                    Text('${allRequests.length} open pickup(s) · $unassigned unassigned', style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 6),
                    Wrap(spacing: 12, runSpacing: 4, children: [
                      _legend(EcoColors.warning, 'Unassigned'),
                      _legend(EcoColors.green, 'Assigned'),
                      _legend(EcoColors.info, 'On the way'),
                      _legend(EcoColors.danger, 'Late'),
                      _legend(EcoColors.info, 'Collector', icon: Icons.person_pin_circle),
                      _legend(EcoColors.gray, 'Truck', icon: Icons.local_shipping),
                    ]),
                    if (_locationNote != null) ...[
                      const SizedBox(height: 4),
                      Text(_locationNote!, style: const TextStyle(fontSize: 12, color: EcoColors.muted)),
                    ],
                  ]),
                ),
              ),
            ),
            Positioned(
              right: 12,
              top: 12,
              child: Column(children: [
                FloatingActionButton.small(
                  heroTag: 'zone-unassigned',
                  tooltip: _unassignedOnly ? 'Show all pickups' : 'Only unassigned pickups',
                  backgroundColor: _unassignedOnly ? EcoColors.warning : null,
                  onPressed: () => setState(() => _unassignedOnly = !_unassignedOnly),
                  child: const Icon(Icons.filter_alt_outlined),
                ),
                const SizedBox(height: 8),
                FloatingActionButton.small(heroTag: 'zone-fit', tooltip: 'Show everything', onPressed: () => _fit(points), child: const Icon(Icons.zoom_out_map)),
                const SizedBox(height: 8),
                FloatingActionButton.small(
                  heroTag: 'zone-me',
                  tooltip: 'My position',
                  onPressed: () async {
                    await _locate();
                    if (_me != null) _map.move(_me!, 16);
                  },
                  child: const Icon(Icons.my_location),
                ),
              ]),
            ),
            if (points.isEmpty)
              const Center(child: Card(child: EmptyState(icon: Icons.map_outlined, title: 'Nothing on the map yet', message: 'Open pickups, collectors and trucks of your zones appear here.'))),
            const Positioned(right: 8, bottom: 4, child: Text('© OpenStreetMap contributors', style: TextStyle(fontSize: 10))),
          ]);
        },
      );

  Widget _legend(Color c, String label, {IconData icon = Icons.circle}) => Row(mainAxisSize: MainAxisSize.min, children: [
        Icon(icon, size: icon == Icons.circle ? 10 : 14, color: c),
        const SizedBox(width: 4),
        Text(label, style: const TextStyle(fontSize: 12)),
      ]);
}
