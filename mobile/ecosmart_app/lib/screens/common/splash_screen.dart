import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/config.dart';
import '../../core/theme.dart';
import '../../providers/auth_provider.dart';
import '../../widgets/common.dart';
import 'home_shell.dart';
import 'login_screen.dart';

/// Animated ECO SMART RWANDA logo while the saved session is restored, then straight to the
/// sign-in screen (signed out) or the role-based home (signed in). No intermediate step.
class SplashScreen extends StatefulWidget {
  const SplashScreen({super.key});

  @override
  State<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends State<SplashScreen> with SingleTickerProviderStateMixin {
  late final AnimationController _anim = AnimationController(vsync: this, duration: const Duration(milliseconds: 1100))..forward();
  bool _ready = false;

  @override
  void initState() {
    super.initState();
    _start();
  }

  @override
  void dispose() {
    _anim.dispose();
    super.dispose();
  }

  Future<void> _start() async {
    await Future.wait([context.read<AuthProvider>().restore(), Future.delayed(const Duration(milliseconds: 1200))]);
    if (mounted) setState(() => _ready = true);
  }

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider>();
    if (_ready) {
      if (auth.status == AuthStatus.signedIn && auth.user != null) return const HomeShell();
      if (auth.status == AuthStatus.signedOut) return const LoginScreen();
    }
    final logo = CurvedAnimation(parent: _anim, curve: Curves.elasticOut);
    final text = CurvedAnimation(parent: _anim, curve: const Interval(0.45, 1, curve: Curves.easeOut));
    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(colors: [EcoColors.darkGreen, Color(0xFF166534), EcoColors.green], begin: Alignment.topCenter, end: Alignment.bottomCenter),
        ),
        child: Center(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            ScaleTransition(
              scale: logo,
              child: Container(
                decoration: BoxDecoration(borderRadius: BorderRadius.circular(36), boxShadow: [
                  BoxShadow(color: Colors.black.withValues(alpha: 0.25), blurRadius: 30, offset: const Offset(0, 12)),
                ]),
                child: const EcoLogo(size: 128, light: true),
              ),
            ),
            const SizedBox(height: 28),
            FadeTransition(
              opacity: text,
              child: SlideTransition(
                position: Tween(begin: const Offset(0, 0.4), end: Offset.zero).animate(text),
                child: const Column(children: [
                  EcoWordmark(light: true, size: 30),
                  SizedBox(height: 10),
                  Text(AppConfig.tagline, style: TextStyle(color: Color(0xFFD1FAE5), fontSize: 15)),
                ]),
              ),
            ),
            const SizedBox(height: 44),
            const SizedBox(width: 26, height: 26, child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2.5)),
          ]),
        ),
      ),
    );
  }
}
