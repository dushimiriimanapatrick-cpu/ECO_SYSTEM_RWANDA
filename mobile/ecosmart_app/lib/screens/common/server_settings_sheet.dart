import 'package:flutter/material.dart';

import '../../core/config.dart';
import '../../core/theme.dart';
import '../../services/server_settings.dart';

/// Bottom sheet to change the ECOSMART server address and test the connection.
Future<bool?> showServerSettings(BuildContext context) => showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => const _ServerSettingsSheet(),
    );

class _ServerSettingsSheet extends StatefulWidget {
  const _ServerSettingsSheet();

  @override
  State<_ServerSettingsSheet> createState() => _ServerSettingsSheetState();
}

class _ServerSettingsSheetState extends State<_ServerSettingsSheet> {
  final _url = TextEditingController(text: AppConfig.apiBaseUrl);
  bool _testing = false;
  ConnectionCheck? _result;

  Future<void> _test() async {
    setState(() {
      _testing = true;
      _result = null;
    });
    final r = await ServerSettings.test(_url.text);
    if (mounted) {
      setState(() {
        _testing = false;
        _result = r;
      });
    }
  }

  Future<void> _save() async {
    await ServerSettings.save(_url.text);
    if (mounted) Navigator.pop(context, true);
  }

  @override
  Widget build(BuildContext context) => Padding(
        padding: EdgeInsets.fromLTRB(20, 0, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
        child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            const Text('Server address', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
            const SizedBox(height: 6),
            const Text(
              'Real phone: use your computer\'s Wi-Fi IP address, e.g. http://192.168.1.20:8000 '
              '(run "ipconfig" on the computer). Android emulator: http://10.0.2.2:8000.',
              style: TextStyle(color: EcoColors.muted),
            ),
            const SizedBox(height: 16),
            TextField(
              controller: _url,
              keyboardType: TextInputType.url,
              autocorrect: false,
              decoration: const InputDecoration(labelText: 'Server URL', prefixIcon: Icon(Icons.dns_outlined), hintText: 'http://192.168.1.20:8000'),
              onChanged: (_) => setState(() => _result = null),
            ),
            const SizedBox(height: 12),
            if (_result != null)
              Container(
                margin: const EdgeInsets.only(bottom: 12),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: (_result!.ok ? EcoColors.green : EcoColors.danger).withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Icon(_result!.ok ? Icons.check_circle : Icons.error_outline, color: _result!.ok ? EcoColors.green : EcoColors.danger),
                  const SizedBox(width: 8),
                  Expanded(child: Text(_result!.message)),
                ]),
              ),
            OutlinedButton.icon(
              onPressed: _testing ? null : _test,
              icon: _testing ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.wifi_tethering),
              label: const Text('Test connection'),
            ),
            const SizedBox(height: 10),
            FilledButton(onPressed: _save, child: const Text('Save')),
            TextButton(
              onPressed: () async {
                await ServerSettings.reset();
                if (context.mounted) Navigator.pop(context, true);
              },
              child: Text('Reset to default (${AppConfig.defaultApiBaseUrl})'),
            ),
          ]),
        ),
      );
}
