from rest_framework import serializers

from consultations.models import ConsultationSession, SessionBilling


class SessionCreateSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField(required=False)


class AssignSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField()


class SessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConsultationSession
        fields = [
            "id", "user", "provider", "status", "rate_per_minute", "started_at", "ended_at",
            "ended_by", "termination_reason", "duration_seconds", "billed_minutes", "total_charged",
            "created_at", "updated_at",
        ]
        read_only_fields = fields


class SessionBillingSerializer(serializers.ModelSerializer):
    class Meta:
        model = SessionBilling
        fields = ["minute_number", "amount", "idempotency_key", "created_at"]
        read_only_fields = fields
