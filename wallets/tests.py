from django.test import TestCase

# Create your tests here.

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from wallets.models import Recharge, WalletTransaction
from wallets.services import initiate_recharge, process_mock_callback


class WalletTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="wallet-user", password="password")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_wallet_is_created_for_user(self):
        self.assertEqual(self.user.wallet.balance, Decimal("0.00"))

    def test_successful_recharge_callback_is_idempotent(self):
        recharge = initiate_recharge(self.user, "125.50", "wallet-ref-1")
        process_mock_callback(recharge.reference, Recharge.Status.SUCCESS)
        process_mock_callback(recharge.reference, Recharge.Status.SUCCESS)
        self.user.wallet.refresh_from_db()
        recharge.refresh_from_db()
        self.assertEqual(self.user.wallet.balance, Decimal("125.50"))
        self.assertEqual(recharge.status, Recharge.Status.SUCCESS)
        self.assertEqual(WalletTransaction.objects.filter(wallet=self.user.wallet).count(), 1)
        ledger = WalletTransaction.objects.get(wallet=self.user.wallet)
        self.assertEqual(ledger.balance_before, Decimal("0.00"))
        self.assertEqual(ledger.balance_after, Decimal("125.50"))

    def test_ledger_entries_cannot_be_updated_or_deleted(self):
        recharge = initiate_recharge(self.user, "25.00", "immutable-ledger")
        ledger = process_mock_callback(recharge.reference, Recharge.Status.SUCCESS).wallet_transaction
        ledger.description = "edited"
        with self.assertRaises(ValidationError):
            ledger.save()
        with self.assertRaises(ValidationError):
            ledger.delete()

    def test_invalid_recharge_amount_is_rejected(self):
        for amount in ("0", "-1", "100000.01"):
            response = self.client.post("/api/wallet/recharge/", {"amount": amount, "reference": f"bad-{amount}"})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.user.wallet.balance, Decimal("0.00"))

    def test_repeated_recharge_reference_does_not_duplicate(self):
        first = initiate_recharge(self.user, "50.00", "same-reference")
        second = initiate_recharge(self.user, "50.00", "same-reference")
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Recharge.objects.count(), 1)

    def test_recharge_callback_endpoint_credits_only_once(self):
        response = self.client.post("/api/wallet/recharge/", {"amount": "60.00", "reference": "api-reference"})
        self.assertEqual(response.status_code, 201)
        url = "/api/wallet/recharges/api-reference/mock-callback/"
        self.assertEqual(self.client.post(url, {"status": "success"}).status_code, 200)
        self.assertEqual(self.client.post(url, {"status": "success"}).status_code, 200)
        self.user.wallet.refresh_from_db()
        self.assertEqual(self.user.wallet.balance, Decimal("60.00"))
