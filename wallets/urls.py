from django.urls import path

from wallets.views import MockRechargeCallbackView, RechargeView, WalletTransactionsView, WalletView

urlpatterns = [
    path("wallet/", WalletView.as_view(), name="wallet"),
    path("wallet/transactions/", WalletTransactionsView.as_view(), name="wallet-transactions"),
    path("wallet/recharge/", RechargeView.as_view(), name="wallet-recharge"),
    path("wallet/recharges/<str:reference>/mock-callback/", MockRechargeCallbackView.as_view(), name="mock-recharge-callback"),
]
