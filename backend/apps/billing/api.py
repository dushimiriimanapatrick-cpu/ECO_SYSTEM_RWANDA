from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.core import scoping
from apps.core.permissions import SUPERVISOR_ROLES, has_role

from . import services
from .models import MonthlyBill, Payment


class PaymentSerializer(serializers.ModelSerializer):
    method_label = serializers.CharField(source="get_method_display", read_only=True)
    bill_code = serializers.CharField(source="bill.code", read_only=True)
    period_label = serializers.CharField(source="bill.period_label", read_only=True)
    household_name = serializers.CharField(source="household.name", read_only=True)
    paid_by_name = serializers.CharField(source="paid_by.display_name", read_only=True, default=None)
    recorded_by_name = serializers.CharField(source="recorded_by.display_name", read_only=True, default=None)

    class Meta:
        model = Payment
        fields = ["id", "code", "bill", "bill_code", "period_label", "household", "household_name", "amount", "method",
                  "method_label", "phone_number", "provider", "reference", "status", "failure_reason", "paid_by_name",
                  "recorded_by_name", "paid_at", "created_at"]
        read_only_fields = fields


class MonthlyBillSerializer(serializers.ModelSerializer):
    household_name = serializers.CharField(source="household.name", read_only=True)
    household_code = serializers.CharField(source="household.code", read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    period_label = serializers.CharField(read_only=True)
    balance = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    alert_level = serializers.SerializerMethodField()
    payments = serializers.SerializerMethodField()

    class Meta:
        model = MonthlyBill
        fields = ["id", "code", "household", "household_name", "household_code", "zone", "zone_name", "period", "period_label",
                  "amount", "amount_paid", "balance", "status", "alert_level", "due_date", "grace_until", "paid_at",
                  "notes", "payments", "created_at"]
        read_only_fields = fields

    def get_alert_level(self, bill):
        return bill.alert_level(self.context.get("today") or timezone.localdate())

    def get_payments(self, bill):
        return PaymentSerializer([p for p in bill.payments.all() if p.status == Payment.Status.SUCCESSFUL], many=True).data


class PaySerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    phone_number = serializers.CharField(required=False, allow_blank=True)
    reference = serializers.CharField(required=False, allow_blank=True, max_length=80)


class MonthlyBillViewSet(viewsets.ReadOnlyModelViewSet):
    """Monthly bills, scoped by role. Households pay their own bills; staff record cash/bank payments."""

    serializer_class = MonthlyBillSerializer
    filterset_fields = ["status", "zone", "household", "period"]
    search_fields = ["code", "household__name", "household__code"]
    ordering_fields = ["period", "amount", "due_date", "status"]

    def get_queryset(self):
        return scoping.bills(self.request.user).prefetch_related("payments")

    def _is_staff(self, bill):
        user = self.request.user
        if user.is_monitor_role:
            return True
        return user.role == Role.ZONE_MANAGER and bill.zone_id in (scoping.managed_zone_ids(user) or [])

    @extend_schema(request=PaySerializer, responses=PaymentSerializer)
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        bill = self.get_object()
        staff = self._is_staff(bill)
        if not staff and request.user.role != Role.HOUSEHOLD:
            raise PermissionDenied("You cannot pay this bill.")
        data = PaySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payment = services.pay_bill(bill, user=request.user, staff=staff, **data.validated_data)
        body = PaymentSerializer(payment).data
        if payment.status == Payment.Status.FAILED:
            body["detail"] = payment.failure_reason
            return Response(body, status=status.HTTP_402_PAYMENT_REQUIRED)
        return Response(body, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=MonthlyBillSerializer)
    @action(detail=True, methods=["post"])
    def waive(self, request, pk=None):
        if not has_role(request.user, Role.SUPER_ADMIN, Role.ADMIN):
            raise PermissionDenied("Only administrators can waive a bill.")
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            return Response({"reason": ["A reason is required."]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(MonthlyBillSerializer(services.waive_bill(self.get_object(), user=request.user, reason=reason)).data)

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"])
    def generate(self, request):
        if not has_role(request.user, Role.SUPER_ADMIN, Role.ADMIN):
            raise PermissionDenied("Only administrators can generate bills.")
        return Response(services.run_billing())


class PaymentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PaymentSerializer
    filterset_fields = ["status", "method", "household", "bill"]
    search_fields = ["code", "reference", "household__name", "phone_number"]

    def get_queryset(self):
        return scoping.payments(self.request.user)


def household_of(user):
    membership = (user.household_memberships.filter(is_active=True).select_related("household__zone")
                  .order_by("-is_primary").first())
    return membership.household if membership else None


@extend_schema(responses=OpenApiTypes.OBJECT, tags=["billing"])
class BillingSummaryView(APIView):
    """Household: own billing status and payment alert. Supervisors: collection totals for their zones."""

    def get(self, request):
        user = request.user
        if user.role == Role.HOUSEHOLD:
            household = household_of(user)
            if household is None:
                return Response({"linked": False, "alert": "none", "detail": "Your account is not linked to a household yet."})
            return Response({"linked": True, **services.household_summary(household)})
        if has_role(user, *SUPERVISOR_ROLES):
            return Response(services.zone_summary(scoping.zone_ids_for(user)))
        raise PermissionDenied("Billing is not available for your role.")
