# Credify backend agent instructions

25 December 2026: user-directed fintech sandbox update adds local-only
`CREDIFY_DEMO_SANDBOX_ENABLED` (default `false`, rejected in production),
wallet provisioning with 10-digit account numbers, Fineract-backed demo
funding (`deposit`) and bills/utilities (`withdraw` for electricity DISCOs,
JAMB/WAEC/NECO/NABTEB e-PINs, airtime/data), recipient account lookup,
unified `/api/v1/activity`, and buyer→organizer Fineract-settled event
ticketing (`/api/v1/events/*`). Migration head is now `0020_fintech_sandbox`.
Fineract alone continues to own all financial balances.

16 December 2026: user-directed V2 app update adds owner-scoped celebration
preferences and first-signup completion. Read `docs/CELEBRATIONS.md`. The local
Postgres named volume already persists; keep it intact.

Read `../docs/BACKEND_AGENT_PROMPT.md`, `docs/STATUS.md`, `README.md`, and
`../docs/REPOSITORY_AUDIT.md` before implementation. Use the status file to select
the next incomplete stage, not memory of an earlier conversation.

## Current working agreement

On 6 December 2026 the user authorized continuing through the backend stages
without requesting approval at each checkpoint. Keep changes incremental and
verified. The user will signal when their weekly allowance is 5% or lower;
on that signal stop starting new work, make any in-progress changes safe, and
update this file, `docs/STATUS.md`, `docs/VALIDATION.md` and the continuation
prompt so a smaller model can resume. Do not assume a remaining quota value.
The user's latest stop/continue instruction takes priority over older stage
approval wording in the Word document or continuation prompt.

Current user-directed task: version 2 app celebration preferences and durable
local user data, alongside Flutter UI changes. Stage 8A/8B passive liveness demo
for Android was implemented earlier; see docs/LIVENESS_EVALUATION.md. Liveness
does not match identity, update tier or release transfers. After this demo, the
remaining Stage 7B risk rules and trusted verification policy still need work.
Transfer-bound challenge
metadata and single-use detail confirmation now exist, but they never authorize
a Core POST. No trusted verifier is connected. Read docs/SHIELD.md.
An owner-scoped, password-protected settings API and default-off persisted
selections now exist. Any enabled selection blocks outgoing Core dispatch until
its rule and verifier are implemented. Optional Lagos Night Guard hours and an
exact NGN threshold now have pure rule evaluation, but this does not authorize a
transfer. Read docs/SHIELD.md.
Stage 7A adds customer Emergency Lock activation, atomic all-session revocation,
and a dispatch barrier that serializes Core calls with lock activation. There is
no unlock route until an independently verified recovery process exists. A dedicated local operations role, audited maker/checker grants
and a minimal case queue now exist under docs/OPERATIONS_REVIEW.md. No-reference
adjudication still needs a proven independent negative-evidence source and
decision factor; do not release UNKNOWN capacity. Customer-owned
history, saved-receipt recovery and a local read-only diagnostics report exist.
Stages 5A-5C and 6A are implemented;
Stage 6B executes only local synthetic transfers behind a default-off development
gate. See docs/BENEFICIARIES.md, docs/TRANSFERS.md and docs/VALIDATION.md. Stage 4B implements explicit demo tier policy, audited current
eligibility and PostgreSQL-serialized outgoing-capacity reservations. Read
`docs/TIERS_AND_LIMITS.md`. No numerical policy/prerequisites were approved;
configuration remains disabled locally. Do not enable invented policy choices.
Stage 4A
provides encrypted synthetic BVN/NIN collection, masked views/withdrawal,
revision-controlled review, audited sensitive access, retention purge and key
rotation. Read `docs/KYC.md`. Approval never verifies legal identity.
The liveness migration was `0017_liveness_attempts` (Stage 7A needed no migration);
the current head is `0019_celebration_birthday_source`.
Stages 3A/3B implement
registration/login/profile/logout, Argon2id, hashed opaque access sessions,
unverified tier-0 users and Redis abuse limits, plus rotating refresh credentials,
replay-triggered family revocation, owned/untrusted device records and session
management. Read `docs/AUTHENTICATION.md`.
When locking a user already loaded by authentication, reload its attributes
(`populate_existing=True`); a row lock alone does not refresh SQLAlchemy's identity
map. The lock-between-authentication-and-mutation race has a PostgreSQL test.
Stages 2A–2C have a
verified contract, isolated core runtime and tested adapter. Read
`docs/FINERACT_INTEGRATION.md` before changing them. The core uses a pinned
development image (not release 1.16.1), verified generated TLS, generated/rotated
local credentials, NGN cash accounting and synthetic savings accounts. Transfer intent and local-only execute/recover routes exist. Execution is disabled
by default and accepted only for development + loopback Fineract tenant `default`.
Core idempotency may return a cached result for a changed payload; Credify freezes
and fingerprints the exact Core request and reuses only its stable key.
Never guess transfer detail IDs are transaction IDs. Unknown outcome with no
returned reference has no exact Core lookup; never infer success. Exact same-key
replay is automated recovery; a sender-triggered read-only path can verify a saved
candidate receipt. The broad admin role is not authorized for transfer
reconciliation.

Latest: Stage 7A adds Emergency Lock activation and session revocation; Stage
7B adds persisted, fail-closed selections, optional Night Guard/NGN threshold
configuration, pure rule evaluation, and transfer-bound challenge metadata.
Ruff, migration drift, 199 unit/API tests and 181 full PostgreSQL/Redis
integration tests passed after the liveness demo. Flutter analyze and 25 tests
passed. No Android camera device was attached.
A debug Android APK compiled for emulator testing. The focused liveness tests
were rerun after the final expiry-during-inference guard.
Three focused Emergency Lock integration cases cover revocation,
blocked execution, and the in-flight Core call race. Eight synthetic
live Fineract cases from Stage 6B are prior
evidence, not rerun for Stage 7A/7B. Ruff/formatting and schema/drift checks pass.
The earlier live Core test proved exact same-key recovery after a lost response.
Flutter's 25 tests passed for this checkpoint. See `docs/VALIDATION.md` for commands.

KYC envelopes bind record UUID, owner UUID and kind. Review operations recheck
user/session/role under ordered locks; sensitive reads require a fresh password
login, assigned reviewer and committed access audit. The local operator-only
`scripts/set_demo_admin.py` audits role changes and revokes old sessions. Never
expose that helper as a customer role-grant endpoint.

`User.tier` is a projection, never financial authorization. Login/refresh/profile
and reservation/dispatch checks recalculate current evidence; expiry applies
without waiting for purge. Tier/audit/event changes are atomic with credentials
where applicable. No contact-verification workflow is present.
Reservation mutations require a caller transaction and user lock/reload; future
multi-user workflows must lock all users in UUID order first. Shared NGN usage
survives policy/tier changes. RESERVED/UNKNOWN carry across Lagos midnight;
UNKNOWN cannot release or dispatch again. Commit requires future authoritative
core-success proof; no core call is made by the limit module. The limits module has no HTTP route; Stage 6B orchestration owns execution and the synchronous rechecks. Keep all workers on the same policy; local configuration does
not coordinate a production policy rollout. Read the guide before integration.

Stage 5A persists tenant-scoped customer/account mappings, immutable onboarding
intent and conservative client/account lifecycle recovery in `app/modules/accounts`;
exact external-ID recovery passed against the pinned runtime. Stage 5B adds
owner-scoped `GET /api/v1/accounts/me`, validating the core record before returning
its NGN balance. Stage 5C adds exact-UUID beneficiary references, eligible/READY recipient
checks, ordered user locks, owner-scoped list/delete and safe outbox intent. Stage
6A adds owner-scoped, idempotent transfer intent POST/GET routes. Stage 6B adds
local synthetic execution with a default-off development/loopback gate, password
reauthentication, ordered user locks, eligibility/account/capacity checks, an
immutable Core request, same-key recovery and exact receipt verification. Stage
6C adds bounded sender-owned workflow history and read-only verification of saved
candidate Core receipts. Broader Shield rules, independently verified lock
recovery, and review of
no-reference unknown outcomes remain pending.

Ignored `.env` contains generated KYC keys and synthetic collection enabled for
smoke testing. Rotation retained old keys. Never display/remove keys without
reviewing retained data/backups. Smoke records were purged/withdrawn and the
temporary administrator demoted. Follow KYC.md for maintenance/restart commands.
No external BVN/NIN provider or official verification is implemented.
Continue with the original task cards, adapting them to these implemented files.
Credify app/core Compose stacks were stopped after Stage 6D verification;
the app PostgreSQL/Redis stack was restarted for Stage 7A checks; Core remains
stopped. Volumes/configuration/fixtures remain. Use README to restart. `backend/` now has
its own Git repository; do not confuse it with the parent Flutter repository.

- Preserve the Flutter frontend, brand assets and original Word documents.
- Implement one bounded stage/task at a time; update status and evidence after it.
- Follow the original stage checkpoint requirement unless the user authorizes
  continuation. Complete tests and documentation before presenting a checkpoint.
- FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL, Redis; confluent-kafka when needed.
- Fineract alone owns financial balances/ledger. No local mutable balance ledger.
- Only Credify-to-Credify transfers. No external banking, referral, airtime/data,
  offline or QR payment integrations in the initial backend.
- BVN/NIN are self-declared submissions. No official verification claims.
- Decimal or integer minor units for money; API amounts are decimal strings.
- Never blindly retry a financial POST after a timeout. Persist and reconcile
  uncertain outcomes. Prove the selected Fineract operation's capabilities.
- Never log/publish secrets, full identifiers, biometrics or raw upstream errors.
- Required step-up fails closed. Liveness does not prove account-holder identity.
- Never modify StreamForge or its resources without explicit authorization.
- Verify with Ruff, relevant pytest tests and migration checks. Use real
  PostgreSQL for persistence guarantees. Label mocked versus real tests honestly.

