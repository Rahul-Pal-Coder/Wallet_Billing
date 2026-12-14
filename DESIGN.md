# Architecture, Diagrams & Key Implementation Decisions

## 1. Session Lifecycle State Diagram

```mermaid
stateDiagram-v2
    [*] --> unassigned: User creates session
    unassigned --> assigned: Assign provider
    unassigned --> cancelled: User cancels

    assigned --> accepted_by_provider: Provider accepts
    assigned --> cancelled: User or provider cancels

    accepted_by_provider --> in_progress: User starts (balance >= 5x rate & no other active session)
    accepted_by_provider --> cancelled: User or provider cancels

    in_progress --> in_progress: Bill next completed minute (balance >= rate)
    in_progress --> completed: User or provider ends (settles elapsed mins)
    in_progress --> completed: System auto-ends (Insufficient Balance)

    completed --> [*]
    cancelled --> [*]
```

---

## 2. Entity-Relationship (ER) Diagram

```mermaid
erDiagram
    USER ||--o| WALLET : owns
    USER ||--o{ RECHARGE_TRANSACTION : initiates
    USER ||--o{ CONSULTATION_SESSION : "books (user)"
    USER ||--o{ CONSULTATION_SESSION : "serves (provider)"
    WALLET ||--o{ WALLET_TRANSACTION : records
    RECHARGE_TRANSACTION ||--o| WALLET_TRANSACTION : "credits once"
    CONSULTATION_SESSION ||--o{ WALLET_TRANSACTION : "debits per minute"
    CONSULTATION_SESSION ||--o{ SESSION_BILLING_RECORD : "tracks minute"

    USER {
        bigint id PK
        string username
        string email
        string role "USER | PROVIDER"
        decimal per_minute_rate
    }

    WALLET {
        bigint id PK
        bigint user_id FK "unique"
        decimal balance "check >= 0"
        datetime updated_at
    }

    RECHARGE_TRANSACTION {
        bigint id PK
        bigint user_id FK
        decimal amount
        string reference UK
        string status "pending | success | failed"
        datetime completed_at
    }

    WALLET_TRANSACTION {
        bigint id PK
        bigint wallet_id FK
        string transaction_type "credit_recharge | debit_session"
        decimal amount
        decimal balance_after
        bigint recharge_transaction_id FK "unique nullable"
        bigint session_id FK "nullable"
    }

    CONSULTATION_SESSION {
        bigint id PK
        bigint user_id FK
        bigint provider_id FK "nullable"
        string status "unassigned..completed|cancelled"
        decimal per_minute_cost "locked on start"
        int billed_minutes
        int billable_seconds
        decimal total_billed
        string ended_by "user | provider | system"
        string end_reason
        datetime started_at
        datetime ended_at
    }

    SESSION_BILLING_RECORD {
        bigint id PK
        bigint session_id FK
        int minute_number "UK with session_id"
        decimal amount
        datetime billed_at
    }
```

---

## 3. Key Implementation Decisions

1. **Service-Layer State Machine & Row-Level Locking (`select_for_update`)**:
   - All financial mutations (recharge callbacks, session start checks, per-minute billing, and session ending) execute inside `django.db.transaction.atomic()` with `select_for_update()` on the `Wallet`, `RechargeTransaction`, and `ConsultationSession` rows.
   - This prevents lost updates and race conditions under concurrent requests (e.g., simultaneous webhook retries or overlapping billing ticks).

2. **Defense-in-Depth Idempotency (Application + Database Constraints)**:
   - **Mock Recharge Callbacks**: `RechargeTransaction.reference` is unique, and `process_recharge_webhook` checks the locked transaction status before crediting. Duplicate `success` callbacks return `200 OK` with `wallet_credited: false`. Additionally, `WalletTransaction.recharge_transaction` is a `OneToOneField`, making double-crediting impossible at the schema level.
   - **Per-Minute Billing**: Each billed minute creates a `SessionBillingRecord(session, minute_number)` backed by a database `UniqueConstraint(fields=["session", "minute_number"])`. Calling `/bill/` multiple times within the same billable minute charges ₹0 on repeat calls.

3. **Non-Negative Wallet & Single Active Session Guarantees**:
   - `Wallet.balance` has a database `CheckConstraint` (`balance >= 0.00`).
   - Before starting a session (`accepted_by_provider -> in_progress`), the service verifies `wallet.balance >= 5 * per_minute_cost` and checks for active sessions. A partial `UniqueConstraint` on `ConsultationSession(fields=["user"], condition=Q(status="in_progress"))` enforces the single-active-session rule at the database level as well.

4. **Sequential Minute-by-Minute Settlement & Auto-Termination**:
   - `_bill_locked_session` calculates `elapsed_minutes = elapsed_seconds // 60` from `started_at` and processes each unbilled minute (`billed_minutes + 1 .. elapsed_minutes`) sequentially.
   - If `wallet.balance < session.per_minute_cost` for the next billable minute, billing halts immediately without touching the wallet, persists `billed_minutes` and `billable_seconds`, and transitions the session to `completed` with `ended_by = "system"` and `end_reason = "Insufficient Balance"`.
   - When a user or provider manually ends an active session (`POST /api/sessions/{id}/end/`), any unbilled elapsed minutes are settled first using the exact same shared helper so talk time is never lost or double-charged.

5. **Fixed Cost & Role Separation**:
   - A custom `User` model distinguishes `USER` and `PROVIDER` roles with DRF permission classes (`IsClientUser`, `IsProviderUser`) and ownership checks.
   - `ConsultationSession.per_minute_cost` is stored directly on the session and never re-read from `provider.per_minute_rate` once the session starts, ensuring rate changes never affect ongoing sessions.

6. **Money Precision**:
   - All monetary values use `DecimalField(max_digits=12, decimal_places=2)` rather than floating-point types to avoid rounding errors.
