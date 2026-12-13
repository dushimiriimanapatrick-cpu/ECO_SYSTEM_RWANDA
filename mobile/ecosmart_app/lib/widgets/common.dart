import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../core/formatters.dart';
import '../core/theme.dart';
import '../models/bin.dart';
import '../services/api_client.dart';

/// ECO SMART RWANDA logo (same drawing as backend/static/img/logo.svg).
/// [light] = white tile with a green bin, for dark/green backgrounds.
class EcoLogo extends StatelessWidget {
  const EcoLogo({super.key, this.size = 64, this.light = false});
  final double size;
  final bool light;

  @override
  Widget build(BuildContext context) => Semantics(
        label: 'ECO SMART RWANDA logo',
        image: true,
        child: SizedBox(width: size, height: size, child: CustomPaint(painter: _LogoPainter(light))),
      );
}

class _LogoPainter extends CustomPainter {
  _LogoPainter(this.light);
  final bool light;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 64);
    final tile = light ? Colors.white : EcoColors.green;
    final ink = light ? EcoColors.green : Colors.white;
    final fill = Paint()..isAntiAlias = true;

    canvas.drawRRect(RRect.fromRectAndRadius(const Rect.fromLTWH(0, 0, 64, 64), const Radius.circular(16)), fill..color = tile);
    final body = Path()
      ..moveTo(20, 24)
      ..lineTo(44, 24)
      ..lineTo(41.4, 50.2)
      ..arcToPoint(const Offset(38.4, 53), radius: const Radius.circular(3))
      ..lineTo(25.6, 53)
      ..arcToPoint(const Offset(22.6, 50.2), radius: const Radius.circular(3))
      ..close();
    canvas.drawPath(body, fill..color = ink.withValues(alpha: 0.95));
    canvas.drawRRect(RRect.fromRectAndRadius(const Rect.fromLTWH(17, 19, 30, 5), const Radius.circular(2.5)), fill..color = ink);
    canvas.drawRRect(RRect.fromRectAndRadius(const Rect.fromLTWH(28, 14.5, 8, 4.5), const Radius.circular(1.5)), fill..color = ink);
    final leaf = Path()
      ..moveTo(32, 47)
      ..cubicTo(26.5, 44.8, 24.8, 39.4, 27.2, 33.4)
      ..cubicTo(31.8, 33.6, 36.4, 36, 37.1, 41)
      ..cubicTo(37.4, 43.2, 36.7, 45.3, 35.5, 47)
      ..close();
    canvas.drawPath(leaf, fill..color = tile);
    final stem = Path()
      ..moveTo(31.8, 46.5)
      ..cubicTo(32.2, 42.7, 33.4, 39.6, 35.4, 37.1);
    canvas.drawPath(stem, Paint()
      ..color = ink
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.4
      ..strokeCap = StrokeCap.round);
    canvas.drawCircle(const Offset(46, 18), 4, fill..color = EcoColors.warning);
    canvas.drawCircle(const Offset(46, 18), 4, Paint()
      ..color = ink
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5);
  }

  @override
  bool shouldRepaint(_LogoPainter old) => old.light != light;
}

/// "ECO SMART / RWANDA" word mark.
class EcoWordmark extends StatelessWidget {
  const EcoWordmark({super.key, this.light = false, this.size = 26});
  final bool light;
  final double size;

  @override
  Widget build(BuildContext context) {
    final main = light ? Colors.white : EcoColors.darkGreen;
    return Column(mainAxisSize: MainAxisSize.min, children: [
      RichText(
        text: TextSpan(style: TextStyle(fontSize: size, fontWeight: FontWeight.w900, letterSpacing: 1.2, color: main), children: [
          const TextSpan(text: 'ECO '),
          TextSpan(text: 'SMART', style: TextStyle(color: light ? const Color(0xFFA7F3D0) : EcoColors.green)),
        ]),
      ),
      Text('R W A N D A', style: TextStyle(fontSize: size * 0.42, fontWeight: FontWeight.w700, letterSpacing: 4, color: main.withValues(alpha: 0.8))),
    ]);
  }
}

/// Green gradient header used at the top of role home screens.
class HeroHeader extends StatelessWidget {
  const HeroHeader({super.key, required this.title, this.subtitle, this.chips = const [], this.trailing, this.bottom});
  final String title;
  final String? subtitle;
  final List<Widget> chips;
  final Widget? trailing;
  final Widget? bottom;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(22),
          gradient: const LinearGradient(colors: [EcoColors.darkGreen, EcoColors.green], begin: Alignment.topLeft, end: Alignment.bottomRight),
          boxShadow: [BoxShadow(color: EcoColors.green.withValues(alpha: 0.25), blurRadius: 18, offset: const Offset(0, 8))],
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: const TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.w800)),
                if (subtitle != null) Padding(padding: const EdgeInsets.only(top: 4), child: Text(subtitle!, style: const TextStyle(color: Color(0xFFD1FAE5)))),
              ]),
            ),
            ?trailing,
          ]),
          if (chips.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: Wrap(spacing: 8, runSpacing: 8, children: chips)),
          if (bottom != null) Padding(padding: const EdgeInsets.only(top: 16), child: bottom!),
        ]),
      );
}

/// Small translucent chip for use on [HeroHeader].
class HeaderChip extends StatelessWidget {
  const HeaderChip(this.icon, this.label, {super.key});
  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.16), borderRadius: BorderRadius.circular(99)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(icon, size: 15, color: Colors.white),
          const SizedBox(width: 5),
          Flexible(child: Text(label, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w600))),
        ]),
      );
}

/// White stat on the hero header (value + label).
class HeaderStat extends StatelessWidget {
  const HeaderStat(this.value, this.label, {super.key});
  final String value;
  final String label;

  @override
  Widget build(BuildContext context) => Expanded(
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 8),
          decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(14)),
          child: Column(children: [
            Text(value, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.w800)),
            const SizedBox(height: 2),
            Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Color(0xFFD1FAE5), fontSize: 11)),
          ]),
        ),
      );
}

/// Square shortcut button (icon in a tinted circle + label).
class QuickAction extends StatelessWidget {
  const QuickAction({super.key, required this.icon, required this.label, required this.onTap, this.color = EcoColors.green, this.badge});
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final Color color;
  final String? badge;

  @override
  Widget build(BuildContext context) => Expanded(
        child: Card(
          child: InkWell(
            borderRadius: BorderRadius.circular(16),
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 4),
              child: Column(children: [
                Badge(
                  isLabelVisible: badge != null,
                  label: Text(badge ?? ''),
                  child: CircleAvatar(radius: 22, backgroundColor: color.withValues(alpha: 0.12), child: Icon(icon, color: color)),
                ),
                const SizedBox(height: 8),
                Text(label, textAlign: TextAlign.center, maxLines: 2, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
              ]),
            ),
          ),
        ),
      );
}

/// Coloured call-out card (payment alerts, tips, warnings).
class CalloutCard extends StatelessWidget {
  const CalloutCard({super.key, required this.color, required this.icon, required this.title, required this.message, this.action, this.onAction});
  final Color color;
  final IconData icon;
  final String title;
  final String message;
  final String? action;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.09),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: color.withValues(alpha: 0.35)),
        ),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, color: color, size: 28),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: TextStyle(fontWeight: FontWeight.w800, color: color, fontSize: 15)),
              const SizedBox(height: 3),
              Text(message, style: const TextStyle(fontSize: 13)),
              if (action != null)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: color, minimumSize: const Size(120, 40)),
                    onPressed: onAction,
                    child: Text(action!),
                  ),
                ),
            ]),
          ),
        ]),
      );
}

class StatusChip extends StatelessWidget {
  const StatusChip(this.status, {super.key, this.dense = false});
  final String? status;
  final bool dense;

  @override
  Widget build(BuildContext context) {
    final c = statusColor(status);
    return Container(
      padding: EdgeInsets.symmetric(horizontal: dense ? 8 : 10, vertical: dense ? 2 : 4),
      decoration: BoxDecoration(color: c.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(99)),
      child: Text(humanize(status), style: TextStyle(color: c, fontWeight: FontWeight.w700, fontSize: dense ? 11 : 12)),
    );
  }
}

class WasteChip extends StatelessWidget {
  const WasteChip(this.wasteType, {super.key});
  final String wasteType;

  @override
  Widget build(BuildContext context) {
    final perishable = wasteType == 'PERISHABLE';
    return Chip(
      visualDensity: VisualDensity.compact,
      avatar: Icon(perishable ? Icons.eco : Icons.recycling, size: 16, color: perishable ? EcoColors.green : EcoColors.info),
      label: Text(perishable ? 'Perishable' : 'Non-perishable', style: const TextStyle(fontSize: 12)),
      side: BorderSide.none,
      backgroundColor: (perishable ? EcoColors.green : EcoColors.info).withValues(alpha: 0.1),
    );
  }
}

/// Circular fill-level gauge.
class FillGauge extends StatelessWidget {
  const FillGauge({super.key, required this.percent, this.size = 120, this.label = 'full'});
  final double percent;
  final double size;
  final String label;

  @override
  Widget build(BuildContext context) => Semantics(
        label: 'Fill level ${percent.toStringAsFixed(0)} percent',
        child: SizedBox(
          width: size,
          height: size,
          child: CustomPaint(
            painter: _GaugePainter(percent.clamp(0, 100) / 100, fillColor(percent)),
            child: Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Text('${percent.toStringAsFixed(0)}%', style: TextStyle(fontSize: size * 0.22, fontWeight: FontWeight.w800)),
                Text(label, style: TextStyle(fontSize: size * 0.1, color: EcoColors.muted)),
              ]),
            ),
          ),
        ),
      );
}

class _GaugePainter extends CustomPainter {
  _GaugePainter(this.value, this.color);
  final double value;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final stroke = size.width * 0.1;
    final rect = Offset(stroke / 2, stroke / 2) & Size(size.width - stroke, size.height - stroke);
    final bg = Paint()
      ..color = const Color(0xFFEEF2EF)
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..strokeCap = StrokeCap.round;
    final fg = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect, math.pi * 0.75, math.pi * 1.5, false, bg);
    canvas.drawArc(rect, math.pi * 0.75, math.pi * 1.5 * value, false, fg);
  }

  @override
  bool shouldRepaint(_GaugePainter old) => old.value != value || old.color != color;
}

class FillBar extends StatelessWidget {
  const FillBar(this.percent, {super.key});
  final double percent;

  @override
  Widget build(BuildContext context) => ClipRRect(
        borderRadius: BorderRadius.circular(99),
        child: LinearProgressIndicator(value: percent.clamp(0, 100) / 100, minHeight: 8, color: fillColor(percent), backgroundColor: const Color(0xFFEEF2EF)),
      );
}

class BinCard extends StatelessWidget {
  const BinCard({super.key, required this.bin, this.onTap});
  final Bin bin;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final border = {'green': EcoColors.green, 'orange': EcoColors.warning, 'red': EcoColors.danger, 'gray': EcoColors.gray}[bin.colorState] ?? EcoColors.gray;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Container(
          decoration: BoxDecoration(border: Border(left: BorderSide(color: border, width: 6))),
          padding: const EdgeInsets.all(16),
          child: Row(children: [
            FillGauge(percent: bin.fillPercent, size: 96),
            const SizedBox(width: 16),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Icon(bin.isPerishable ? Icons.eco : Icons.recycling, color: bin.isPerishable ? EcoColors.green : EcoColors.info, size: 20),
                  const SizedBox(width: 6),
                  Expanded(child: Text(bin.title, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16), overflow: TextOverflow.ellipsis)),
                ]),
                Text(bin.code, style: const TextStyle(color: EcoColors.muted, fontSize: 12)),
                const SizedBox(height: 8),
                Text('${fmtKg(bin.weightKg)} of ${fmtKg(bin.maxWeightKg)}', style: const TextStyle(fontWeight: FontWeight.w600)),
                const SizedBox(height: 6),
                Row(children: [StatusChip(bin.status, dense: true), const Spacer(), Text(timeAgo(bin.lastReadingAt), style: const TextStyle(fontSize: 11, color: EcoColors.muted))]),
              ]),
            ),
          ]),
        ),
      ),
    );
  }
}

class KpiTile extends StatelessWidget {
  const KpiTile({super.key, required this.label, required this.value, required this.icon, this.color = EcoColors.green, this.onTap});
  final String label;
  final String value;
  final IconData icon;
  final Color color;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => Card(
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(16),
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Row(children: [
              CircleAvatar(backgroundColor: color.withValues(alpha: 0.12), child: Icon(icon, color: color)),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(value, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
                  Text(label, style: const TextStyle(fontSize: 12, color: EcoColors.muted)),
                ]),
              ),
            ]),
          ),
        ),
      );
}

class SectionTitle extends StatelessWidget {
  const SectionTitle(this.text, {super.key, this.trailing});
  final String text;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 20, 4, 8),
        child: Row(children: [Expanded(child: Text(text, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800))), ?trailing]),
      );
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.title, this.message});
  final IconData icon;
  final String title;
  final String? message;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 40, horizontal: 24),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Icon(icon, size: 56, color: const Color(0xFFCBD5E1)),
          const SizedBox(height: 12),
          Text(title, textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
          if (message != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(message!, textAlign: TextAlign.center, style: const TextStyle(color: EcoColors.muted))),
        ]),
      );
}

class ErrorView extends StatelessWidget {
  const ErrorView({super.key, required this.error, required this.onRetry});
  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final offline = error is ApiException && (error as ApiException).isNetwork;
    return Padding(
      padding: const EdgeInsets.all(24),
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        Icon(offline ? Icons.cloud_off : Icons.error_outline, size: 56, color: offline ? EcoColors.gray : EcoColors.danger),
        const SizedBox(height: 12),
        Text(offline ? 'You are offline' : 'Something went wrong', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
        const SizedBox(height: 6),
        Text(error.toString(), textAlign: TextAlign.center, style: const TextStyle(color: EcoColors.muted)),
        const SizedBox(height: 16),
        OutlinedButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: const Text('Try again')),
      ]),
    );
  }
}

/// FutureBuilder with loading / error / pull-to-refresh handled consistently.
class AsyncView<T> extends StatefulWidget {
  const AsyncView({super.key, required this.load, required this.builder, this.refreshEvery});
  final Future<T> Function() load;
  final Widget Function(BuildContext context, T data, Future<void> Function() reload) builder;
  final Duration? refreshEvery;

  @override
  State<AsyncView<T>> createState() => _AsyncViewState<T>();
}

class _AsyncViewState<T> extends State<AsyncView<T>> {
  late Future<T> _future;
  T? _last;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _future = widget.load();
    if (widget.refreshEvery != null) {
      _timer = Timer.periodic(widget.refreshEvery!, (_) async {
        try {
          final v = await widget.load();
          if (mounted) setState(() => _future = Future.value(v));
        } catch (_) {/* keep showing the last data */}
      });
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> reload() async {
    final f = widget.load();
    setState(() => _future = f);
    try {
      await f;
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<T>(
        future: _future,
        builder: (context, snap) {
          if (snap.hasData) _last = snap.data;
          if (snap.connectionState != ConnectionState.done && _last == null) {
            return const Center(child: Padding(padding: EdgeInsets.all(32), child: CircularProgressIndicator()));
          }
          if (snap.hasError && _last == null) {
            return Center(child: ErrorView(error: snap.error!, onRetry: reload));
          }
          return RefreshIndicator(onRefresh: reload, child: widget.builder(context, (snap.data ?? _last) as T, reload));
        },
      );
}

Future<bool> confirm(BuildContext context, String title, String message, {String ok = 'Confirm', bool danger = false}) async =>
    await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(title),
        content: Text(message),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          FilledButton(
            style: danger ? FilledButton.styleFrom(backgroundColor: EcoColors.danger, minimumSize: const Size(88, 40)) : FilledButton.styleFrom(minimumSize: const Size(88, 40)),
            onPressed: () => Navigator.pop(c, true),
            child: Text(ok),
          ),
        ],
      ),
    ) ??
    false;

Future<String?> askText(BuildContext context, String title, {String label = 'Reason', bool required = true}) async {
  final ctrl = TextEditingController();
  final formKey = GlobalKey<FormState>();
  return showDialog<String>(
    context: context,
    builder: (c) => AlertDialog(
      title: Text(title),
      content: Form(
        key: formKey,
        child: TextFormField(controller: ctrl, autofocus: true, maxLines: 3, decoration: InputDecoration(labelText: label),
            validator: (v) => required && (v == null || v.trim().isEmpty) ? 'Required' : null),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(c), child: const Text('Cancel')),
        FilledButton(style: FilledButton.styleFrom(minimumSize: const Size(88, 40)), onPressed: () {
          if (formKey.currentState!.validate()) Navigator.pop(c, ctrl.text.trim());
        }, child: const Text('Submit')),
      ],
    ),
  );
}

void showMessage(BuildContext context, String message, {bool error = false, bool warning = false}) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(
      content: Text(message),
      backgroundColor: error ? EcoColors.danger : (warning ? EcoColors.warning : EcoColors.darkGreen),
    ));
}

/// Runs an API action with a progress overlay and standard success/error messages.
/// A null result from the offline queue means "saved offline".
Future<bool> runAction(BuildContext context, Future<dynamic> Function() action, {required String success}) async {
  final nav = Navigator.of(context, rootNavigator: true);
  showDialog(context: context, barrierDismissible: false, builder: (_) => const Center(child: CircularProgressIndicator()));
  try {
    final res = await action();
    nav.pop();
    if (!context.mounted) return true;
    if (res == null) {
      showMessage(context, 'Saved offline. It will be sent automatically when you are back online.', warning: true);
    } else {
      showMessage(context, success);
    }
    return true;
  } catch (e) {
    nav.pop();
    if (context.mounted) showMessage(context, e.toString(), error: true);
    return false;
  }
}
