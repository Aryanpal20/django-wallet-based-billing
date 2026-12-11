from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from accounts.models import User
from config.exceptions import DomainError
from consultations.models import ConsultationSession, SessionBilling
from wallets.models import Wallet, WalletTransaction


def _session_for_update(session_id):
    try:
        return ConsultationSession.objects.select_for_update().get(pk=session_id)
    except ConsultationSession.DoesNotExist:
        raise DomainError("Session was not found.", "session_not_found", 404)


def _require_role(user, role):
    if user.role != role:
        raise DomainError(f"This action requires the {role.lower()} role.", "forbidden", 403)


def _require_owner(session, user):
    if session.user_id != user.id:
        raise DomainError("You do not have access to this session.", "forbidden", 403)


@transaction.atomic
def create_session(user, provider_id=None):
    _require_role(user, User.Role.USER)
    provider = None
    status = ConsultationSession.Status.UNASSIGNED
    if provider_id is not None:
        try:
            provider = User.objects.get(pk=provider_id, role=User.Role.PROVIDER)
        except User.DoesNotExist:
            raise DomainError("Provider was not found.", "provider_not_found", 404)
        status = ConsultationSession.Status.ASSIGNED
    return ConsultationSession.objects.create(user=user, provider=provider, status=status)


@transaction.atomic
def assign_session(session_id, actor, provider_id):
    session = _session_for_update(session_id)
    _require_owner(session, actor)
    _require_role(actor, User.Role.USER)
    if session.status != ConsultationSession.Status.UNASSIGNED:
        raise DomainError("Only an unassigned session can be assigned.", "invalid_transition")
    try:
        provider = User.objects.get(pk=provider_id, role=User.Role.PROVIDER)
    except User.DoesNotExist:
        raise DomainError("Provider was not found.", "provider_not_found", 404)
    session.provider = provider
    session.status = ConsultationSession.Status.ASSIGNED
    session.save(update_fields=["provider", "status", "updated_at"])
    return session


@transaction.atomic
def accept_session(session_id, actor):
    session = _session_for_update(session_id)
    _require_role(actor, User.Role.PROVIDER)
    if session.provider_id != actor.id:
        raise DomainError("You are not the provider assigned to this session.", "forbidden", 403)
    if session.status != ConsultationSession.Status.ASSIGNED:
        raise DomainError("Only an assigned session can be accepted.", "invalid_transition")
    session.status = ConsultationSession.Status.ACCEPTED
    session.save(update_fields=["status", "updated_at"])
    return session


@transaction.atomic
def start_session(session_id, actor, now=None):
    now = now or timezone.now()
    session = _session_for_update(session_id)
    _require_owner(session, actor)
    _require_role(actor, User.Role.USER)
    if session.status != ConsultationSession.Status.ACCEPTED:
        raise DomainError("Only a provider-accepted session can be started.", "invalid_transition")
    User.objects.select_for_update().get(pk=session.user_id)
    wallet = Wallet.objects.select_for_update().get(user_id=session.user_id)
    rate = settings.SESSION_RATE_PER_MINUTE
    minimum = rate * settings.SESSION_MINIMUM_START_MINUTES
    if wallet.balance < minimum:
        raise DomainError(f"At least {minimum:.2f} is required to start this session.", "insufficient_start_balance")
    if ConsultationSession.objects.filter(user_id=session.user_id, status=ConsultationSession.Status.IN_PROGRESS).exists():
        raise DomainError("You already have an active session.", "active_session_exists", 409)
    session.status = ConsultationSession.Status.IN_PROGRESS
    session.rate_per_minute = rate
    session.started_at = now
    session.save(update_fields=["status", "rate_per_minute", "started_at", "updated_at"])
    return session


def _locked_wallet(session):
    try:
        return Wallet.objects.select_for_update().get(user_id=session.user_id)
    except Wallet.DoesNotExist:
        raise DomainError("Wallet was not found.", "wallet_not_found", 404)


def _finish_for_insufficient_balance(session, minute_number):
    end_time = session.started_at + timedelta(minutes=minute_number)
    session.status = ConsultationSession.Status.COMPLETED
    session.ended_at = end_time
    session.ended_by = ConsultationSession.EndedBy.SYSTEM
    session.termination_reason = "insufficient_balance"
    session.duration_seconds = minute_number * 60
    session.save(update_fields=[
        "status", "ended_at", "ended_by", "termination_reason", "duration_seconds",
        "billed_minutes", "total_charged", "updated_at",
    ])


def _bill_locked_session(session, wallet, now):
    elapsed_minutes = max(0, int((now - session.started_at).total_seconds() // 60))
    charged = []
    while session.billed_minutes < elapsed_minutes:
        minute_number = session.billed_minutes + 1
        key = f"session:{session.pk}:minute:{minute_number}"
        if SessionBilling.objects.filter(idempotency_key=key).exists():
            session.billed_minutes = minute_number
            continue
        amount = session.rate_per_minute
        if wallet.balance < amount:
            _finish_for_insufficient_balance(session, minute_number)
            return charged
        before = wallet.balance
        after = before - amount
        ledger = WalletTransaction.objects.create(
            wallet=wallet,
            transaction_type=WalletTransaction.Type.DEBIT,
            amount=amount,
            balance_before=before,
            balance_after=after,
            reference=key,
            description=f"Consultation session {session.pk}, minute {minute_number}",
        )
        Wallet.objects.filter(pk=wallet.pk).update(balance=F("balance") - amount)
        SessionBilling.objects.create(
            session=session,
            minute_number=minute_number,
            amount=amount,
            idempotency_key=key,
            wallet_transaction=ledger,
        )
        wallet.balance = after
        session.billed_minutes = minute_number
        session.total_charged += amount
        charged.append(minute_number)
    session.save(update_fields=["billed_minutes", "total_charged", "updated_at"])
    return charged


@transaction.atomic
def bill_due_minutes(session_id, now=None):
    now = now or timezone.now()
    session = _session_for_update(session_id)
    if session.status != ConsultationSession.Status.IN_PROGRESS:
        raise DomainError("Only an active session can be billed.", "invalid_transition")
    wallet = _locked_wallet(session)
    charged = _bill_locked_session(session, wallet, now)
    session.refresh_from_db()
    return {"session": session, "charged_minutes": charged}


@transaction.atomic
def end_session(session_id, actor, now=None):
    now = now or timezone.now()
    session = _session_for_update(session_id)
    if actor.id == session.user_id:
        _require_role(actor, User.Role.USER)
        ended_by = ConsultationSession.EndedBy.USER
    elif actor.id == session.provider_id:
        _require_role(actor, User.Role.PROVIDER)
        ended_by = ConsultationSession.EndedBy.PROVIDER
    else:
        raise DomainError("You do not have access to this session.", "forbidden", 403)
    if session.status == ConsultationSession.Status.COMPLETED and session.ended_by == ended_by:
        return session
    if session.status != ConsultationSession.Status.IN_PROGRESS:
        raise DomainError("Only an active session can be ended.", "invalid_transition")
    wallet = _locked_wallet(session)
    _bill_locked_session(session, wallet, now)
    session.refresh_from_db()
    if session.status == ConsultationSession.Status.IN_PROGRESS:
        session.status = ConsultationSession.Status.COMPLETED
        session.ended_at = now
        session.ended_by = ended_by
        session.termination_reason = ""
        session.duration_seconds = max(0, int((now - session.started_at).total_seconds()))
        session.save(update_fields=["status", "ended_at", "ended_by", "termination_reason", "duration_seconds", "updated_at"])
    return session
