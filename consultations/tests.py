from django.test import TestCase

# Create your tests here.

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from consultations.models import ConsultationSession, SessionBilling
from wallets.models import Recharge, WalletTransaction
from wallets.services import initiate_recharge, process_mock_callback


class ConsultationAPITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="customer", password="password", role=User.Role.USER)
        self.provider = User.objects.create_user(username="provider", password="password", role=User.Role.PROVIDER)
        self.other_user = User.objects.create_user(username="other", password="password", role=User.Role.USER)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.start_time = timezone.now().replace(microsecond=0)

    def recharge(self, amount, reference):
        pending = initiate_recharge(self.user, amount, reference)
        process_mock_callback(pending.reference, Recharge.Status.SUCCESS)

    def create_accepted_session(self):
        response = self.client.post("/api/sessions/", {"provider_id": self.provider.id}, format="json")
        self.assertEqual(response.status_code, 201)
        session_id = response.data["id"]
        provider_client = APIClient()
        provider_client.force_authenticate(self.provider)
        accepted = provider_client.post(f"/api/sessions/{session_id}/accept/")
        self.assertEqual(accepted.status_code, 200)
        return session_id, provider_client

    def test_start_requires_five_minutes_of_balance(self):
        self.recharge("249.99", "below-minimum")
        session_id, _ = self.create_accepted_session()
        response = self.client.post(f"/api/sessions/{session_id}/start/")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "insufficient_start_balance")
        self.assertEqual(ConsultationSession.objects.get(pk=session_id).status, ConsultationSession.Status.ACCEPTED)

    def test_happy_path_bills_two_minutes_and_end_is_repeatable(self):
        self.recharge("300.00", "happy-recharge")
        session_id, _ = self.create_accepted_session()
        with patch("consultations.services.timezone.now", return_value=self.start_time):
            started = self.client.post(f"/api/sessions/{session_id}/start/")
        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.data["rate_per_minute"], "50.00")
        due_time = self.start_time + timedelta(minutes=2, seconds=30)
        with patch("consultations.services.timezone.now", return_value=due_time):
            billed = self.client.post(f"/api/sessions/{session_id}/bill/")
            duplicate = self.client.post(f"/api/sessions/{session_id}/bill/")
        self.assertEqual(billed.data["charged_minutes"], [1, 2])
        self.assertEqual(duplicate.data["charged_minutes"], [])
        self.user.wallet.refresh_from_db()
        self.assertEqual(self.user.wallet.balance, Decimal("200.00"))
        self.assertEqual(SessionBilling.objects.filter(session_id=session_id).count(), 2)
        end_time = self.start_time + timedelta(minutes=2, seconds=45)
        with patch("consultations.services.timezone.now", return_value=end_time):
            ended = self.client.post(f"/api/sessions/{session_id}/end/")
            repeated = self.client.post(f"/api/sessions/{session_id}/end/")
        self.assertEqual(ended.status_code, 200)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(ended.data["duration_seconds"], 165)
        self.assertEqual(ended.data["total_charged"], "100.00")
        self.assertEqual(WalletTransaction.objects.filter(wallet=self.user.wallet, transaction_type="DEBIT").count(), 2)

    def test_exact_minute_is_due_and_just_under_is_not(self):
        self.recharge("300.00", "boundary-recharge")
        session_id, _ = self.create_accepted_session()
        with patch("consultations.services.timezone.now", return_value=self.start_time):
            self.client.post(f"/api/sessions/{session_id}/start/")
        with patch("consultations.services.timezone.now", return_value=self.start_time + timedelta(seconds=59, microseconds=999999)):
            early = self.client.post(f"/api/sessions/{session_id}/bill/")
        self.assertEqual(early.data["charged_minutes"], [])
        with patch("consultations.services.timezone.now", return_value=self.start_time + timedelta(minutes=1)):
            exact = self.client.post(f"/api/sessions/{session_id}/bill/")
        self.assertEqual(exact.data["charged_minutes"], [1])

    def test_insufficient_balance_ends_session_without_negative_balance(self):
        self.recharge("250.00", "low-balance-recharge")
        session_id, _ = self.create_accepted_session()
        with patch("consultations.services.timezone.now", return_value=self.start_time):
            self.client.post(f"/api/sessions/{session_id}/start/")
        with patch("consultations.services.timezone.now", return_value=self.start_time + timedelta(minutes=6)):
            response = self.client.post(f"/api/sessions/{session_id}/bill/")
        self.user.wallet.refresh_from_db()
        session = ConsultationSession.objects.get(pk=session_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(session.status, ConsultationSession.Status.COMPLETED)
        self.assertEqual(session.ended_by, ConsultationSession.EndedBy.SYSTEM)
        self.assertEqual(session.termination_reason, "insufficient_balance")
        self.assertEqual(session.duration_seconds, 360)
        self.assertEqual(session.billed_minutes, 5)
        self.assertEqual(self.user.wallet.balance, Decimal("0.00"))

    def test_failed_billing_write_rolls_back_wallet_ledger_and_session(self):
        self.recharge("300.00", "rollback-recharge")
        session_id, _ = self.create_accepted_session()
        with patch("consultations.services.timezone.now", return_value=self.start_time):
            self.client.post(f"/api/sessions/{session_id}/start/")
        due_time = self.start_time + timedelta(minutes=1)
        with patch("consultations.services.timezone.now", return_value=due_time):
            with patch("consultations.services.SessionBilling.objects.create", side_effect=RuntimeError("write failed")):
                with self.assertRaises(RuntimeError):
                    self.client.post(f"/api/sessions/{session_id}/bill/")
        self.user.wallet.refresh_from_db()
        session = ConsultationSession.objects.get(pk=session_id)
        self.assertEqual(self.user.wallet.balance, Decimal("300.00"))
        self.assertEqual(session.billed_minutes, 0)
        self.assertEqual(session.total_charged, Decimal("0.00"))
        self.assertFalse(SessionBilling.objects.filter(session_id=session_id).exists())
        self.assertEqual(WalletTransaction.objects.filter(wallet=self.user.wallet, transaction_type="DEBIT").count(), 0)

    def test_invalid_transition_and_session_ownership(self):
        session_id, _ = self.create_accepted_session()
        premature_end = self.client.post(f"/api/sessions/{session_id}/end/")
        self.assertEqual(premature_end.status_code, 400)
        other_client = APIClient()
        other_client.force_authenticate(self.other_user)
        inaccessible = other_client.get(f"/api/sessions/{session_id}/")
        self.assertEqual(inaccessible.status_code, 404)

    def test_second_active_session_is_rejected(self):
        self.recharge("500.00", "two-session-funds")
        first_id, _ = self.create_accepted_session()
        second_response = self.client.post("/api/sessions/", {"provider_id": self.provider.id}, format="json")
        second_id = second_response.data["id"]
        provider_client = APIClient()
        provider_client.force_authenticate(self.provider)
        provider_client.post(f"/api/sessions/{second_id}/accept/")
        with patch("consultations.services.timezone.now", return_value=self.start_time):
            self.assertEqual(self.client.post(f"/api/sessions/{first_id}/start/").status_code, 200)
            response = self.client.post(f"/api/sessions/{second_id}/start/")
        self.assertEqual(response.status_code, 409)

    def test_provider_can_end_session(self):
        self.recharge("300.00", "provider-end-funds")
        session_id, provider_client = self.create_accepted_session()
        with patch("consultations.services.timezone.now", return_value=self.start_time):
            self.client.post(f"/api/sessions/{session_id}/start/")
        with patch("consultations.services.timezone.now", return_value=self.start_time + timedelta(seconds=20)):
            response = provider_client.post(f"/api/sessions/{session_id}/end/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["ended_by"], ConsultationSession.EndedBy.PROVIDER)
