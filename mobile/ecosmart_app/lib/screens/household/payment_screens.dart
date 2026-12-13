import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/formatters.dart';
import '../../core/theme.dart';
import '../../models/billing.dart';
import '../../providers/auth_provider.dart';
import '../../providers/billing_provider.dart';
import '../../services/repository.dart';
import '../../widgets/common.dart';

Color billingColor(BillingAlert a) => switch (a) {
      BillingAlert.overdue => EcoColors.danger,
      BillingAlert.reminder => EcoColors.warning,
      BillingAlert.due => EcoColors.info,
      BillingAlert.none => EcoColors.green,
    };

IconData billingIcon(BillingAlert a) => switch (a) {
      BillingAlert.overdue => Icons.report_gmailerrorred,
      BillingAlert.reminder => Icons.notifications_active_outlined,
      BillingAlert.due => Icons.receipt_long_outlined,
      BillingAlert.none => Icons.verified_outlined,
    };

/// Household "Payments" tab: account status, bills to pay, payment history.
class PaymentsScreen extends StatefulWidget {
  const PaymentsScreen({super.key});

  @override
  State<PaymentsScreen> createState() => _PaymentsScreenState();
}

class _PaymentsScreenState extends State<PaymentsScreen> {
  late Future<List<PaymentItem>> _history;

  @override
  void initState() {
    super.initState();
    _history = context.read<Repository>().payments();
    WidgetsBinding.instance.addPostFrameCallback((_) => context.read<BillingState>().refresh());
  }

  Future<void> _reload() async {
    final repo = context.read<Repository>();
    setState(() => _history = repo.payments());
    await context.read<BillingState>().refresh();
  }

  @override
  Widget build(BuildContext context) {
    final billing = context.watch<BillingState>();
    final s = billing.summary;
    if (s == null) {
      if (billing.error != null) return Center(child: ErrorView(error: billing.error!, onRetry: _reload));
      return const Center(child: CircularProgressIndicator());
    }
    if (!s.linked) {
      return ListView(children: [EmptyState(icon: Icons.home_work_outlined, title: 'No household linked', message: s.message)]);
    }
    final color = billingColor(s.alert);
    return RefreshIndicator(
      onRefresh: _reload,
      child: ListView(padding: const EdgeInsets.all(16), children: [
        _StatusCard(summary: s, color: color, onPay: s.nextToPay == null ? null : () => _pay(s.nextToPay!)),
        if (s.openBills.isNotEmpty) ...[
          SectionTitle('Bills to pay', trailing: Text(fmtRwf(s.outstanding), style: TextStyle(fontWeight: FontWeight.w800, color: color))),
          ...s.openBills.map((b) => _BillTile(bill: b, onPay: () => _pay(b))),
        ],
        const SectionTitle('Payment history'),
        FutureBuilder<List<PaymentItem>>(
          future: _history,
          builder: (context, snap) {
            if (snap.connectionState != ConnectionState.done) return const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()));
            final items = snap.data ?? [];
            if (items.isEmpty) return const Card(child: EmptyState(icon: Icons.receipt_long, title: 'No payments yet'));
            return Card(
              child: Column(children: [
                for (final p in items) ...[
                  ListTile(
                    leading: CircleAvatar(
                      backgroundColor: (p.successful ? EcoColors.green : EcoColors.danger).withValues(alpha: 0.12),
                      child: Icon(p.successful ? Icons.check : Icons.close, color: p.successful ? EcoColors.green : EcoColors.danger),
                    ),
                    title: Text('${p.periodLabel} · ${fmtRwf(p.amount)}', style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text('${p.methodLabel}${p.reference.isNotEmpty ? ' · ${p.reference}' : ''}\n${fmtDateTime(p.paidAt ?? p.createdAt)}'
                        '${p.failureReason.isNotEmpty ? '\n${p.failureReason}' : ''}'),
                    isThreeLine: true,
                    trailing: StatusChip(p.status, dense: true),
                    onTap: p.successful ? () => showReceipt(context, p) : null,
                  ),
                  if (p != items.last) const Divider(height: 1),
                ],
              ]),
            );
          },
        ),
        const SectionTitle('How billing works'),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(children: [
              _how(Icons.location_city, 'Fee by zone', 'Households in ${s.zoneName} pay ${fmtRwf(s.monthlyFee)} per month.'),
              _how(Icons.event, 'Due at month end', 'Pay any time during the month, until its last day.'),
              _how(Icons.notifications_active_outlined, 'Reminder', 'If the month ends unpaid, you receive a notification.'),
              _how(Icons.report_gmailerrorred, 'Payment alert', 'After ${s.graceDays} days into the next month, your account shows a payment alert until you pay.'),
            ]),
          ),
        ),
      ]),
    );
  }

  Widget _how(IconData icon, String title, String text) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, color: EcoColors.green, size: 22),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
              Text(text, style: const TextStyle(color: EcoColors.muted, fontSize: 13)),
            ]),
          ),
        ]),
      );

  Future<void> _pay(Bill bill) async {
    final paid = await showPaySheet(context, bill);
    if (paid == true && mounted) await _reload();
  }
}

class _StatusCard extends StatelessWidget {
  const _StatusCard({required this.summary, required this.color, this.onPay});
  final BillingSummary summary;
  final Color color;
  final VoidCallback? onPay;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(20),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(22),
          gradient: LinearGradient(colors: [Color.lerp(color, Colors.black, 0.25)!, color], begin: Alignment.topLeft, end: Alignment.bottomRight),
          boxShadow: [BoxShadow(color: color.withValues(alpha: 0.3), blurRadius: 18, offset: const Offset(0, 8))],
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(billingIcon(summary.alert), color: Colors.white, size: 26),
            const SizedBox(width: 8),
            Expanded(child: Text(summary.title, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 17))),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.2), borderRadius: BorderRadius.circular(99)),
              child: Text(summary.zoneName, style: const TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w600)),
            ),
          ]),
          const SizedBox(height: 14),
          Text(summary.outstanding > 0 ? 'Amount to pay' : 'Monthly fee', style: const TextStyle(color: Colors.white70)),
          Text(fmtRwf(summary.outstanding > 0 ? summary.outstanding : summary.monthlyFee),
              style: const TextStyle(color: Colors.white, fontSize: 34, fontWeight: FontWeight.w900)),
          const SizedBox(height: 6),
          Text(summary.message, style: const TextStyle(color: Colors.white)),
          if (onPay != null) ...[
            const SizedBox(height: 16),
            FilledButton.icon(
              style: FilledButton.styleFrom(backgroundColor: Colors.white, foregroundColor: color),
              onPressed: onPay,
              icon: const Icon(Icons.phone_android),
              label: Text('Pay ${fmtRwf(summary.nextToPay!.balance)} now'),
            ),
          ],
        ]),
      );
}

class _BillTile extends StatelessWidget {
  const _BillTile({required this.bill, required this.onPay});
  final Bill bill;
  final VoidCallback onPay;

  @override
  Widget build(BuildContext context) {
    final color = billingColor(bill.alert);
    final when = switch (bill.alert) {
      BillingAlert.due => 'Due ${fmtDate(bill.dueDate)}',
      BillingAlert.reminder => 'Unpaid · alert after ${fmtDate(bill.graceUntil)}',
      BillingAlert.overdue => 'Overdue since ${fmtDate(bill.graceUntil)}',
      BillingAlert.none => '',
    };
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Card(
        clipBehavior: Clip.antiAlias,
        child: Container(
          decoration: BoxDecoration(border: Border(left: BorderSide(color: color, width: 6))),
          padding: const EdgeInsets.all(14),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(bill.periodLabel, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
                Text(bill.code, style: const TextStyle(color: EcoColors.muted, fontSize: 12)),
                const SizedBox(height: 4),
                Text(when, style: TextStyle(color: color, fontWeight: FontWeight.w600, fontSize: 13)),
              ]),
            ),
            Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
              Text(fmtRwf(bill.balance), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
              const SizedBox(height: 6),
              FilledButton(
                style: FilledButton.styleFrom(minimumSize: const Size(90, 38), backgroundColor: color),
                onPressed: onPay,
                child: const Text('Pay'),
              ),
            ]),
          ]),
        ),
      ),
    );
  }
}

/// Mobile-money payment sheet. Returns true when the bill was paid.
Future<bool?> showPaySheet(BuildContext context, Bill bill) => showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _PaySheet(bill: bill),
    );

class _PaySheet extends StatefulWidget {
  const _PaySheet({required this.bill});
  final Bill bill;

  @override
  State<_PaySheet> createState() => _PaySheetState();
}

class _PaySheetState extends State<_PaySheet> {
  static const _methods = [
    ('MTN_MOMO', 'MTN MoMo', Color(0xFFFFCC00), Color(0xFF1F2937), '078 / 079'),
    ('AIRTEL_MONEY', 'Airtel Money', Color(0xFFE40000), Colors.white, '072 / 073'),
  ];
  final _form = GlobalKey<FormState>();
  late final TextEditingController _phone;
  String _method = 'MTN_MOMO';
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    final phone = context.read<AuthProvider>().user?.phone ?? '';
    _phone = TextEditingController(text: phone.startsWith('+250') ? '0${phone.substring(4)}' : phone);
    if (_phone.text.startsWith('072') || _phone.text.startsWith('073')) _method = 'AIRTEL_MONEY';
  }

  String? _validate(String? v) {
    final digits = (v ?? '').replaceAll(RegExp(r'\D'), '');
    final local = digits.startsWith('250') ? digits.substring(3) : (digits.startsWith('0') ? digits.substring(1) : digits);
    if (local.length != 9 || !local.startsWith('7')) return 'Enter a Rwandan mobile number, e.g. 078 123 4567';
    final ok = _method == 'MTN_MOMO' ? (local.startsWith('78') || local.startsWith('79')) : (local.startsWith('72') || local.startsWith('73'));
    return ok ? null : 'This is not ${_method == 'MTN_MOMO' ? 'an MTN' : 'an Airtel'} number';
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      final p = await context.read<Repository>().payBill(widget.bill.id, method: _method, phone: _phone.text);
      if (!mounted) return;
      if (p.successful) {
        final nav = Navigator.of(context);
        nav.pop(true);
        await showReceipt(nav.context, p, justPaid: true);
      } else {
        setState(() => _busy = false);
        showMessage(context, p.failureReason.isEmpty ? 'The payment was declined.' : p.failureReason, error: true);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _busy = false);
        showMessage(context, e.toString(), error: true);
      }
    }
  }

  @override
  Widget build(BuildContext context) => Padding(
        padding: EdgeInsets.fromLTRB(20, 0, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
        child: Form(
          key: _form,
          child: SingleChildScrollView(
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
              Text('Pay ${widget.bill.periodLabel}', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
              Text('Waste-collection fee · ${widget.bill.zoneName}', style: const TextStyle(color: EcoColors.muted)),
              const SizedBox(height: 14),
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(color: EcoColors.softGreen, borderRadius: BorderRadius.circular(14)),
                child: Row(children: [
                  const Text('Amount', style: TextStyle(fontWeight: FontWeight.w600)),
                  const Spacer(),
                  Text(fmtRwf(widget.bill.balance), style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900, color: EcoColors.darkGreen)),
                ]),
              ),
              const SizedBox(height: 16),
              const Text('Pay with', style: TextStyle(fontWeight: FontWeight.w700)),
              const SizedBox(height: 8),
              Row(children: [
                for (final (code, name, bg, fg, prefixes) in _methods) ...[
                  Expanded(
                    child: InkWell(
                      borderRadius: BorderRadius.circular(14),
                      onTap: _busy ? null : () => setState(() => _method = code),
                      child: AnimatedContainer(
                        duration: const Duration(milliseconds: 180),
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(14),
                          border: Border.all(color: _method == code ? EcoColors.green : const Color(0xFFE5E7EB), width: _method == code ? 2.5 : 1),
                        ),
                        child: Column(children: [
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                            decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(8)),
                            child: Text(name, style: TextStyle(color: fg, fontWeight: FontWeight.w900)),
                          ),
                          const SizedBox(height: 6),
                          Text(prefixes, style: const TextStyle(fontSize: 11, color: EcoColors.muted)),
                        ]),
                      ),
                    ),
                  ),
                  if (code != _methods.last.$1) const SizedBox(width: 10),
                ],
              ]),
              const SizedBox(height: 16),
              TextFormField(
                controller: _phone,
                keyboardType: TextInputType.phone,
                decoration: const InputDecoration(labelText: 'Mobile money number', prefixIcon: Icon(Icons.phone_android), hintText: '078 123 4567'),
                validator: _validate,
              ),
              const SizedBox(height: 8),
              const Text('You will confirm the payment with your mobile-money PIN.', style: TextStyle(fontSize: 12, color: EcoColors.muted)),
              const SizedBox(height: 16),
              FilledButton.icon(
                onPressed: _busy ? null : _submit,
                icon: _busy ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2.5)) : const Icon(Icons.lock_outline),
                label: Text(_busy ? 'Processing…' : 'Pay ${fmtRwf(widget.bill.balance)}'),
              ),
            ]),
          ),
        ),
      );
}

Future<void> showReceipt(BuildContext context, PaymentItem p, {bool justPaid = false}) => showDialog(
      context: context,
      builder: (c) => AlertDialog(
        icon: const CircleAvatar(radius: 30, backgroundColor: EcoColors.softGreen, child: Icon(Icons.check_rounded, color: EcoColors.green, size: 36)),
        title: Text(justPaid ? 'Payment successful' : 'Payment receipt'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(fmtRwf(p.amount), style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w900, color: EcoColors.darkGreen)),
          const SizedBox(height: 12),
          _line('Month', p.periodLabel),
          _line('Method', p.methodLabel),
          if (p.phone.isNotEmpty) _line('Phone', p.phone),
          _line('Reference', p.reference.isEmpty ? p.code : p.reference),
          _line('Receipt no.', p.code),
          _line('Date', fmtDateTime(p.paidAt)),
        ]),
        actions: [FilledButton(style: FilledButton.styleFrom(minimumSize: const Size(100, 42)), onPressed: () => Navigator.pop(c), child: const Text('Done'))],
      ),
    );

Widget _line(String k, String v) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(children: [
        Text(k, style: const TextStyle(color: EcoColors.muted)),
        const SizedBox(width: 12),
        Expanded(child: Text(v, textAlign: TextAlign.end, style: const TextStyle(fontWeight: FontWeight.w600))),
      ]),
    );
