import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../core/theme.dart';
import '../../widgets/common.dart';
import 'login_screen.dart';

/// Short feature tour (optional, from "How it works" on the sign-in screen); ends on the sign-in screen.
class OnboardingScreen extends StatefulWidget {
  const OnboardingScreen({super.key});

  @override
  State<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _OnboardingScreenState extends State<OnboardingScreen> {
  static const _pages = [
    (Icons.sensors, EcoColors.green, 'Smart bins',
        'Your perishable and non-perishable bins measure their own weight and fill level, live.'),
    (Icons.notifications_active_outlined, EcoColors.warning, 'Automatic collection',
        'When a bin is full, a collector is assigned automatically and you are notified at every step.'),
    (Icons.phone_android, EcoColors.info, 'Easy monthly payment',
        'Pay your zone\'s monthly waste fee with MTN MoMo or Airtel Money. You get a reminder before anything is late.'),
    (Icons.local_shipping_outlined, EcoColors.darkGreen, 'Tracked to the facility',
        'Every kilogram is tracked from your home to the main bin and the processing facility.'),
  ];
  final _controller = PageController();
  int _index = 0;

  Future<void> _finish() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('onboarded', true);
    if (!mounted) return;
    if (Navigator.canPop(context)) {
      Navigator.pop(context); // opened from the sign-in screen: go back to it
    } else {
      Navigator.pushReplacement(context, MaterialPageRoute(builder: (_) => const LoginScreen()));
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final last = _index == _pages.length - 1;
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: Column(children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 8, 0),
            child: Row(children: [
              const EcoLogo(size: 34),
              const SizedBox(width: 8),
              const Text('ECO SMART RWANDA', style: TextStyle(fontWeight: FontWeight.w900, color: EcoColors.darkGreen)),
              const Spacer(),
              TextButton(onPressed: _finish, child: const Text('Skip')),
            ]),
          ),
          Expanded(
            child: PageView.builder(
              controller: _controller,
              itemCount: _pages.length,
              onPageChanged: (i) => setState(() => _index = i),
              itemBuilder: (_, i) {
                final (icon, color, title, text) = _pages[i];
                return Padding(
                  padding: const EdgeInsets.all(32),
                  child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                    Container(
                      width: 190,
                      height: 190,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        gradient: RadialGradient(colors: [color.withValues(alpha: 0.22), color.withValues(alpha: 0.05)]),
                      ),
                      child: Icon(icon, size: 88, color: color),
                    ),
                    const SizedBox(height: 40),
                    Text(title, textAlign: TextAlign.center, style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 12),
                    Text(text, textAlign: TextAlign.center, style: const TextStyle(fontSize: 16, color: EcoColors.muted, height: 1.4)),
                  ]),
                );
              },
            ),
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: List.generate(_pages.length, (i) => AnimatedContainer(
                  duration: const Duration(milliseconds: 220),
                  margin: const EdgeInsets.all(4),
                  width: i == _index ? 26 : 8,
                  height: 8,
                  decoration: BoxDecoration(color: i == _index ? EcoColors.green : const Color(0xFFD1D5DB), borderRadius: BorderRadius.circular(8)),
                )),
          ),
          Padding(
            padding: const EdgeInsets.all(24),
            child: FilledButton(
              onPressed: () => last ? _finish() : _controller.nextPage(duration: const Duration(milliseconds: 300), curve: Curves.easeOut),
              child: Text(last ? 'Get started' : 'Next'),
            ),
          ),
        ]),
      ),
    );
  }
}
