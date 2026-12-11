from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction

from config.exceptions import DomainError
from wallets.models import Recharge, Wallet, WalletTransaction


class MockPaymentProvider:
    """Development-only stand-in for a payment provider callback."""

    @staticmethod
    def confirm(status):
        if status not in (Recharge.Status.SUCCESS, Recharge.Status.FAILED):
            raise DomainError("Callback status must be success or failed.", "invalid_callback")
        return status


def _validated_amount(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise DomainError("Amount must be a valid decimal value.", "invalid_amount")
    if not amount.is_finite() or amount < settings.RECHARGE_MIN_AMOUNT or amount > settings.RECHARGE_MAX_AMOUNT:
        raise DomainError("Amount is outside the permitted recharge limits.", "invalid_amount")
    if amount.as_tuple().exponent < -2:
        raise DomainError("Amount may have at most two decimal places.", "invalid_amount")
    return amount.quantize(Decimal("0.01"))


@transaction.atomic
def initiate_recharge(user, amount, reference):
    amount = _validated_amount(amount)
    if not reference or len(reference) > 120:
        raise DomainError("A reference of 1 to 120 characters is required.", "invalid_reference")
    recharge, created = Recharge.objects.get_or_create(
        reference=reference,
        defaults={"user": user, "amount": amount},
    )
    if not created and (recharge.user_id != user.id or recharge.amount != amount):
        raise DomainError("This reference is already used for a different recharge.", "duplicate_reference", 409)
    return recharge


@transaction.atomic
def process_mock_callback(reference, status):
    status = MockPaymentProvider.confirm(status)
    try:
        recharge = Recharge.objects.select_for_update().get(reference=reference)
    except Recharge.DoesNotExist:
        raise DomainError("Recharge reference was not found.", "recharge_not_found", 404)
    if recharge.status == status:
        return recharge
    if recharge.status != Recharge.Status.PENDING:
        raise DomainError("A completed recharge cannot change status.", "invalid_recharge_transition", 409)
    if status == Recharge.Status.FAILED:
        recharge.status = status
        recharge.save(update_fields=["status", "updated_at"])
        return recharge

    wallet = Wallet.objects.select_for_update().get(user=recharge.user)
    before = wallet.balance
    after = before + recharge.amount
    ledger = WalletTransaction.objects.create(
        wallet=wallet,
        transaction_type=WalletTransaction.Type.CREDIT,
        amount=recharge.amount,
        balance_before=before,
        balance_after=after,
        reference=f"recharge:{recharge.reference}",
        description="Mock wallet recharge",
    )
    wallet.balance = after
    wallet.save(update_fields=["balance", "updated_at"])
    recharge.status = Recharge.Status.SUCCESS
    recharge.wallet_transaction = ledger
    recharge.save(update_fields=["status", "wallet_transaction", "updated_at"])
    return recharge

