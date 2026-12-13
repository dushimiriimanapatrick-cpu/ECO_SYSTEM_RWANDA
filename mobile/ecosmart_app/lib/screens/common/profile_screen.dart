import 'dart:async';

import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart';
import 'package:provider/provider.dart';

import '../../core/config.dart';
import '../../core/formatters.dart';
import '../../core/theme.dart';
import '../../models/user.dart';
import '../../providers/auth_provider.dart';
import '../../services/offline_queue.dart';
import '../../services/push_service.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';
import 'auth_screens.dart';

/// Profile, settings, offline sync status, help & support.
class ProfileScreen extends StatelessWidget {
  const ProfileScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider>();
    final user = auth.user!;
    final queue = context.watch<OfflineQueue>();
    return ListView(padding: const EdgeInsets.all(16), children: [
      Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(children: [
            CircleAvatar(radius: 30, backgroundColor: EcoColors.green, child: Text(user.fullName.isNotEmpty ? user.fullName[0].toUpperCase() : '?',
                style: const TextStyle(color: Colors.white, fontSize: 24, fontWeight: FontWeight.w800))),
            const SizedBox(width: 16),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(user.fullName, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                Text('${roleLabel(user.role)} · @${user.username}', style: const TextStyle(color: EcoColors.muted)),
                if (user.zones.isNotEmpty) Text(user.zones.map((z) => z.name).join(', '), style: const TextStyle(fontSize: 12)),
                if (user.households.isNotEmpty) Text(user.households.map((h) => '${h['name']} (${h['code']})').join(', '), style: const TextStyle(fontSize: 12)),
              ]),
            ),
          ]),
        ),
      ),
      const SectionTitle('Account'),
      Card(
        child: Column(children: [
          ListTile(leading: const Icon(Icons.edit_outlined), title: const Text('Edit profile'), trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const EditProfileScreen()))),
          const Divider(height: 1),
          ListTile(leading: const Icon(Icons.key_outlined), title: const Text('Change password'), trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const ChangePasswordScreen()))),
        ]),
      ),
      const SectionTitle('Settings'),
      Card(
        child: Column(children: [
          SwitchListTile(
            secondary: const Icon(Icons.notifications_active_outlined),
            title: const Text('Push notifications'),
            subtitle: Text(context.read<PushService>().available ? 'Firebase connected' : 'Firebase not configured – in-app notifications only'),
            value: user.pushEnabled,
            onChanged: (v) => runAction(context, () async {
              await auth.updateProfile({'profile': {'receive_push_notifications': v}});
              return true;
            }, success: 'Saved'),
          ),
          if (user.canShareLocation) ...[
            const Divider(height: 1),
            SwitchListTile(
              secondary: const Icon(Icons.my_location),
              title: const Text('Share my location while on duty'),
              subtitle: const Text('Supervisors see your position on the map. Off by default.'),
              value: user.locationSharing,
              onChanged: (v) async {
                if (v) {
                  final perm = await Geolocator.requestPermission();
                  if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
                    if (context.mounted) showMessage(context, 'Location permission denied.', error: true);
                    return;
                  }
                }
                if (!context.mounted) return;
                final repo = context.read<Repository>();
                await runAction(context, () async {
                  await auth.updateProfile({'profile': {'location_sharing_enabled': v}});
                  if (v) {
                    await LocationReporter.reportOnce(repo);
                    LocationReporter.startPeriodic(repo);
                  } else {
                    LocationReporter.stop();
                  }
                  return true;
                }, success: v ? 'Location sharing on' : 'Location sharing off');
              },
            ),
          ],
        ]),
      ),
      const SectionTitle('Offline sync'),
      Card(
        child: Column(children: [
          ListTile(
            leading: Icon(queue.online ? Icons.cloud_done_outlined : Icons.cloud_off, color: queue.online ? EcoColors.green : EcoColors.warning),
            title: Text(queue.online ? 'Online' : 'Offline'),
            subtitle: Text('${queue.pendingCount} pending · ${queue.failedCount} failed · last sync ${timeAgo(queue.lastSync)}'),
            trailing: queue.syncing
                ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2))
                : IconButton(tooltip: 'Sync now', icon: const Icon(Icons.sync), onPressed: queue.sync),
          ),
          ...queue.items.map((a) => ListTile(
                dense: true,
                leading: Icon(a.state == 'FAILED' ? Icons.error_outline : Icons.schedule, color: a.state == 'FAILED' ? EcoColors.danger : EcoColors.warning),
                title: Text(a.label),
                subtitle: Text(a.state == 'FAILED' ? (a.error ?? 'Failed') : 'Recorded ${fmtDateTime(a.createdAt)}'),
                trailing: a.state == 'FAILED'
                    ? Row(mainAxisSize: MainAxisSize.min, children: [
                        IconButton(tooltip: 'Retry', icon: const Icon(Icons.refresh), onPressed: () => queue.retry(a)),
                        IconButton(
                          tooltip: 'Discard',
                          icon: const Icon(Icons.delete_outline),
                          onPressed: () async {
                            if (await confirm(context, 'Discard action?', 'This action will not be sent to the server.', ok: 'Discard', danger: true)) {
                              queue.discard(a);
                            }
                          },
                        ),
                      ])
                    : null,
              )),
        ]),
      ),
      const SectionTitle('Help & support'),
      Card(
        child: Column(children: [
          ListTile(leading: const Icon(Icons.help_outline), title: const Text('How it works'), trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => HelpScreen(role: user.role)))),
          const Divider(height: 1),
          const ListTile(leading: Icon(Icons.mail_outline), title: Text('E-mail'), subtitle: Text(AppConfig.supportEmail)),
          const Divider(height: 1),
          const ListTile(leading: Icon(Icons.phone_outlined), title: Text('Phone'), subtitle: Text(AppConfig.supportPhone)),
        ]),
      ),
      const SizedBox(height: 20),
      OutlinedButton.icon(
        style: OutlinedButton.styleFrom(foregroundColor: EcoColors.danger),
        icon: const Icon(Icons.logout),
        label: const Text('Sign out'),
        onPressed: () async {
          final pending = queue.pendingCount;
          final msg = pending > 0 ? '$pending action(s) are not synced yet and stay on this phone.' : 'You will need to sign in again.';
          if (await confirm(context, 'Sign out?', msg, ok: 'Sign out', danger: true)) {
            await auth.logout();
          }
        },
      ),
      const SizedBox(height: 12),
      const Center(child: Text('ECOSMART RWANDA · v1.0.0', style: TextStyle(color: EcoColors.muted, fontSize: 12))),
    ]);
  }
}

class EditProfileScreen extends StatefulWidget {
  const EditProfileScreen({super.key});

  @override
  State<EditProfileScreen> createState() => _EditProfileScreenState();
}

class _EditProfileScreenState extends State<EditProfileScreen> {
  final _form = GlobalKey<FormState>();
  late final TextEditingController _email;
  late final TextEditingController _phone;

  @override
  void initState() {
    super.initState();
    final u = context.read<AuthProvider>().user!;
    _email = TextEditingController(text: u.email);
    _phone = TextEditingController(text: u.phone);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Edit profile')),
        body: Form(
          key: _form,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            TextFormField(controller: _email, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'E-mail'),
                validator: (v) => v != null && v.isNotEmpty && !v.contains('@') ? 'Invalid e-mail' : null),
            const SizedBox(height: 12),
            TextFormField(controller: _phone, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Phone number')),
            const SizedBox(height: 8),
            const Text('Your name and role are managed by the administrator.', style: TextStyle(color: EcoColors.muted, fontSize: 12)),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: () async {
                if (!_form.currentState!.validate()) return;
                final ok = await runAction(context, () async {
                  await context.read<AuthProvider>().updateProfile({'email': _email.text.trim(), 'phone_number': _phone.text.trim()});
                  return true;
                }, success: 'Profile updated');
                if (ok && context.mounted) Navigator.pop(context);
              },
              child: const Text('Save'),
            ),
          ]),
        ),
      );
}

/// Sends the current position when the user has opted in (collectors and drivers).
class LocationReporter {
  static Future<void> reportOnce(Repository repo) async {
    if (!await Geolocator.isLocationServiceEnabled()) return;
    final pos = await Geolocator.getCurrentPosition(locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 20)));
    await repo.shareLocation(pos.latitude, pos.longitude);
  }

  static Timer? _timer;

  static void startPeriodic(Repository repo, {Duration every = const Duration(minutes: 2)}) {
    _timer?.cancel();
    _timer = Timer.periodic(every, (_) => reportOnce(repo).catchError((_) {}));
  }

  static void stop() => _timer?.cancel();
}

class HelpScreen extends StatelessWidget {
  const HelpScreen({super.key, required this.role});
  final UserRole role;

  List<(String, String)> get _topics {
    switch (role) {
      case UserRole.household:
        return const [
          ('Your bins', 'You have a perishable bin (food, garden waste) and a non-perishable bin (plastic, glass, metal, paper). Their sensors report weight and fill level.'),
          ('Collection', 'When a bin is full, a collection request is created automatically and a collector is assigned. You can also request an extra pickup from the bin screen.'),
          ('Problems', 'Use Requests to report a missed collection, a damaged bin or a sensor problem.'),
        ];
      case UserRole.wasteCollector:
        return const [
          ('Tasks', 'Accept a task, tap "On the way", then confirm collection at the household (scan the bin QR code when available).'),
          ('Transfer', 'After collecting, transfer the waste to a main bin of the SAME category in your zone.'),
          ('No network?', 'Confirmations and transfers are saved on the phone with the original time and sent automatically when you are back online. They are never sent twice.'),
        ];
      case UserRole.driver:
        return const [
          ('Assignments', 'Accept the assignment, start the trip, confirm pickup at the main bin, then confirm delivery at the facility.'),
          ('Weights', 'Enter the weighbridge weight when available; otherwise the main bin sensor weight is used.'),
        ];
      case UserRole.mainBinManager:
        return const [
          ('Main bins', 'You are alerted when a main bin is almost full or full. Request a truck from the bin screen; an administrator assigns the truck and driver.'),
        ];
      default:
        return const [
          ('Overview', 'Monitor zones, bins, sensors and collections. Assign collectors to pending requests and follow up delayed collections.'),
          ('Full features', 'Registration, reports and settings are available in the web dashboard.'),
        ];
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Help')),
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: _topics
              .map((t) => Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Card(child: ExpansionTile(title: Text(t.$1, style: const TextStyle(fontWeight: FontWeight.w700)),
                        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16), children: [Text(t.$2)])),
                  ))
              .toList(),
        ),
      );
}
