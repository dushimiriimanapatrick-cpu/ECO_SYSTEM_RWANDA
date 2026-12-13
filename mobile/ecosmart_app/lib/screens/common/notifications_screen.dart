import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/formatters.dart';
import '../../core/theme.dart';
import '../../models/collection.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';

class NotificationsScreen extends StatelessWidget {
  const NotificationsScreen({super.key});

  IconData _icon(String category) => const {
        'BIN_ALERT': Icons.delete_outline,
        'COLLECTION': Icons.assignment_outlined,
        'TRANSFER': Icons.swap_horiz,
        'MAIN_BIN': Icons.inventory_2_outlined,
        'TRUCK': Icons.local_shipping_outlined,
        'DEVICE': Icons.sensors_off,
        'SCHEDULE': Icons.calendar_month,
        'COMPLAINT': Icons.support_agent,
      }[category] ??
      Icons.notifications_outlined;

  Color _color(String severity) => const {'SUCCESS': EcoColors.green, 'WARNING': EcoColors.warning, 'DANGER': EcoColors.danger}[severity] ?? EcoColors.info;

  @override
  Widget build(BuildContext context) {
    final repo = context.read<Repository>();
    return Scaffold(
      appBar: AppBar(title: const Text('Notifications')),
      body: AsyncView<List<AppNotification>>(
        load: repo.notifications,
        builder: (context, items, reload) => items.isEmpty
            ? ListView(children: const [EmptyState(icon: Icons.notifications_none, title: 'No notifications yet')])
            : ListView(
                padding: const EdgeInsets.all(12),
                children: [
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton.icon(
                      onPressed: () async {
                        await runAction(context, () async {
                          await repo.markAllRead();
                          return true;
                        }, success: 'All marked as read');
                        reload();
                      },
                      icon: const Icon(Icons.done_all),
                      label: const Text('Mark all as read'),
                    ),
                  ),
                  ...items.map((n) => Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: Card(
                          color: n.isRead ? Colors.white : const Color(0xFFF0FDF4),
                          child: ListTile(
                            leading: CircleAvatar(backgroundColor: _color(n.severity).withValues(alpha: 0.12), child: Icon(_icon(n.category), color: _color(n.severity))),
                            title: Text(n.title, style: TextStyle(fontWeight: n.isRead ? FontWeight.w500 : FontWeight.w800)),
                            subtitle: Text('${n.message}\n${timeAgo(n.createdAt)}'),
                            isThreeLine: true,
                            onTap: n.isRead
                                ? null
                                : () async {
                                    try {
                                      await repo.markRead(n.id);
                                      reload();
                                    } catch (e) {
                                      if (context.mounted) showMessage(context, e.toString(), error: true);
                                    }
                                  },
                          ),
                        ),
                      )),
                ],
              ),
      ),
    );
  }
}
