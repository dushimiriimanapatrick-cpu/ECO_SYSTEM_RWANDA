import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/config.dart';
import '../../core/theme.dart';
import '../../providers/auth_provider.dart';
import '../../services/api_client.dart';
import '../../widgets/common.dart';
import 'auth_screens.dart';
import 'onboarding_screen.dart';
import 'server_settings_sheet.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _form = GlobalKey<FormState>();
  final _user = TextEditingController();
  final _pass = TextEditingController();
  bool _busy = false;
  bool _obscure = true;
  String? _error;
  bool _networkError = false;

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
      _networkError = false;
    });
    try {
      await context.read<AuthProvider>().login(_user.text, _pass.text);
      // The root (splash) now shows the home screen: close welcome/login pages above it.
      if (mounted) Navigator.of(context).popUntil((r) => r.isFirst);
    } on ApiException catch (e) {
      setState(() {
        _networkError = e.isNetwork;
        _error = e.message.contains('No active account') ? 'Incorrect username or password, or the account is suspended.' : e.message;
      });
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _serverSettings() async {
    if (await showServerSettings(context) == true && mounted) {
      setState(() {
        _error = null;
        _networkError = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(
          backgroundColor: Colors.transparent,
          foregroundColor: EcoColors.darkGreen,
          actions: [IconButton(tooltip: 'Server settings', icon: const Icon(Icons.dns_outlined), onPressed: _serverSettings)],
        ),
        body: SafeArea(
          top: false,
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(24, 0, 24, 24),
              child: Form(
                key: _form,
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  const Center(child: EcoLogo(size: 84)),
                  const SizedBox(height: 14),
                  const Center(child: EcoWordmark(size: 24)),
                  const SizedBox(height: 18),
                  const Text('Welcome back', textAlign: TextAlign.center, style: TextStyle(fontSize: 24, fontWeight: FontWeight.w800)),
                  const Text('Sign in with the account given by your administrator', textAlign: TextAlign.center, style: TextStyle(color: EcoColors.muted)),
                  const SizedBox(height: 24),
                  if (_error != null)
                    Container(
                      margin: const EdgeInsets.only(bottom: 16),
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(color: EcoColors.danger.withValues(alpha: 0.08), borderRadius: BorderRadius.circular(12)),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Icon(_networkError ? Icons.wifi_off : Icons.error_outline, color: EcoColors.danger),
                          const SizedBox(width: 8),
                          Expanded(child: Text(_error!)),
                        ]),
                        if (_networkError)
                          Align(
                            alignment: Alignment.centerRight,
                            child: TextButton.icon(onPressed: _serverSettings, icon: const Icon(Icons.dns_outlined), label: const Text('Change server address')),
                          ),
                      ]),
                    ),
                  TextFormField(
                    controller: _user,
                    textInputAction: TextInputAction.next,
                    autofillHints: const [AutofillHints.username],
                    decoration: const InputDecoration(labelText: 'Username', prefixIcon: Icon(Icons.person_outline)),
                    validator: (v) => v == null || v.trim().isEmpty ? 'Enter your username' : null,
                  ),
                  const SizedBox(height: 14),
                  TextFormField(
                    controller: _pass,
                    obscureText: _obscure,
                    autofillHints: const [AutofillHints.password],
                    onFieldSubmitted: (_) => _submit(),
                    decoration: InputDecoration(
                      labelText: 'Password',
                      prefixIcon: const Icon(Icons.lock_outline),
                      suffixIcon: IconButton(
                        tooltip: _obscure ? 'Show password' : 'Hide password',
                        icon: Icon(_obscure ? Icons.visibility : Icons.visibility_off),
                        onPressed: () => setState(() => _obscure = !_obscure),
                      ),
                    ),
                    validator: (v) => v == null || v.isEmpty ? 'Enter your password' : null,
                  ),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton(
                      onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const ForgotPasswordScreen())),
                      child: const Text('Forgot password?'),
                    ),
                  ),
                  FilledButton(
                    onPressed: _busy ? null : _submit,
                    child: _busy ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2.5)) : const Text('Sign in'),
                  ),
                  const SizedBox(height: 12),
                  // Households cannot sign up here: their account is created with their bin by the zone manager/admin.
                  Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(color: EcoColors.softGreen, borderRadius: BorderRadius.circular(12)),
                    child: const Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Icon(Icons.info_outline, color: EcoColors.darkGreen, size: 20),
                      SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'New household? Your account is created by your zone manager or administrator when your bin is '
                          'delivered. They give you your username and first password.',
                          style: TextStyle(fontSize: 13, color: EcoColors.darkGreen),
                        ),
                      ),
                    ]),
                  ),
                  const SizedBox(height: 8),
                  Center(
                    child: TextButton.icon(
                      onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const OnboardingScreen())),
                      icon: const Icon(Icons.info_outline, size: 18),
                      label: const Text('How ECO SMART works'),
                    ),
                  ),
                  Center(
                    child: TextButton.icon(
                      onPressed: _serverSettings,
                      icon: const Icon(Icons.dns_outlined, size: 16),
                      label: Text('Server: ${AppConfig.apiBaseUrl}', style: const TextStyle(fontSize: 12)),
                    ),
                  ),
                ]),
              ),
            ),
          ),
        ),
      );
}
