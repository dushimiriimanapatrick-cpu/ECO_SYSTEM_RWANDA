import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/formatters.dart';
import '../../core/theme.dart';
import '../../models/collection.dart';
import '../../providers/auth_provider.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';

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
                            final collectors = await repo.zoneCollectors(r.zoneId);
                            if (!context.mounted) return;
                            final chosen = await showModalBottomSheet<int>(
                              context: context,
                              builder: (c) => SafeArea(
                                child: ListView(shrinkWrap: true, children: [
                                  const ListTile(title: Text('Assign collector', style: TextStyle(fontWeight: FontWeight.w800))),
                                  if (collectors.isEmpty) const ListTile(title: Text('No collector assigned to this zone')),
                                  ...collectors.map((col) => ListTile(leading: const Icon(Icons.person), title: Text(col['name'] as String),
                                      subtitle: Text(col['phone_number'] as String? ?? ''), onTap: () => Navigator.pop(c, col['id'] as int))),
                                ]),
                              ),
                            );
                            if (chosen == null || !context.mounted) return;
                            await runAction(context, () => repo.assign(r, chosen), success: 'Collector assigned');
                            reload();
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
