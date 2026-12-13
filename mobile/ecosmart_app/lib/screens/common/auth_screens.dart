import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/theme.dart';
import '../../providers/auth_provider.dart';
import '../../widgets/common.dart';
import '../household/registration_screens.dart';

String? _required(String? v) => v == null || v.trim().isEmpty ? 'Required' : null;
String? _password(String? v) {
  if (v == null || v.length < 8) return 'At least 8 characters';
  if (RegExp(r'^\d+$').hasMatch(v)) return 'Cannot be only numbers';
  return null;
}

class RegisterScreen extends StatefulWidget {
  const RegisterScreen({super.key});

  @override
  State<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> {
  final _form = GlobalKey<FormState>();
  final _c = {for (final k in ['username', 'first_name', 'last_name', 'email', 'phone_number', 'password', 'confirm']) k: TextEditingController()};
  final _home = HomeDetails();
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    // suggest "<last name> family" until the person types a household name
    _c['last_name']!.addListener(() {
      final last = _c['last_name']!.text.trim();
      if (_home.name.text.isEmpty || _home.name.text.endsWith(' family')) _home.name.text = last.isEmpty ? '' : '$last family';
    });
  }

  @override
  void dispose() {
    for (final c in _c.values) {
      c.dispose();
    }
    _home.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      final res = await context.read<AuthProvider>().register({
        for (final e in _c.entries) if (e.key != 'confirm') e.key: e.value.text.trim(),
        ..._home.toJson(),
      });
      if (!mounted) return;
      final ready = res['registration_status'] == 'APPROVED';
      await showDialog(
        context: context,
        builder: (c) => AlertDialog(
          icon: Icon(ready ? Icons.check_circle : Icons.hourglass_top, color: ready ? EcoColors.green : EcoColors.warning, size: 44),
          title: Text(ready ? 'Your bins are ready' : 'Registration sent'),
          content: Text((res['detail'] as String?) ??
              'Your account is created and you can sign in now. Your two smart bins are created as soon as your zone is confirmed.'),
          actions: [FilledButton(style: FilledButton.styleFrom(minimumSize: const Size(88, 40)), onPressed: () => Navigator.pop(c), child: const Text('OK'))],
        ),
      );
      if (mounted) Navigator.pop(context);
    } catch (e) {
      if (mounted) showMessage(context, e.toString(), error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _field(String key, String label, {TextInputType? type, bool obscure = false, String? Function(String?)? validator, IconData? icon}) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: TextFormField(
          controller: _c[key],
          keyboardType: type,
          obscureText: obscure,
          decoration: InputDecoration(labelText: label, prefixIcon: icon == null ? null : Icon(icon)),
          validator: validator,
        ),
      );

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Create account')),
        body: Form(
          key: _form,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            const Text('Household account', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
            const Text('Staff accounts are created by administrators.', style: TextStyle(color: EcoColors.muted)),
            const SizedBox(height: 20),
            _field('username', 'Username', validator: _required, icon: Icons.person_outline),
            Row(children: [
              Expanded(child: _field('first_name', 'First name', validator: _required)),
              const SizedBox(width: 12),
              Expanded(child: _field('last_name', 'Last name', validator: _required)),
            ]),
            _field('email', 'E-mail (for password reset)', type: TextInputType.emailAddress, icon: Icons.mail_outline,
                validator: (v) => v != null && v.isNotEmpty && !v.contains('@') ? 'Invalid e-mail' : null),
            _field('phone_number', 'Phone number', type: TextInputType.phone, validator: _required, icon: Icons.phone_outlined),
            _field('password', 'Password', obscure: true, validator: _password, icon: Icons.lock_outline),
            _field('confirm', 'Confirm password', obscure: true, icon: Icons.lock_outline,
                validator: (v) => v != _c['password']!.text ? 'Passwords do not match' : null),
            const SizedBox(height: 12),
            const Text('Your home', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
            const Text('Where should the collector come? This is checked by an administrator before your bins are created.',
                style: TextStyle(color: EcoColors.muted)),
            const SizedBox(height: 12),
            HomeDetailsFields(details: _home),
            const SizedBox(height: 16),
            FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Sending…' : 'Create account and register my home')),
          ]),
        ),
      );
}

class ForgotPasswordScreen extends StatefulWidget {
  const ForgotPasswordScreen({super.key});

  @override
  State<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends State<ForgotPasswordScreen> {
  final _email = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  bool get _validEmail => RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(_email.text.trim());

  Future<void> _send() async {
    if (!_validEmail) {
      showMessage(context, 'Enter the e-mail address of your account.', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await context.read<AuthProvider>().requestPasswordReset(_email.text);
      if (!mounted) return;
      showMessage(context, 'If this e-mail is registered, a 6-digit code has been sent. Check your inbox and spam folder.');
      Navigator.pushReplacement(context, MaterialPageRoute(builder: (_) => ResetPasswordScreen(email: _email.text.trim())));
    } catch (e) {
      if (mounted) showMessage(context, e.toString(), error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Forgot password')),
        body: ListView(padding: const EdgeInsets.all(20), children: [
          const Icon(Icons.lock_reset, size: 56, color: EcoColors.green),
          const SizedBox(height: 12),
          const Text('Enter the e-mail address of your account. We will send you a 6-digit code to choose a new password.',
              style: TextStyle(color: EcoColors.muted), textAlign: TextAlign.center),
          const SizedBox(height: 20),
          TextField(
            controller: _email,
            keyboardType: TextInputType.emailAddress,
            autofillHints: const [AutofillHints.email],
            textInputAction: TextInputAction.send,
            onSubmitted: (_) => _busy ? null : _send(),
            decoration: const InputDecoration(labelText: 'E-mail', prefixIcon: Icon(Icons.mail_outline)),
          ),
          const SizedBox(height: 16),
          FilledButton(onPressed: _busy ? null : _send, child: Text(_busy ? 'Sending…' : 'Send code')),
          TextButton(
            onPressed: () => Navigator.pushReplacement(context, MaterialPageRoute(builder: (_) => ResetPasswordScreen(email: _email.text.trim()))),
            child: const Text('I already have a code'),
          ),
        ]),
      );
}

class ResetPasswordScreen extends StatefulWidget {
  const ResetPasswordScreen({super.key, this.email = ''});
  final String email;

  @override
  State<ResetPasswordScreen> createState() => _ResetPasswordScreenState();
}

class _ResetPasswordScreenState extends State<ResetPasswordScreen> {
  final _form = GlobalKey<FormState>();
  late final _email = TextEditingController(text: widget.email);
  final _code = TextEditingController();
  final _pass = TextEditingController();
  final _confirm = TextEditingController();
  bool _busy = false;
  bool _show = false;

  @override
  void dispose() {
    for (final c in [_email, _code, _pass, _confirm]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await context.read<AuthProvider>().confirmPasswordReset(_email.text, _code.text, _pass.text);
      if (!mounted) return;
      showMessage(context, 'Password changed. Sign in with your new password.');
      Navigator.pop(context);
    } catch (e) {
      if (mounted) showMessage(context, e.toString(), error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _resend() async {
    if (!_email.text.contains('@')) {
      showMessage(context, 'Enter your e-mail address first.', error: true);
      return;
    }
    await runAction(context, () async {
      await context.read<AuthProvider>().requestPasswordReset(_email.text);
      return true;
    }, success: 'A new code has been sent (the previous one no longer works).');
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Reset password')),
        body: Form(
          key: _form,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            const Text('Enter the 6-digit code from the e-mail and choose a new password. The code is valid for 15 minutes.',
                style: TextStyle(color: EcoColors.muted)),
            const SizedBox(height: 16),
            TextFormField(controller: _email, keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(labelText: 'E-mail', prefixIcon: Icon(Icons.mail_outline)),
                validator: (v) => v == null || !v.contains('@') ? 'Enter your e-mail' : null),
            const SizedBox(height: 12),
            TextFormField(
              controller: _code,
              keyboardType: TextInputType.number,
              maxLength: 6,
              autofillHints: const [AutofillHints.oneTimeCode],
              style: const TextStyle(fontSize: 22, letterSpacing: 8, fontWeight: FontWeight.w700),
              decoration: const InputDecoration(labelText: 'Code', prefixIcon: Icon(Icons.pin_outlined), counterText: ''),
              validator: (v) => RegExp(r'^\d{6}$').hasMatch((v ?? '').trim()) ? null : 'Enter the 6 digits',
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: _pass,
              obscureText: !_show,
              decoration: InputDecoration(
                labelText: 'New password',
                prefixIcon: const Icon(Icons.lock_outline),
                suffixIcon: IconButton(icon: Icon(_show ? Icons.visibility_off : Icons.visibility), onPressed: () => setState(() => _show = !_show)),
              ),
              validator: _password,
            ),
            const SizedBox(height: 12),
            TextFormField(controller: _confirm, obscureText: !_show,
                decoration: const InputDecoration(labelText: 'Confirm new password', prefixIcon: Icon(Icons.lock_outline)),
                validator: (v) => v != _pass.text ? 'Passwords do not match' : null),
            const SizedBox(height: 16),
            FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Saving…' : 'Reset password')),
            TextButton(onPressed: _busy ? null : _resend, child: const Text('Send a new code')),
          ]),
        ),
      );
}

class ChangePasswordScreen extends StatefulWidget {
  const ChangePasswordScreen({super.key});

  @override
  State<ChangePasswordScreen> createState() => _ChangePasswordScreenState();
}

class _ChangePasswordScreenState extends State<ChangePasswordScreen> {
  final _form = GlobalKey<FormState>();
  final _current = TextEditingController();
  final _next = TextEditingController();
  final _confirm = TextEditingController();

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    final ok = await runAction(context, () async {
      await context.read<AuthProvider>().changePassword(_current.text, _next.text);
      return true;
    }, success: 'Password changed.');
    if (ok && mounted) Navigator.pop(context);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Change password')),
        body: Form(
          key: _form,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            TextFormField(controller: _current, obscureText: true, decoration: const InputDecoration(labelText: 'Current password'), validator: _required),
            const SizedBox(height: 12),
            TextFormField(controller: _next, obscureText: true, decoration: const InputDecoration(labelText: 'New password'), validator: _password),
            const SizedBox(height: 12),
            TextFormField(controller: _confirm, obscureText: true, decoration: const InputDecoration(labelText: 'Confirm new password'),
                validator: (v) => v != _next.text ? 'Passwords do not match' : null),
            const SizedBox(height: 16),
            FilledButton(onPressed: _submit, child: const Text('Update password')),
          ]),
        ),
      );
}
