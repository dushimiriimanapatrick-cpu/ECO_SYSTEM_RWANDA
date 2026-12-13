import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart';
import 'package:provider/provider.dart';

import '../../core/formatters.dart';
import '../../core/theme.dart';
import '../../models/collection.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';

List<MainBinRequest> _trips(Map<String, dynamic> d, String key) =>
    ((d[key] as List?) ?? []).map((e) => MainBinRequest.fromJson(e as Map<String, dynamic>)).toList();

class DriverDashboard extends StatelessWidget {
  const DriverDashboard({super.key});

  @override
  Widget build(BuildContext context) => AsyncView<Map<String, dynamic>>(
        load: context.read<Repository>().dashboard,
        refreshEvery: const Duration(seconds: 30),
        builder: (context, d, reload) {
          final v = (d['vehicle'] as Map?)?.cast<String, dynamic>();
          final items = _trips(d, 'assignments');
          final done = _trips(d, 'completed_assignments');
          return ListView(padding: const EdgeInsets.all(16), children: [
            Card(
              child: ListTile(
                leading: const CircleAvatar(backgroundColor: EcoColors.softGreen, child: Icon(Icons.local_shipping, color: EcoColors.green)),
                title: Text(v == null ? 'No vehicle assigned' : v['registration_number'] as String, style: const TextStyle(fontWeight: FontWeight.w800)),
                subtitle: v == null ? null : Text('${humanize(v['vehicle_type'] as String?)} · capacity ${fmtKg(v['capacity_kg'])} · committed ${fmtKg(v['committed_load_kg'])}'),
                trailing: v == null ? null : StatusChip(v['status'] as String?, dense: true),
              ),
            ),
            SectionTitle('Assignments', trailing: Text('${items.length} active · ${done.length} done today', style: const TextStyle(color: EcoColors.muted))),
            if (items.isEmpty)
              Card(
                child: EmptyState(
                  icon: done.isEmpty ? Icons.local_shipping_outlined : Icons.task_alt,
                  title: done.isEmpty ? 'No assignments' : 'All assignments completed',
                  message: 'You are notified when a truck pickup is assigned to you.',
                ),
              ),
            ...items.map((t) => _AssignmentTile(trip: t, onTap: () async {
                  await Navigator.push(context, MaterialPageRoute(builder: (_) => AssignmentDetailScreen(id: t.id)));
                  reload();
                })),
            if (done.isNotEmpty) ...[
              const SectionTitle('Completed today'),
              ...done.map((t) => _AssignmentTile(trip: t)), // finished: read-only, cannot be opened again
            ],
          ]);
        },
      );
}

class _AssignmentTile extends StatelessWidget {
  const _AssignmentTile({required this.trip, this.onTap});
  final MainBinRequest trip;
  final VoidCallback? onTap; // null = completed (not clickable)

  bool get _completed => onTap == null;

  @override
  Widget build(BuildContext context) {
    final t = trip;
    final perishable = t.wasteType == 'PERISHABLE';
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Card(
        color: _completed ? const Color(0xFFF3F4F6) : null,
        child: ListTile(
          enabled: !_completed,
          contentPadding: const EdgeInsets.all(14),
          leading: Icon(_completed ? Icons.task_alt : (perishable ? Icons.eco : Icons.recycling),
              color: _completed ? EcoColors.green : (perishable ? EcoColors.green : EcoColors.info), size: 32),
          title: Text(t.collectionPointName,
              style: TextStyle(fontWeight: FontWeight.w800, decoration: _completed ? TextDecoration.lineThrough : null)),
          subtitle: Text(_completed
              ? '${t.code} · ${t.zoneName}\n${fmtKg(t.pickupWeightKg)} delivered${t.destinationName != null ? ' to ${t.destinationName}' : ''} · ${fmtDateTime(t.completedAt)}'
              : '${t.code} · main bin ${t.mainBinCode}\n${fmtKg(t.currentWeightKg)} · ${t.zoneName}'),
          isThreeLine: true,
          trailing: _completed ? const StatusChip('COMPLETED', dense: true) : StatusChip(t.status, dense: true),
          onTap: onTap,
        ),
      ),
    );
  }
}

class AssignmentDetailScreen extends StatefulWidget {
  const AssignmentDetailScreen({super.key, required this.id});
  final int id;

  @override
  State<AssignmentDetailScreen> createState() => _AssignmentDetailScreenState();
}

class _AssignmentDetailScreenState extends State<AssignmentDetailScreen> {
  Key _k = UniqueKey();
  void _refresh() => setState(() => _k = UniqueKey());

  @override
  Widget build(BuildContext context) {
    final repo = context.read<Repository>();
    return Scaffold(
      appBar: AppBar(title: const Text('Truck assignment')),
      body: AsyncView<MainBinRequest>(
        key: _k,
        load: () => repo.truckRequest(widget.id),
        builder: (context, t, _) => ListView(padding: const EdgeInsets.all(16), children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [Text(t.code, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 18)), const Spacer(), StatusChip(t.status)]),
                const SizedBox(height: 8),
                Text(t.collectionPointName, style: const TextStyle(fontSize: 16)),
                Text('Main bin ${t.mainBinCode} · ${t.zoneName}', style: const TextStyle(color: EcoColors.muted)),
                const SizedBox(height: 8),
                WasteChip(t.wasteType),
                const SizedBox(height: 8),
                Text('Current: ${fmtKg(t.currentWeightKg)} · ${fmtPct(t.currentFill)} full'),
                if (t.pickupWeightKg != null) Text('Picked up: ${fmtKg(t.pickupWeightKg)} at ${fmtDateTime(t.pickedUpAt)}'),
                if (t.destinationName != null) Text('Delivered to ${t.destinationName}'),
              ]),
            ),
          ),
          if (t.latitude != null && t.longitude != null) ...[
            const SizedBox(height: 12),
            ClipRRect(
              borderRadius: BorderRadius.circular(16),
              child: SizedBox(
                height: 200,
                child: FlutterMap(
                  options: MapOptions(initialCenter: LatLng(t.latitude!, t.longitude!), initialZoom: 15),
                  children: [
                    TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'rw.ecosmart.ecosmart_app'),
                    MarkerLayer(markers: [Marker(point: LatLng(t.latitude!, t.longitude!), width: 44, height: 44, child: const Icon(Icons.inventory_2, color: EcoColors.darkGreen, size: 36))]),
                  ],
                ),
              ),
            ),
          ],
          const SizedBox(height: 16),
          ..._actions(context, t, repo),
        ]),
      ),
    );
  }

  List<Widget> _actions(BuildContext context, MainBinRequest t, Repository repo) {
    switch (t.status) {
      case 'ASSIGNED':
        return [FilledButton.icon(icon: const Icon(Icons.check), label: const Text('Accept assignment'), onPressed: () async {
          await runAction(context, () => repo.driverAccept(t), success: 'Assignment accepted');
          _refresh();
        })];
      case 'ACCEPTED':
        return [FilledButton.icon(icon: const Icon(Icons.navigation_outlined), label: const Text('Start trip'), onPressed: () async {
          await runAction(context, () => repo.driverDepart(t), success: 'Trip started');
          _refresh();
        })];
      case 'ON_ROUTE':
        return [FilledButton.icon(icon: const Icon(Icons.upload_outlined), label: const Text('Confirm pickup'), onPressed: () async {
          final w = await _askWeight(context, 'Pickup weight', t.currentWeightKg);
          if (w == null || !context.mounted) return;
          await runAction(context, () => repo.pickup(t, weightKg: w < 0 ? null : w), success: 'Pickup confirmed');
          _refresh();
        })];
      case 'PICKED_UP':
        return [FilledButton.icon(icon: const Icon(Icons.factory_outlined), label: const Text('Confirm delivery'), onPressed: () async {
          final facilities = await repo.facilities();
          if (!context.mounted) return;
          final key = t.wasteType == 'PERISHABLE' ? 'accepts_perishable' : 'accepts_non_perishable';
          final options = facilities.where((f) => f[key] == true).toList();
          final chosen = await showModalBottomSheet<Map<String, dynamic>>(
            context: context,
            builder: (c) => SafeArea(
              child: ListView(shrinkWrap: true, children: [
                const ListTile(title: Text('Destination facility', style: TextStyle(fontWeight: FontWeight.w800))),
                ...options.map((f) => ListTile(leading: const Icon(Icons.factory_outlined), title: Text(f['name'] as String), subtitle: Text(humanize(f['facility_type'] as String?)),
                    onTap: () => Navigator.pop(c, f))),
              ]),
            ),
          );
          if (chosen == null || !context.mounted) return;
          final ok = await runAction(context, () => repo.deliver(t, chosen['id'] as int), success: 'Delivery confirmed – assignment completed');
          if (ok && context.mounted) {
            Navigator.pop(context); // back to Assignments: this trip is now listed as completed
          } else {
            _refresh();
          }
        })];
      default:
        return [Card(color: EcoColors.softGreen, child: ListTile(leading: const Icon(Icons.task_alt, color: EcoColors.green), title: Text(humanize(t.status))))];
    }
  }

  /// Returns the weight entered, -1 to use the sensor value, or null when cancelled.
  Future<double?> _askWeight(BuildContext context, String title, double sensor) async {
    final ctrl = TextEditingController();
    return showDialog<double>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: ctrl,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: 'Weighbridge weight (kg)', helperText: 'Leave empty to use the sensor: ${fmtKg(sensor)}'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(88, 40)),
            onPressed: () {
              if (ctrl.text.trim().isEmpty) return Navigator.pop(c, -1.0);
              final v = double.tryParse(ctrl.text.replaceAll(',', '.'));
              if (v != null && v >= 0) Navigator.pop(c, v);
            },
            child: const Text('Confirm'),
          ),
        ],
      ),
    );
  }
}

enum _StopKind { pickup, delivery, done }

class _Stop {
  _Stop(this.kind, this.point, this.title, this.subtitle, {this.trip});
  final _StopKind kind;
  final LatLng point;
  final String title;
  final String subtitle;
  final MainBinRequest? trip; // pickup/done: its assignment; delivery: a loaded trip to confirm
  int order = 0;
  double legKm = 0;
}

/// Driver route: current position → main bins to empty (nearest first) → facility to deliver to.
/// Finished pickups of today stay on the map in grey and cannot be opened.
class DriverRouteScreen extends StatefulWidget {
  const DriverRouteScreen({super.key});

  @override
  State<DriverRouteScreen> createState() => _DriverRouteScreenState();
}

class _DriverRouteScreenState extends State<DriverRouteScreen> {
  static const _distance = Distance();
  final _map = MapController();
  LatLng? _me;
  String? _locationNote;
  bool _fitted = false;

  @override
  void initState() {
    super.initState();
    _locate();
  }

  Future<void> _locate() async {
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        setState(() => _locationNote = 'Turn on location to see your position on the route.');
        return;
      }
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) perm = await Geolocator.requestPermission();
      if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
        setState(() => _locationNote = 'Location permission denied: the route starts at the first stop.');
        return;
      }
      final pos = await Geolocator.getCurrentPosition(locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 20)));
      if (!mounted) return;
      setState(() {
        _me = LatLng(pos.latitude, pos.longitude);
        _locationNote = null;
      });
    } catch (_) {
      if (mounted) setState(() => _locationNote = 'Could not get your position.');
    }
  }

  double _km(LatLng a, LatLng b) => _distance.as(LengthUnit.Meter, a, b) / 1000;

  Future<(List<_Stop>, List<_Stop>)> _load() async {
    final repo = context.read<Repository>();
    final d = await repo.dashboard();
    final active = _trips(d, 'assignments');
    final done = _trips(d, 'completed_assignments')
        .where((t) => t.latitude != null && t.longitude != null)
        .map((t) => _Stop(_StopKind.done, LatLng(t.latitude!, t.longitude!), t.collectionPointName,
            '${t.code} · completed ${fmtDateTime(t.completedAt)}', trip: t))
        .toList();

    // 1. pickups, nearest-neighbour order from the driver's position
    final pending = active.where((t) => t.status != 'PICKED_UP' && t.latitude != null && t.longitude != null).toList();
    final route = <_Stop>[];
    LatLng? cursor = _me;
    while (pending.isNotEmpty) {
      pending.sort((a, b) => cursor == null
          ? 0
          : _km(cursor, LatLng(a.latitude!, a.longitude!)).compareTo(_km(cursor, LatLng(b.latitude!, b.longitude!))));
      final t = pending.removeAt(0);
      final p = LatLng(t.latitude!, t.longitude!);
      route.add(_Stop(_StopKind.pickup, p, t.collectionPointName, '${t.code} · ${humanize(t.status)} · ${fmtKg(t.currentWeightKg)}', trip: t));
      cursor = p;
    }

    // 2. delivery: nearest facility that accepts what the truck carries (or will carry)
    final loaded = active.where((t) => t.status == 'PICKED_UP').toList();
    final types = active.map((t) => t.wasteType).toSet();
    if (types.isNotEmpty) {
      final facilities = (await repo.facilities()).where((f) => f['latitude'] != null && f['longitude'] != null).toList();
      final used = <int>{};
      for (final type in types) {
        final key = type == 'PERISHABLE' ? 'accepts_perishable' : 'accepts_non_perishable';
        final options = facilities.where((f) => f[key] == true).toList();
        if (options.isEmpty) continue;
        LatLng at(Map<String, dynamic> f) => LatLng(toDouble(f['latitude']), toDouble(f['longitude']));
        if (cursor != null) options.sort((a, b) => _km(cursor!, at(a)).compareTo(_km(cursor, at(b))));
        final f = options.first;
        if (!used.add(f['id'] as int)) continue;
        final trip = loaded.where((t) => t.wasteType == type).firstOrNull;
        route.add(_Stop(_StopKind.delivery, at(f), f['name'] as String,
            'Deliver ${humanize(type).toLowerCase()} waste${trip != null ? ' · ${trip.code} loaded' : ''}', trip: trip));
        cursor = at(f);
      }
    }

    // numbering + leg distances
    LatLng? prev = _me;
    for (var i = 0; i < route.length; i++) {
      route[i].order = i + 1;
      route[i].legKm = prev == null ? 0 : _km(prev, route[i].point);
      prev = route[i].point;
    }
    return (route, done);
  }

  void _fit(List<LatLng> points) {
    if (points.isEmpty) return;
    _map.fitCamera(CameraFit.coordinates(coordinates: points, padding: const EdgeInsets.all(56), maxZoom: 16));
  }

  Future<void> _open(_Stop s, Future<void> Function() reload) async {
    if (s.kind == _StopKind.done || s.trip == null) return; // completed stops are read-only
    await Navigator.push(context, MaterialPageRoute(builder: (_) => AssignmentDetailScreen(id: s.trip!.id)));
    reload();
  }

  Widget _marker(_Stop s) {
    final (color, child) = switch (s.kind) {
      _StopKind.pickup => (EcoColors.darkGreen, Text('${s.order}', style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800))),
      _StopKind.delivery => (EcoColors.warning, const Icon(Icons.factory, color: Colors.white, size: 18)),
      _StopKind.done => (EcoColors.gray, const Icon(Icons.check, color: Colors.white, size: 18)),
    };
    return CircleAvatar(backgroundColor: color, child: child);
  }

  @override
  Widget build(BuildContext context) => AsyncView<(List<_Stop>, List<_Stop>)>(
        key: ValueKey(_me), // re-plan when the position is known
        load: _load,
        refreshEvery: const Duration(seconds: 60),
        builder: (context, data, reload) {
          final (route, done) = data;
          if (route.isEmpty && done.isEmpty) {
            return ListView(children: [
              const EmptyState(icon: Icons.map_outlined, title: 'No pickup locations', message: 'Your active assignments and their route appear here.'),
              if (_locationNote != null) Center(child: Text(_locationNote!, style: const TextStyle(color: EcoColors.muted))),
            ]);
          }
          final line = [?_me, ...route.map((s) => s.point)];
          final all = [...line, ...done.map((s) => s.point)];
          if (!_fitted) {
            _fitted = true;
            WidgetsBinding.instance.addPostFrameCallback((_) => _fit(all));
          }
          final totalKm = route.fold<double>(0, (sum, s) => sum + s.legKm);
          final next = route.firstOrNull;
          return Column(children: [
            Expanded(
              child: Stack(children: [
                FlutterMap(
                  mapController: _map,
                  options: MapOptions(initialCenter: all.first, initialZoom: 14),
                  children: [
                    TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'rw.ecosmart.ecosmart_app'),
                    if (line.length > 1) PolylineLayer(polylines: [Polyline(points: line, strokeWidth: 5, color: EcoColors.info)]),
                    MarkerLayer(markers: [
                      for (final s in done) Marker(point: s.point, width: 30, height: 30, child: _marker(s)),
                      for (final s in route)
                        Marker(point: s.point, width: 38, height: 38, child: GestureDetector(onTap: () => _open(s, reload), child: _marker(s))),
                      if (_me != null)
                        Marker(point: _me!, width: 40, height: 40,
                            child: const Icon(Icons.navigation, color: EcoColors.info, size: 34, shadows: [Shadow(blurRadius: 4, color: Colors.white)])),
                    ]),
                  ],
                ),
                Positioned(
                  right: 12,
                  top: 12,
                  child: Column(children: [
                    FloatingActionButton.small(heroTag: 'route-fit', tooltip: 'Show whole route', onPressed: () => _fit(all), child: const Icon(Icons.zoom_out_map)),
                    const SizedBox(height: 8),
                    FloatingActionButton.small(heroTag: 'route-me', tooltip: 'My position', onPressed: () async {
                      await _locate();
                      if (_me != null) _map.move(_me!, 16);
                    }, child: const Icon(Icons.my_location)),
                  ]),
                ),
              ]),
            ),
            Material(
              elevation: 6,
              child: SafeArea(
                top: false,
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  ListTile(
                    dense: true,
                    leading: Icon(next == null ? Icons.task_alt : Icons.directions, color: next == null ? EcoColors.green : EcoColors.info),
                    title: Text(next == null ? 'All stops completed for now' : 'Next: ${next.title}', style: const TextStyle(fontWeight: FontWeight.w800)),
                    subtitle: Text([
                      if (next != null && _me != null) '${next.legKm.toStringAsFixed(1)} km away',
                      if (route.isNotEmpty) '${route.length} stop${route.length == 1 ? '' : 's'}${_me != null ? ' · ${totalKm.toStringAsFixed(1)} km total' : ''}',
                      if (done.isNotEmpty) '${done.length} completed today',
                      ?_locationNote,
                    ].join(' · ')),
                  ),
                  SizedBox(
                    height: 112,
                    child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.fromLTRB(12, 0, 12, 12), children: [
                      for (final s in [...route, ...done])
                        SizedBox(
                          width: 250,
                          child: Card(
                            color: s.kind == _StopKind.done ? const Color(0xFFF3F4F6) : null,
                            child: ListTile(
                              enabled: s.kind != _StopKind.done && s.trip != null,
                              onTap: () {
                                _map.move(s.point, 16);
                                _open(s, reload);
                              },
                              leading: SizedBox(width: 34, height: 34, child: _marker(s)),
                              title: Text(s.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w700)),
                              subtitle: Text(
                                  '${s.subtitle}${s.kind != _StopKind.done && _me != null ? '\n${s.legKm.toStringAsFixed(1)} km from previous stop' : ''}',
                                  maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12)),
                            ),
                          ),
                        ),
                    ]),
                  ),
                ]),
              ),
            ),
          ]);
        },
      );
}

class TripHistoryScreen extends StatelessWidget {
  const TripHistoryScreen({super.key});

  @override
  Widget build(BuildContext context) => AsyncView<List<MainBinRequest>>(
        load: () => context.read<Repository>().truckRequests(query: {'status': 'COMPLETED'}),
        builder: (context, items, _) {
          final total = items.fold<double>(0, (s, t) => s + (t.pickupWeightKg ?? 0));
          return ListView(padding: const EdgeInsets.all(16), children: [
            Row(children: [
              Expanded(child: KpiTile(label: 'Trips', value: '${items.length}', icon: Icons.local_shipping)),
              const SizedBox(width: 10),
              Expanded(child: KpiTile(label: 'Transported', value: fmtKg(total), icon: Icons.scale_outlined, color: EcoColors.info)),
            ]),
            const SizedBox(height: 12),
            if (items.isEmpty) const EmptyState(icon: Icons.history, title: 'No completed trips yet'),
            ...items.map((t) => Card(
                  child: ListTile(
                    leading: const Icon(Icons.task_alt, color: EcoColors.green),
                    title: Text('${t.code} · ${fmtKg(t.pickupWeightKg)}'),
                    subtitle: Text('${t.collectionPointName} → ${t.destinationName ?? '—'}\n${fmtDateTime(t.completedAt)}'),
                    isThreeLine: true,
                  ),
                )),
          ]);
        },
      );
}
