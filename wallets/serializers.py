from rest_framework import serializers

from wallets.models import Recharge, Wallet, WalletTransaction


class WalletSerializer(serializers.ModelSerializer):
    class Meta:
        model = Wallet
        fields = ["balance", "currency", "updated_at"]
        read_only_fields = fields


class WalletTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletTransaction
        fields = ["transaction_type", "amount", "balance_before", "balance_after", "reference", "description", "created_at"]
        read_only_fields = fields


class RechargeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Recharge
        fields = ["amount", "reference", "status", "created_at", "updated_at"]
        read_only_fields = ["status", "created_at", "updated_at"]
