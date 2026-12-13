"""Mobile-money gateway abstraction.

``SimulatedGateway`` (default, development and demos) approves every request at once,
except phone numbers ending in 0000, which it declines so the failure path can be
tested. A production deployment plugs a real provider (MTN MoMo Collections API,
Airtel Money) in here and selects it with ``BILLING_GATEWAY``.
"""
import re
import uuid
from dataclasses import dataclass

from django.conf import settings

# Rwanda mobile prefixes: MTN 078/079, Airtel 072/073.
PREFIXES = {"MTN_MOMO": ("78", "79"), "AIRTEL_MONEY": ("72", "73")}


def normalize_phone(raw):
    """Return the number as +2507XXXXXXXX, or None when it is not a Rwandan mobile number."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("250"):
        digits = digits[3:]
    if digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 9 or not digits.startswith("7"):
        return None
    return f"+250{digits}"


def phone_matches_method(phone, method):
    return phone[4:6] in PREFIXES.get(method, ())


@dataclass
class ChargeResult:
    success: bool
    reference: str
    provider: str
    message: str = ""


class SimulatedGateway:
    name = "simulated"

    def charge(self, *, method, phone, amount, description):
        if phone.endswith("0000"):
            return ChargeResult(False, "", self.name, "The payment was declined by the mobile-money provider.")
        prefix = "MP" if method == "MTN_MOMO" else "AM"
        return ChargeResult(True, f"{prefix}{uuid.uuid4().hex[:10].upper()}", self.name, "Approved")


def get_gateway():
    name = getattr(settings, "BILLING_GATEWAY", "simulated")
    if name == "simulated":
        return SimulatedGateway()
    raise NotImplementedError(f"Payment gateway '{name}' is not configured.")
