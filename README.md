# Django Wallet-Based Per-Minute Session Billing

A backend REST API built with **Django** and **Django REST Framework** for managing prepaid user wallets, idempotent mock recharges, consultation session lifecycles, and synchronous per-minute billing with automatic termination on insufficient balance.

> See [DESIGN.md](DESIGN.md) for the **State Diagram**, **ER Diagram**, and detailed **Implementation Decisions**.

---

## Features

- **Role-Based Auth (JWT + Token)**: Custom `User` model supporting `USER` and `PROVIDER` roles with JWT authentication (`/api/auth/register/`, `/api/auth/login/`).
- **Prepaid Wallet & Ledger**: Auto-provisioned wallet per `USER`, non-negative balance enforced at both service and DB constraint levels, and an append-only `WalletTransaction` ledger.
- **Idempotent Mock Recharge**: Two-step `initiate` -> `webhook` flow tracking `pending`, `success`, and `failed` states. Repeated `success` callbacks credit the wallet **only once**.
- **Explicit Session State Machine**: Enforces `unassigned -> assigned -> accepted_by_provider -> in_progress -> completed` (plus pre-start `cancelled` path). Invalid transitions return HTTP `400` with clear error details.
- **Single Active Session & Locked Pricing**: A user can only have one `in_progress` session at a time (enforced via service lock + partial unique DB constraint), requires at least `5 × per_minute_cost` to start, and locks `per_minute_cost` once started.
- **Per-Minute Synchronous Billing & Auto-End**: Calculates completed elapsed minutes, prevents double-billing the same minute via `SessionBillingRecord` unique constraints, and automatically completes the session with `ended_by = system` and `end_reason = Insufficient Balance` if the wallet cannot cover the next minute.

---

## Tech Stack

- Python 3.11+
- Django 5.1+
- Django REST Framework 3.15+
- `djangorestframework-simplejwt` (JWT authentication)
- SQLite (default for local dev/testing) or PostgreSQL (`DB_ENGINE=postgres`)

---

## Setup Instructions

### 1. Clone and create a virtual environment

```bash
git clone <repository-url>
cd Wallet_Billing
python -m venv .venv
```

Activate the virtual environment:

- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  ```
- **macOS / Linux:**
  ```bash
  source .venv/bin/activate
  ```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment (optional)

By default, the project uses local SQLite (`db.sqlite3`) with zero extra configuration.

To use **PostgreSQL**, copy `.env.example` and export the PostgreSQL environment variables:

```bash
DB_ENGINE=postgres
POSTGRES_DB=wallet_billing
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
```

### 4. Apply migrations and run the server

```bash
python manage.py migrate
python manage.py runserver
```

---

## Running Automated Tests

Run the full automated test suite:

```bash
python manage.py test
```

Run with verbose output:

```bash
python manage.py test -v 2
```

### Covered Test Scenarios

1. **Insufficient Balance Start Guard** (`tests/test_session_state_machine.py`): Verifies a user with `< 5 × per_minute_cost` receives HTTP `400` and cannot start the session.
2. **Full Happy Path** (`tests/test_end_to_end.py`): Register `USER` & `PROVIDER` -> recharge wallet -> create session -> assign -> accept -> start -> bill 2 minutes -> end session -> verify exact wallet debit.
3. **Balance Runs Out Mid-Session** (`tests/test_billing_and_edge_cases.py`): Verifies automatic session completion, non-negative wallet balance (e.g., remains `₹40.00` when next minute costs `₹50.00`), `ended_by = system`, `end_reason = "Insufficient Balance"`, and persisted billable time.
4. **Invalid State Transitions** (`tests/test_session_state_machine.py`): Verifies invalid actions (e.g., ending before start, starting before acceptance, cancelling an active session) return HTTP `400`.
5. **Duplicate Recharge Callback Idempotency** (`tests/test_wallet_and_recharge.py`): Processes the same `success` webhook twice and verifies the wallet is credited only once.
6. **Duplicate Billing Idempotency** (`tests/test_billing_and_edge_cases.py`): Triggers billing twice for the same billable minute and verifies the user is charged only once.
7. **Additional Edge Cases**: Single active `in_progress` session per user, fixed `per_minute_cost` after session start, strict `USER`/`PROVIDER` role permissions, provider-initiated session end, failed recharge handling, and the `bill_active_sessions` management command.

---

## API Endpoints

### Authentication & Users (`/api/auth/`)

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/register/` | Public | Register `USER` or `PROVIDER` and receive JWT tokens |
| `POST` | `/api/auth/login/` | Public | Obtain JWT `access` & `refresh` tokens |
| `POST` | `/api/auth/refresh/` | Public | Refresh JWT access token |
| `GET` | `/api/auth/me/` | Authenticated | View current user profile |
| `GET` | `/api/auth/providers/` | Authenticated | List active `PROVIDER` accounts |

### Wallet & Mock Recharge (`/api/wallet/`)

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/wallet/` | `USER` | View current balance and ledger transactions |
| `GET` | `/api/wallet/recharges/` | `USER` | List user's recharge transactions |
| `POST` | `/api/wallet/recharge/initiate/` | `USER` | Initiate a `pending` mock recharge |
| `POST` | `/api/wallet/recharge/webhook/` | Public (Mock) | Process `success` / `failed` callback idempotently |

### Consultation Sessions & Billing (`/api/sessions/`)

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/sessions/` | Authenticated | List user's or provider's sessions |
| `POST` | `/api/sessions/` | `USER` | Create an `unassigned` session |
| `GET` | `/api/sessions/{id}/` | Owner / Provider | Retrieve session details & minute billing records |
| `POST` | `/api/sessions/{id}/assign/` | Owner / Staff | `unassigned -> assigned` |
| `POST` | `/api/sessions/{id}/accept/` | Assigned `PROVIDER` | `assigned -> accepted_by_provider` |
| `POST` | `/api/sessions/{id}/start/` | Owner `USER` | `accepted_by_provider -> in_progress` (checks `>= 5x` balance) |
| `POST` | `/api/sessions/{id}/bill/` | Owner / Provider / Staff | Run synchronous per-minute billing for active session |
| `POST` | `/api/sessions/{id}/end/` | Owner / Provider | Settle elapsed minutes & complete session |
| `POST` | `/api/sessions/{id}/cancel/` | Owner / Provider | Cancel session prior to `in_progress` |
| `POST` | `/api/sessions/bill-active/` | Staff | Batch-bill all `in_progress` sessions |

Periodic CLI billing command:

```bash
python manage.py bill_active_sessions
```

---

## State Diagram (Quick View)

```
unassigned ──[assign]──▶ assigned ──[accept]──▶ accepted_by_provider ──[start]──▶ in_progress ──[end / insufficient balance]──▶ completed
    │                        │                          │
    └────[cancel]────────────┴──────[cancel]────────────┴──[cancel]──▶ cancelled
```

See [DESIGN.md](DESIGN.md) for full Mermaid State & ER diagrams and architectural notes.

---

## AI Tools Disclosure

AI assistance was used during development to scaffold boilerplate Django project structure, draft API endpoints, design database constraints, and author unit/integration tests and documentation. All state-machine rules, idempotency guarantees, and billing flows were structured and reviewed carefully against the assignment specification.
