import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart';
import 'package:provider/provider.dart';

import '../../core/theme.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';

/// "Your home" details sent with a household registration (sign-up and corrections).
class HomeDetails {
  HomeDetails({String name = '', String address = '', String notes = '', this.zone, this.latitude, this.longitude})
      : name = TextEditingController(text: name),
        address = TextEditingController(text: address),
        notes = TextEditingController(text: notes);

  factory HomeDetails.fromRegistration(Map<String, dynamic>? r) => HomeDetails(
        name: (r?['household_name'] as String?) ?? '',
        address: (r?['address_line'] as String?) ?? '',
        notes: (r?['notes'] as String?) ?? '',
        zone: r?['zone'] as int?,
        latitude: double.tryParse('${r?['latitude'] ?? ''}'),
        longitude: double.tryParse('${r?['longitude'] ?? ''}'),
      );

  final TextEditingController name;
  final TextEditingController address;
  final TextEditingController notes;
  int? zone;
  double? latitude;
  double? longitude;

  bool get hasLocation => latitude != null && longitude != null;

  Map<String, dynamic> toJson() => {
        'household_name': name.text.trim(),
        'address_line': address.text.trim(),
        'notes': notes.text.trim(),
        'zone': zone,
        'latitude': latitude?.toStringAsFixed(6),
        'longitude': longitude?.toStringAsFixed(6),
      };

  void dispose() {
    name.dispose();
    address.dispose();
    notes.dispose();
  }
}

/// Household name, zone, address and GPS location: used on the sign-up screen and to correct a registration.
class HomeDetailsFields extends StatefulWidget {
  const HomeDetailsFields({super.key, required this.details});
  final HomeDetails details;

  @override
  State<HomeDetailsFields> createState() => _HomeDetailsFieldsState();
}

class _HomeDetailsFieldsState extends State<HomeDetailsFields> {
  late Future<List<Map<String, dynamic>>> _zones;
  bool _locating = false;

  HomeDetails get d => widget.details;

  @override
  void initState() {
    super.initState();
    _zones = context.read<Repository>().registrationZones();
  }

  Future<void> _locate() async {
    setState(() => _locating = true);
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        if (mounted) showMessage(context, 'Turn on location (GPS) on your phone, then try again.', warning: true);
        return;
      }
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) perm = await Geolocator.requestPermission();
      if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
        if (mounted) showMessage(context, 'Location permission denied. You can type your address instead.', error: true);
        return;
      }
      final pos = await Geolocator.getCurrentPosition(
          locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 25)));
      if (pos.latitude < -3 || pos.latitude > -1 || pos.longitude < 28.8 || pos.longitude > 31) {
        if (mounted) showMessage(context, 'This location is outside Rwanda. Stand at your home and try again.', error: true);
        return;
      }
      setState(() {
        d.latitude = pos.latitude;
        d.longitude = pos.longitude;
      });
    } catch (e) {
      if (mounted) showMessage(context, 'Could not get your location: $e', error: true);
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        TextFormField(
          controller: d.name,
          decoration: const InputDecoration(labelText: 'Household name', hintText: 'e.g. Uwase family', prefixIcon: Icon(Icons.home_outlined)),
          validator: (v) => v == null || v.trim().isEmpty ? 'Required' : null,
        ),
        const SizedBox(height: 12),
        FutureBuilder<List<Map<String, dynamic>>>(
          future: _zones,
          builder: (context, snap) {
            final zones = snap.data ?? const [];
            final known = zones.any((z) => z['id'] == d.zone);
            return DropdownButtonFormField<int?>(
              key: ValueKey('zones-${zones.length}'),
              initialValue: known ? d.zone : null,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: 'Collection zone',
                prefixIcon: const Icon(Icons.map_outlined),
                helperText: snap.hasError ? 'Zones could not be loaded – the administrator will choose it.' : 'Not sure? Leave "I don\'t know".',
              ),
              items: [
                const DropdownMenuItem<int?>(value: null, child: Text("I don't know (find it from my location)")),
                for (final z in zones)
                  DropdownMenuItem<int?>(
                    value: z['id'] as int,
                    child: Text(z['district'] == null ? '${z['name']}' : '${z['name']} · ${z['district']}', overflow: TextOverflow.ellipsis),
                  ),
              ],
              onChanged: (v) => d.zone = v,
            );
          },
        ),
        const SizedBox(height: 12),
        TextFormField(
          controller: d.address,
          decoration: const InputDecoration(
              labelText: 'House number, street or landmark', hintText: 'e.g. KG 11 Ave, house 5, near the church', prefixIcon: Icon(Icons.signpost_outlined)),
          validator: (v) => (v == null || v.trim().isEmpty) && !d.hasLocation ? 'Give your address or use your location below' : null,
        ),
        const SizedBox(height: 12),
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: EcoColors.softGreen, borderRadius: BorderRadius.circular(12)),
          child: Row(children: [
            Icon(d.hasLocation ? Icons.where_to_vote : Icons.location_searching, color: EcoColors.darkGreen),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                d.hasLocation
                    ? 'Location saved: ${d.latitude!.toStringAsFixed(5)}, ${d.longitude!.toStringAsFixed(5)}'
                    : 'Standing at home? Share your location so the collector finds you easily.',
                style: const TextStyle(fontSize: 13),
              ),
            ),
            const SizedBox(width: 8),
            _locating
                ? const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2))
                : TextButton.icon(
                    onPressed: _locate,
                    icon: const Icon(Icons.my_location),
                    label: Text(d.hasLocation ? 'Update' : 'Use my location'),
                  ),
          ]),
        ),
        const SizedBox(height: 12),
        TextFormField(
          controller: d.notes,
          maxLines: 2,
          decoration: const InputDecoration(labelText: 'Anything else that helps us find you (optional)', prefixIcon: Icon(Icons.notes)),
        ),
      ]);
}

/// Shown on the household home until the household is approved.
class RegistrationStatusCard extends StatelessWidget {
  const RegistrationStatusCard({super.key, required this.registration, required this.onChanged});
  final Map<String, dynamic>? registration;
  final VoidCallback onChanged;

  Future<void> _edit(BuildContext context) async {
    final changed = await Navigator.push<bool>(context, MaterialPageRoute(builder: (_) => EditRegistrationScreen(registration: registration)));
    if (changed == true) onChanged();
  }

  @override
  Widget build(BuildContext context) {
    final r = registration;
    final status = r?['status'] as String?;
    if (r == null) {
      return CalloutCard(
        color: EcoColors.info, icon: Icons.home_work_outlined, title: 'Tell us where you live',
        message: 'Send your home details. An administrator approves your household and creates your two smart bins.',
        action: 'Add my home', onAction: () => _edit(context),
      );
    }
    if (status == 'REJECTED') {
      return CalloutCard(
        color: EcoColors.danger, icon: Icons.error_outline, title: 'Registration needs changes',
        message: '${r['rejection_reason'] ?? ''}\nCorrect your details and send them again.',
        action: 'Correct and resend', onAction: () => _edit(context),
      );
    }
    final where = [r['zone_name'], r['address_line']].where((e) => e != null && '$e'.isNotEmpty).join(' · ');
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Row(children: [
            Icon(Icons.hourglass_top, color: EcoColors.warning),
            SizedBox(width: 8),
            Expanded(child: Text('Waiting for approval', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16))),
          ]),
          const SizedBox(height: 8),
          Text('${r['household_name'] ?? ''}${r['code'] == null ? '' : '  ·  ${r['code']}'}', style: const TextStyle(fontWeight: FontWeight.w700)),
          if (where.isNotEmpty) Text(where, style: const TextStyle(color: EcoColors.muted)),
          Text(r['latitude'] == null ? 'No GPS location yet' : 'GPS location shared', style: const TextStyle(color: EcoColors.muted, fontSize: 12)),
          const SizedBox(height: 10),
          const Text(
            'An administrator will create your household and your perishable and non-perishable bins. '
            'You will get a notification. After that, full bins are collected automatically.',
            style: TextStyle(fontSize: 13),
          ),
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(onPressed: () => _edit(context), icon: const Icon(Icons.edit_outlined), label: const Text('Edit my details')),
          ),
        ]),
      ),
    );
  }
}

/// Correct (or add) the home details of a registration and send it again.
class EditRegistrationScreen extends StatefulWidget {
  const EditRegistrationScreen({super.key, this.registration});
  final Map<String, dynamic>? registration;

  @override
  State<EditRegistrationScreen> createState() => _EditRegistrationScreenState();
}

class _EditRegistrationScreenState extends State<EditRegistrationScreen> {
  final _form = GlobalKey<FormState>();
  late final HomeDetails _details = HomeDetails.fromRegistration(widget.registration);

  @override
  void dispose() {
    _details.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    if (!_form.currentState!.validate()) return;
    final repo = context.read<Repository>();
    final ok = await runAction(context, () => repo.updateRegistration(_details.toJson()), success: 'Sent. An administrator will review it.');
    if (ok && mounted) Navigator.pop(context, true);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('My home')),
        body: Form(
          key: _form,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            HomeDetailsFields(details: _details),
            const SizedBox(height: 16),
            FilledButton.icon(onPressed: _send, icon: const Icon(Icons.send), label: const Text('Send for approval')),
          ]),
        ),
      );
}
