from django.db import models

# Create your models here.

from django.conf import settings
from django.db import models
from django.db.models import Q

from wallets.models import WalletTransaction


class ConsultationSession(models.Model):
    class Status(models.TextChoices):
        UNASSIGNED = "unassigned", "Unassigned"
        ASSIGNED = "assigned", "Assigned"
        ACCEPTED = "accepted_by_provider", "Accepted by provider"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class EndedBy(models.TextChoices):
        USER = "user", "User"
        PROVIDER = "provider", "Provider"
        SYSTEM = "system", "System"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="consultation_sessions")
    provider = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="provided_sessions")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.UNASSIGNED)
    rate_per_minute = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.CharField(max_length=8, choices=EndedBy.choices, blank=True)
    termination_reason = models.CharField(max_length=64, blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    billed_minutes = models.PositiveIntegerField(default=0)
    total_charged = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["user"], condition=Q(status="in_progress"), name="one_active_session_per_user"),
            models.CheckConstraint(condition=Q(total_charged__gte=0), name="session_total_nonnegative"),
            models.CheckConstraint(condition=Q(billed_minutes__gte=0), name="session_billed_minutes_nonnegative"),
        ]


class SessionBilling(models.Model):
    session = models.ForeignKey(ConsultationSession, on_delete=models.PROTECT, related_name="billing_records")
    minute_number = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    idempotency_key = models.CharField(max_length=180, unique=True)
    wallet_transaction = models.OneToOneField(WalletTransaction, on_delete=models.PROTECT, related_name="session_billing")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["minute_number"]
        constraints = [
            models.UniqueConstraint(fields=["session", "minute_number"], name="unique_session_billing_minute"),
            models.CheckConstraint(condition=Q(minute_number__gt=0), name="billing_minute_positive"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="billing_amount_positive"),
        ]
