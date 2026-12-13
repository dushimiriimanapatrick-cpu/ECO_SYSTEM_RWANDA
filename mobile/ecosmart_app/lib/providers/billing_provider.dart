import 'package:flutter/foundation.dart';

import '../models/billing.dart';
import '../services/repository.dart';

/// Household billing status shared by the home screen, the payments tab and the
/// account-wide payment alert banner. Refresh after a payment so every view updates.
class BillingState extends ChangeNotifier {
  BillingState(this.repo);
  final Repository repo;

  BillingSummary? summary;
  bool loading = false;
  Object? error;

  Future<BillingSummary?> refresh() async {
    loading = true;
    notifyListeners();
    try {
      summary = await repo.billingSummary();
      error = null;
    } catch (e) {
      error = e;
    } finally {
      loading = false;
      notifyListeners();
    }
    return summary;
  }

  /// Update from data already loaded elsewhere (e.g. the dashboard summary).
  void set(BillingSummary value) {
    summary = value;
    error = null;
    notifyListeners();
  }

  void clear() {
    summary = null;
    error = null;
    notifyListeners();
  }
}
