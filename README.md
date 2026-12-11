# Django Wallet Based Per-Minute Session Billing

A Django REST Framework backend for provider-led consultation sessions paid from a prepaid wallet. It includes a double-entry-style balance audit trail, idempotent development recharge callbacks, session state transitions, and server-clock per-minute billing.

## Stack and setup

- Python 3.11+ (validated with Python 3.12)
- Django 5.2, Django REST Framework, SQLite for local use

From the project directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip3 install -r requirements.txt
cp .env.example .env
python3 manage.py migrate
python3 manage.py createsuperuser
python3 manage.py runserver
```

Use a unique `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=false`, and an explicit host allowlist outside local development. The default development consultation rate is INR 50 per minute and can be changed with `SESSION_RATE_PER_MINUTE`.

Run the automated suite with `python manage.py test`. Migrations are included in the repository. New model changes can be captured with `python manage.py makemigrations` followed by `python manage.py migrate`.

## Roles and API authentication

The custom user model has `USER` and `PROVIDER` roles. Customer accounts are created through public registration, which always assigns the `USER` role and returns a JWT access/refresh pair. Login returns the same pair; access tokens last 30 minutes and refresh tokens last one day. Protected DRF endpoints use JWT only and require `Authorization: Bearer <access-token>`. Provider accounts are deliberately provisioned outside public registration so customers cannot grant themselves provider privileges. Create a provider from the Django shell, for example:

```sh
python manage.py shell -c "from accounts.models import User; User.objects.create_user(username='provider1', password='change-me', role='PROVIDER')"
```

Registration, login, and refresh are public endpoints. Wallet and session APIs require a valid Bearer access JWT. User-specific wallet operations are scoped to the current user, and sessions are visible only to their customer or assigned provider. Monetary input is accepted only for recharge initiation; wallet balances, session rates, totals, and minute counts are read-only to API clients.

## API

Errors use `{"error":{"code":"...","message":"..."}}` for domain failures and a wrapped `details` field for serializer/authentication failures.

Registration accepts `{"username":"customer1","email":"customer@example.com","password":"customer@123"}`. Login accepts `{"username":"customer1","password":"customer1@123"}`. Both return `{"access":"...","refresh":"...","user":{"id":1,"username":"customer1","email":"customer@example.com","role":"USER"}}`. Send the access token on protected API calls in the `Authorization` header as `Bearer <access-token>`. Refresh accepts `{"refresh":"<refresh-token>"}` and returns a new access token.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/register/` | Create a customer USER account and return a JWT pair |
| `POST` | `/api/auth/login/` | Authenticate username/password and return a JWT pair |
| `POST` | `/api/auth/refresh/` | Exchange a refresh JWT for a new access JWT |
| `GET` | `/api/wallet/` | Current user's wallet |
| `GET` | `/api/wallet/transactions/` | Current user's immutable ledger |
| `POST` | `/api/wallet/recharge/` | Initiate a mock recharge |
| `POST` | `/api/wallet/recharges/{reference}/mock-callback/` | Complete/fail the mock recharge |
| `GET`, `POST` | `/api/sessions/` | List visible sessions / create an unassigned session or assign a provider at creation |
| `GET` | `/api/sessions/{id}/` | Session detail |
| `POST` | `/api/sessions/{id}/assign/` | Customer assigns a provider |
| `POST` | `/api/sessions/{id}/accept/` | Assigned provider accepts |
| `POST` | `/api/sessions/{id}/start/` | Customer starts an accepted session |
| `POST` | `/api/sessions/{id}/bill/` | Process due completed minutes now |
| `POST` | `/api/sessions/{id}/end/` | Customer or assigned provider ends the session |
| `GET` | `/api/sessions/{id}/billing/` | List minute-level billing records |

Recharge initiation example:

```json
POST /api/wallet/recharge/
{"amount":"300.00","reference":"customer-order-001"}
```

The response is initially `pending`. Simulate the development payment callback with:

```json
POST /api/wallet/recharges/customer-order-001/mock-callback/
{"status":"success"}
```

Repeating a successful callback returns the same recharge and does not credit twice. A reference is idempotent for the same user and amount; reuse with different details returns `409`.

Create a session with `POST /api/sessions/` and `{"provider_id": 2}` (or omit the provider and call the assign action with `{"provider_id": 2}`). Then the provider accepts, and the customer starts. A session can also be created without a provider and remains `unassigned` until assigned.

## Billing policy and lifecycle

- Rate is snapshotted from `SESSION_RATE_PER_MINUTE` when the customer starts the session.
- Starting requires wallet funds of at least five times the current per-minute rate. This is a minimum-balance check, not an upfront debit.
- Only fully elapsed minutes are billed. At exactly 60 seconds one minute is due; a partial minute is never rounded up.
- Each minute uses the stable key `session:{id}:minute:{n}`. Session and wallet rows are locked during billing; wallet debit, ledger entry, billing row, and session totals commit atomically.
- Delayed billing catches up all elapsed minutes in order. If the wallet cannot pay the next minute, no partial/negative debit is made. The session becomes `completed`, `ended_by` is `system`, `termination_reason` is `insufficient_balance`, and `ended_at`/`duration_seconds` record the first unpaid minute boundary.
- Manual ending first bills completed minutes, then records exact elapsed seconds. Repeating the same end operation does not bill again or change the end timestamp.
- One active session per customer is protected by a conditional unique database constraint.

```mermaid
stateDiagram-v2
    [*] --> unassigned
    unassigned --> assigned: customer assigns provider
    assigned --> accepted_by_provider: provider accepts
    accepted_by_provider --> in_progress: customer starts with 5 minutes of funds
    in_progress --> completed: customer or provider ends
    in_progress --> completed: system ends for insufficient balance
    completed --> [*]
```

## Data model

```mermaid
erDiagram
    USER ||--|| WALLET : owns
    WALLET ||--o{ WALLET_TRANSACTION : records
    USER ||--o{ RECHARGE : initiates
    RECHARGE ||--o| WALLET_TRANSACTION : credits
    USER ||--o{ CONSULTATION_SESSION : requests
    USER o|--o{ CONSULTATION_SESSION : provides
    CONSULTATION_SESSION ||--o{ SESSION_BILLING : bills
    WALLET_TRANSACTION ||--o| SESSION_BILLING : funds
```

## Scheduler

No worker is required. Invoke the synchronous retry-safe management command periodically (for example, once every 5-10 seconds from cron or a process scheduler):

```sh
python manage.py bill_sessions
```

Each run locates in-progress sessions and processes all due minutes. The command can be run manually during development; the `/bill/` action offers the same service for an authenticated session participant.

## Tests and implementation notes

The tests cover wallet creation, recharge callback idempotency, invalid amounts, five-minute startup funds, lifecycle and ownership checks, completed-minute boundaries, duplicate billing, insufficient balance, provider ending, and the one-active-session rule.

SQLite does not provide PostgreSQL-equivalent row-level `SELECT FOR UPDATE` locking. The code uses transactions, row locks where the database supports them, and database uniqueness/check constraints. Use PostgreSQL to validate realistic concurrent worker behavior. The ledger is append-only through the API and historical entries are never updated to repair balances; corrections should be implemented as new compensating transactions.

The mock payment callback is a development-only flow, not proof of payment. Production hardening should authenticate provider webhooks, verify signed events, add rate limiting and audit logging, configure secrets securely, and add PostgreSQL concurrency tests. API tools and AI assistance were used to implement this assignment; all behavior should be reviewed and explained before submission.
