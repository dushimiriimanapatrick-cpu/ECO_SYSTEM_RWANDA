import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/formatters.dart';
import '../../core/theme.dart';
import '../../models/billing.dart';
import '../../models/user.dart';
import '../../providers/auth_provider.dart';
import '../../providers/billing_provider.dart';
import '../../services/offline_queue.dart';
import '../../services/push_service.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';
import '../collector/collector_screens.dart';
import '../driver/driver_screens.dart';
import '../household/household_screens.dart';
import '../household/payment_screens.dart';
import '../main_bin_manager/main_bin_screens.dart';
import '../zone_manager/zone_screens.dart';
import 'notifications_screen.dart';
import 'profile_screen.dart';

class _Tab {
  final String key;
  final String label;
  final IconData icon;
  final Widget page;
  final IconData? selectedIcon;
  const _Tab(this.key, this.label, this.icon, this.page, [this.selectedIcon]);
}

/// Role-based navigation: each role only gets the tabs (and API calls) it is allowed to use.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;
  int _unread = 0;
  Timer? _timer;
  bool _overdueDialogShown = false;
  List<_Tab> _tabs = const [];
  late final BillingState _billing;
  final Set<String> _opened = {}; // tabs are built on first visit, then kept alive

  bool get _isHousehold => context.read<AuthProvider>().user?.role == UserRole.household;

  @override
  void initState() {
    super.initState();
    _billing = context.read<BillingState>();
    _refreshUnread();
    _timer = Timer.periodic(const Duration(seconds: 45), (_) {
      _refreshUnread();
      if (_isHousehold) context.read<BillingState>().refresh();
    });
    final user = context.read<AuthProvider>().user;
    if (user != null && user.canShareLocation && user.locationSharing) {
      LocationReporter.startPeriodic(context.read<Repository>());
    }
    if (user?.role == UserRole.household) {
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        final s = await context.read<BillingState>().refresh();
        if (mounted && s != null && s.alert == BillingAlert.overdue) _showOverdueDialog(s);
      });
    }
    context.read<PushService>().onForegroundMessage = (m) {
      _refreshUnread();
      if (_isHousehold) context.read<BillingState>().refresh();
      if (mounted && m.notification != null) showMessage(context, '${m.notification!.title}: ${m.notification!.body}');
    };
  }

  @override
  void dispose() {
    _timer?.cancel();
    LocationReporter.stop();
    _billing.summary = null; // signed out: never show the previous account's bills
    super.dispose();
  }

  Future<void> _refreshUnread() async {
    try {
      final n = await context.read<Repository>().unreadCount();
      if (mounted) setState(() => _unread = n);
    } catch (_) {}
  }

  void _goTo(String key) {
    final i = _tabs.indexWhere((t) => t.key == key);
    if (i >= 0) _select(i);
  }

  void _select(int i) => setState(() => _index = i);

  void _showOverdueDialog(BillingSummary s) {
    if (_overdueDialogShown) return;
    _overdueDialogShown = true;
    showDialog(
      context: context,
      builder: (c) => AlertDialog(
        icon: const Icon(Icons.report_gmailerrorred, color: EcoColors.danger, size: 44),
        title: const Text('Payment overdue'),
        content: Text('${s.message}\n\nAmount due: ${fmtRwf(s.outstanding)}', textAlign: TextAlign.center),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c), child: const Text('Later')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: EcoColors.danger, minimumSize: const Size(110, 42)),
            onPressed: () {
              Navigator.pop(c);
              _goTo('payments');
            },
            child: const Text('Pay now'),
          ),
        ],
      ),
    );
  }

  List<_Tab> _tabsFor(AppUser user) {
    const profile = _Tab('profile', 'Profile', Icons.person_outline, ProfileScreen(), Icons.person);
    switch (user.role) {
      case UserRole.household:
        return [
          _Tab('home', 'Home', Icons.home_outlined, HouseholdDashboard(onOpenPayments: () => _goTo('payments'), onOpenHistory: () => _goTo('history')), Icons.home),
          const _Tab('payments', 'Payments', Icons.account_balance_wallet_outlined, PaymentsScreen(), Icons.account_balance_wallet),
          const _Tab('history', 'History', Icons.history, CollectionHistoryScreen()),
          const _Tab('requests', 'Requests', Icons.support_agent_outlined, ServiceRequestsScreen(), Icons.support_agent),
          profile,
        ];
      case UserRole.wasteCollector:
        return [
          _Tab('tasks', 'Tasks', Icons.assignment_outlined, CollectorDashboard(onOpenMap: () => _goTo('map')), Icons.assignment),
          const _Tab('map', 'Map', Icons.map_outlined, CollectorMapScreen(), Icons.map),
          const _Tab('main-bins', 'Main bins', Icons.inventory_2_outlined, CollectorMainBinsScreen(), Icons.inventory_2),
          const _Tab('history', 'History', Icons.history, CollectorHistoryScreen()),
          profile,
        ];
      case UserRole.mainBinManager:
        return const [
          _Tab('main-bins', 'Main bins', Icons.inventory_2_outlined, MainBinsScreen()),
          _Tab('trucks', 'Trucks', Icons.local_shipping_outlined, TruckRequestsScreen()),
          _Tab('transfers', 'Transfers', Icons.swap_horiz, IncomingTransfersScreen()),
          profile,
        ];
      case UserRole.driver:
        return const [
          _Tab('assignments', 'Assignments', Icons.local_shipping_outlined, DriverDashboard()),
          _Tab('route', 'Route', Icons.map_outlined, DriverRouteScreen()),
          _Tab('trips', 'Trips', Icons.history, TripHistoryScreen()),
          profile,
        ];
      case UserRole.zoneManager:
      case UserRole.superAdmin:
      case UserRole.admin:
      case UserRole.platformStaff:
        return const [
          _Tab('overview', 'Overview', Icons.dashboard_outlined, ZoneOverviewScreen()),
          _Tab('requests', 'Requests', Icons.assignment_outlined, ZoneRequestsScreen()),
          _Tab('map', 'Map', Icons.map_outlined, ZoneMapScreen(), Icons.map),
          _Tab('households', 'Households', Icons.home_outlined, ZoneHouseholdsScreen()),
          _Tab('main-bins', 'Main bins', Icons.inventory_2_outlined, MainBinsScreen()),
          profile,
        ];
      case UserRole.unknown:
        return const [profile];
    }
  }

  Widget? _paymentBanner(UserRole role) {
    if (role != UserRole.household) return null;
    final s = context.watch<BillingState>().summary;
    if (s == null || !s.needsAttention || _tabs[_index].key == 'payments') return null;
    final overdue = s.alert == BillingAlert.overdue;
    final color = overdue ? EcoColors.danger : EcoColors.warning;
    return Material(
      color: color,
      child: InkWell(
        onTap: () => _goTo('payments'),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 10, 8, 10),
          child: Row(children: [
            Icon(overdue ? Icons.report_gmailerrorred : Icons.notifications_active_outlined, color: Colors.white),
            const SizedBox(width: 10),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(overdue ? 'Payment overdue · ${fmtRwf(s.outstanding)}' : 'Payment reminder · ${fmtRwf(s.outstanding)}',
                    style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800)),
                Text(s.message, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Colors.white, fontSize: 12)),
              ]),
            ),
            TextButton(
              style: TextButton.styleFrom(foregroundColor: Colors.white, backgroundColor: Colors.white.withValues(alpha: 0.18)),
              onPressed: () => _goTo('payments'),
              child: const Text('Pay now'),
            ),
          ]),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final user = context.watch<AuthProvider>().user!;
    final queue = context.watch<OfflineQueue>();
    _tabs = _tabsFor(user);
    if (_index >= _tabs.length) _index = 0;
    _opened.add(_tabs[_index].key);
    final banner = _paymentBanner(user.role);
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 12,
        title: Row(children: [
          const EcoLogo(size: 32, light: true),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(_tabs[_index].label, overflow: TextOverflow.ellipsis),
              Text(roleLabel(user.role), style: const TextStyle(fontSize: 11, color: Color(0xFFA7F3D0), fontWeight: FontWeight.w500)),
            ]),
          ),
        ]),
        actions: [
          if (!queue.online || queue.pendingCount > 0)
            Tooltip(
              message: queue.online ? '${queue.pendingCount} action(s) waiting to sync' : 'Offline',
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 8),
                child: Row(children: [
                  Icon(queue.online ? Icons.sync : Icons.cloud_off, color: EcoColors.warning),
                  if (queue.pendingCount > 0) Text(' ${queue.pendingCount}', style: const TextStyle(color: EcoColors.warning, fontWeight: FontWeight.w700)),
                ]),
              ),
            ),
          IconButton(
            tooltip: 'Notifications',
            onPressed: () async {
              await Navigator.push(context, MaterialPageRoute(builder: (_) => const NotificationsScreen()));
              _refreshUnread();
            },
            icon: Badge(isLabelVisible: _unread > 0, label: Text(_unread > 99 ? '99+' : '$_unread'), child: const Icon(Icons.notifications_outlined)),
          ),
        ],
      ),
      body: Column(children: [
        ?banner,
        if (user.mustChangePassword)
          MaterialBanner(
            content: const Text('You are using the initial password from your administrator. Please change it.'),
            leading: const Icon(Icons.shield_outlined, color: EcoColors.warning),
            actions: [TextButton(onPressed: () => _goTo('profile'), child: const Text('Change'))],
          ),
        Expanded(
          child: IndexedStack(index: _index, children: [
            for (final t in _tabs) _opened.contains(t.key) ? t.page : const SizedBox.shrink(),
          ]),
        ),
      ]),
      bottomNavigationBar: _tabs.length < 2
          ? null
          : NavigationBar(
              selectedIndex: _index,
              onDestinationSelected: _select,
              // 6 tabs (zone manager) leave too little room for every label on a phone
              labelBehavior: _tabs.length > 5 ? NavigationDestinationLabelBehavior.onlyShowSelected : null,
              destinations: [
                for (final t in _tabs)
                  NavigationDestination(
                    icon: t.key == 'payments' && context.watch<BillingState>().summary?.needsAttention == true
                        ? Badge(label: const Text('!'), child: Icon(t.icon))
                        : Icon(t.icon),
                    selectedIcon: Icon(t.selectedIcon ?? t.icon),
                    label: t.label,
                  ),
              ],
            ),
    );
  }
}
