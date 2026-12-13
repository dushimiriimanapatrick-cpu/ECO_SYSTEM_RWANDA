import '../core/formatters.dart';

/// none · due (pay this month) · reminder (month ended unpaid) · overdue (grace period over).
enum BillingAlert { none, due, reminder, overdue }

BillingAlert alertFrom(String? v) => switch (v) {
      'due' => BillingAlert.due,
      'reminder' => BillingAlert.reminder,
      'overdue' => BillingAlert.overdue,
      _ => BillingAlert.none,
    };

class PaymentItem {
  final int id;
  final String code;
  final String periodLabel;
  final double amount;
  final String method;
  final String methodLabel;
  final String phone;
  final String reference;
  final String status;
  final String failureReason;
  final DateTime? paidAt;
  final DateTime? createdAt;

  PaymentItem.fromJson(Map<String, dynamic> j)
      : id = j['id'] as int,
        code = j['code'] ?? '',
        periodLabel = j['period_label'] ?? '',
        amount = toDouble(j['amount']),
        method = j['method'] ?? '',
        methodLabel = j['method_label'] ?? '',
        phone = j['phone_number'] ?? '',
        reference = j['reference'] ?? '',
        status = j['status'] ?? '',
        failureReason = j['failure_reason'] ?? j['detail'] ?? '',
        paidAt = toDate(j['paid_at']),
        createdAt = toDate(j['created_at']);

  bool get successful => status == 'SUCCESSFUL';
}

class Bill {
  final int id;
  final String code;
  final String periodLabel;
  final DateTime? period;
  final double amount;
  final double amountPaid;
  final double balance;
  final String status;
  final BillingAlert alert;
  final DateTime? dueDate;
  final DateTime? graceUntil;
  final DateTime? paidAt;
  final String zoneName;
  final List<PaymentItem> payments;

  Bill.fromJson(Map<String, dynamic> j)
      : id = j['id'] as int,
        code = j['code'] ?? '',
        periodLabel = j['period_label'] ?? '',
        period = toDate(j['period']),
        amount = toDouble(j['amount']),
        amountPaid = toDouble(j['amount_paid']),
        balance = toDouble(j['balance']),
        status = j['status'] ?? '',
        alert = alertFrom(j['alert_level']),
        dueDate = toDate(j['due_date']),
        graceUntil = toDate(j['grace_until']),
        paidAt = toDate(j['paid_at']),
        zoneName = j['zone_name'] ?? '',
        payments = ((j['payments'] as List?) ?? []).map((e) => PaymentItem.fromJson(e as Map<String, dynamic>)).toList();

  bool get isOpen => status == 'UNPAID' || status == 'OVERDUE';
}

class BillingSummary {
  final bool linked;
  final BillingAlert alert;
  final String title;
  final String message;
  final double monthlyFee;
  final double outstanding;
  final double totalPaid;
  final int graceDays;
  final String zoneName;
  final String householdName;
  final List<Bill> openBills;
  final Bill? currentBill;

  BillingSummary.fromJson(Map<String, dynamic> j)
      : linked = j['linked'] != false,
        alert = alertFrom(j['alert']),
        title = j['alert_title'] ?? '',
        message = j['alert_message'] ?? j['detail'] ?? '',
        monthlyFee = toDouble(j['monthly_fee']),
        outstanding = toDouble(j['outstanding_amount']),
        totalPaid = toDouble(j['total_paid']),
        graceDays = (j['grace_days'] as num?)?.toInt() ?? 5,
        zoneName = (j['zone'] as Map?)?['name'] ?? '',
        householdName = (j['household'] as Map?)?['name'] ?? '',
        openBills = ((j['open_bills'] as List?) ?? []).map((e) => Bill.fromJson(e as Map<String, dynamic>)).toList(),
        currentBill = j['current_bill'] == null ? null : Bill.fromJson(j['current_bill'] as Map<String, dynamic>);

  bool get needsAttention => alert == BillingAlert.reminder || alert == BillingAlert.overdue;
  Bill? get nextToPay => openBills.isEmpty ? null : openBills.first;
}
