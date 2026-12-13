import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'core/config.dart';
import 'core/theme.dart';
import 'providers/auth_provider.dart';
import 'providers/billing_provider.dart';
import 'screens/common/splash_screen.dart';
import 'services/api_client.dart';
import 'services/offline_queue.dart';
import 'services/push_service.dart';
import 'services/repository.dart';
import 'services/server_settings.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await ServerSettings.load(); // server address chosen in the app (real phone vs emulator)
  final api = ApiClient();
  final queue = OfflineQueue(api);
  final push = PushService(api);
  await push.init(); // no-op (in-app notifications only) until Firebase is configured
  await queue.init();
  runApp(EcoSmartApp(api: api, queue: queue, push: push));
}

class EcoSmartApp extends StatelessWidget {
  const EcoSmartApp({super.key, required this.api, required this.queue, required this.push});
  final ApiClient api;
  final OfflineQueue queue;
  final PushService push;

  @override
  Widget build(BuildContext context) => MultiProvider(
        providers: [
          Provider.value(value: api),
          Provider.value(value: push),
          ChangeNotifierProvider.value(value: queue),
          Provider(create: (_) => Repository(api, queue)),
          ChangeNotifierProvider(create: (_) => AuthProvider(api, push)),
          ChangeNotifierProvider(create: (c) => BillingState(c.read<Repository>())),
        ],
        child: MaterialApp(
          title: AppConfig.appName,
          debugShowCheckedModeBanner: false,
          theme: buildTheme(),
          home: const SplashScreen(),
        ),
      );
}
