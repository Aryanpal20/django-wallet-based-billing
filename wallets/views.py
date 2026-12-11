from django.shortcuts import render

# Create your views here.

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.exceptions import DomainError
from wallets.models import Recharge
from wallets.serializers import RechargeSerializer, WalletSerializer, WalletTransactionSerializer
from wallets.services import initiate_recharge, process_mock_callback


class RechargeInputSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    reference = serializers.CharField(max_length=120)


class CallbackInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[Recharge.Status.SUCCESS, Recharge.Status.FAILED])


class WalletView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(WalletSerializer(request.user.wallet).data)


class WalletTransactionsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        transactions = request.user.wallet.transactions.all()
        return Response(WalletTransactionSerializer(transactions, many=True).data)


class RechargeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = RechargeInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        recharge = initiate_recharge(request.user, **serializer.validated_data)
        return Response(RechargeSerializer(recharge).data, status=201)


class MockRechargeCallbackView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, reference):
        serializer = CallbackInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not Recharge.objects.filter(reference=reference, user=request.user).exists():
            raise DomainError("Recharge reference was not found.", "recharge_not_found", 404)
        recharge = process_mock_callback(reference, serializer.validated_data["status"])
        return Response(RechargeSerializer(recharge).data)
