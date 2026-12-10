# Architecture and ownership

Credify is one modular FastAPI application. Add business modules as they become
real; do not generate empty directories or split into independently deployed
microservices. The frontend is a separate Flutter client.

## Implemented foundation

The application factory validates environment configuration before creating the
application. FastAPI lifespan creates an SQLAlchemy engine/session factory and a
Redis client, and closes them on shutdown. It does not create tables or run
migrations during startup. Run Alembic explicitly. Health probes distinguish a
live HTTP process from available, migrated foundation dependencies.

Sessions belong to one request/unit of work. Services must explicitly use
`with session.begin()` to commit workflow state and its outbox event together.
Closing a session without commit discards pending work. See
[SQLAlchemy's transaction guidance](https://docs.sqlalchemy.org/en/20/orm/session_basics.html).
The versioned migration environment follows
[Alembic's documented model](https://alembic.sqlalchemy.org/en/latest/tutorial.html).
When adding migrations, update `app/database/revision.py`; a test checks that
readiness expects exactly the current single migration head.

Settings use environment variables/`.env`, secret wrappers, exact CORS origins
and explicit database/cache URLs. See
[Pydantic settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/).
API routing follows the ordinary
[FastAPI APIRouter structure](https://fastapi.tiangolo.com/tutorial/bigger-applications/).
Exact installed versions are in `uv.lock`.

## Ownership boundaries and remaining modules

Customer identity now implements registration/login, opaque rotating access/
refresh sessions, revocation and owned device records under `app/modules/identity`.
Fineract's typed REST adapter is under `app/integrations/fineract` and has been
tested against the isolated synthetic runtime. See AUTHENTICATION.md and
FINERACT_INTEGRATION.md for their exact contracts and remaining limits.
`app/modules/kyc` implements encrypted self-declared synthetic submissions,
revision-controlled review, audit/withdrawal and maintenance; see KYC.md.
`app/modules/tiers` implements current demo eligibility, audited tier projection
and PostgreSQL outgoing-capacity reservations; see TIERS_AND_LIMITS.md. Its policy
defaults disabled. Capacity is workflow metadata, not a financial balance.
`app/modules/accounts` persists Fineract customer/account mappings and a durable
synthetic onboarding lifecycle plus an owner-scoped read-only wallet view; there
is no HTTP account-creation/onboarding API. See ACCOUNTS.md.
`app/modules/beneficiaries` stores exact-UUID internal recipient references under
the authenticated owner, with current eligibility and ready-account checks. It
does not expose a customer directory or grant transfer authority. See
BENEFICIARIES.md.
Customer-owned transfer orchestration, local-only execution and workflow history
are implemented. No-reference operations review, Shield, liveness and Kafka
workers remain pending.

| Component | Authority |
| --- | --- |
| Credify PostgreSQL | Identity, self-declared KYC, devices, account mappings, transfer workflow, security restrictions, outbox/inbox |
| Fineract REST API | Configured financial accounts, authoritative balances, financial transfers and ledger |
| Redis | Expiring counters, challenge cache/coordination; eviction must not bypass security or lose financial workflow state |
| Kafka | Distribution of committed business events; never synchronous authorization or balance authority |
| Liveness adapter | Tested presentation attack assessment only; separate from face matching |

Do not connect Credify SQLAlchemy models to Fineract tables. Business modules
must access Fineract only through a dedicated core banking adapter. Return money
as decimal strings with explicit currency. Never use binary float.

Stages 6A–6C authorize sender and recipient, persist a sender-idempotent workflow,
recheck current tier/account/lock rules, reserve capacity and commit a stable Core
request before submission. Execution is local-only and default-off. It replays only
the same operation key/payload after uncertainty and verifies the exact Core
transaction before storing success. A sender can recheck a saved candidate Core
receipt by a read-only route; no-reference outcomes remain unresolved. Broader
Shield/Emergency Lock and risk challenges remain pending. A crash after financial
execution but before local result persistence must also be recoverable. No
distributed transaction exists between Credify PostgreSQL and Fineract; the state
machine must model it.

Outbox/inbox baseline tables are present. Publisher, consumer, event schema,
locking, retry/DLQ and ordering behavior still need implementation and tests.
At-least-once delivery means duplicates are expected, including a crash after
Kafka acknowledges an event but before its outbox record is marked published.

