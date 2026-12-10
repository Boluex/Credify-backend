# Continuation status

Updated 7 December 2026. Treat this file as the resume checkpoint; verify runtime
state again. Original requirements are the two Word files in `backend/`.

## Completed in this pass

- Stage 0: repository/environment audit in `../../docs/REPOSITORY_AUDIT.md`.
- Stage 1 foundation: FastAPI factory/lifecycle, validated settings, safe HTTP
  errors/JSON logs, request IDs, explicit SQLAlchemy sessions, Redis client,
  migration-aware health probes, Alembic baseline and meaningful tests.
- Baseline durable outbox/inbox tables only; no publisher or consumer yet.
- Isolated local PostgreSQL/Redis Compose configuration; generated ignored `.env`;
  locked Python dependencies; setup/test/requirements-reading helpers.
- Detailed smaller-model prompt in `../../docs/BACKEND_AGENT_PROMPT.md`.
- Frontend preserved; Flutter analyze/tests pass. No network integration added.
- Stages 2A–2C: exact core contract, isolated Fineract runtime with separate
  PostgreSQL databases, generated/verified TLS, rotated credentials, NGN cash
  accounting, two active synthetic accounts, typed customer/account/transfer
  adapter and real core tests. See FINERACT_INTEGRATION.md and VALIDATION.md.
- Stage 3A: registration, normalized email/phone identity, Argon2id password
  hashing, opaque hashed access sessions, profile/logout, generic credential
  failures, Redis abuse controls and atomic identity outbox events. New users
  remain unverified at tier 0. See AUTHENTICATION.md.
- Stage 3B: opaque refresh rotation and replay revocation, owned/untrusted
  devices, device/session revocation and listings, composite device ownership
  constraint, strict concurrency/expiry/failure tests. Its migration is
  `0003_refresh_devices`. Old access-only sessions retain normal expiry.
- Stage 4A: encrypted self-declared synthetic KYC, consent, masked views and
  withdrawal; protected revision-controlled review and audited sensitive reads;
  fresh role/session checks; retention purge and context-bound key rotation.
  Operator reviewer-role setup is audited and revokes sessions. Its migration
  is `0004_demo_kyc`. See KYC.md.
- Stage 4B: explicit validated demo Tier 1/2/3 policy (disabled locally), current
  evidence eligibility, atomic tier audit/outbox, profile/login/refresh projection,
  owner `/me/limits`, exact NGN caps and PostgreSQL reservations. Pending/unknown
  capacity survives midnight/policy changes; dispatch rechecks eligibility and
  UNKNOWN cannot release/redispatch. Migration head is `0005_demo_limits`. See
  TIERS_AND_LIMITS.md. No financial execution API is provided by the limits module.
- Stage 5A: durable user-to-Fineract client and primary savings-account mappings,
  constrained ownership, immutable onboarding intent, per-operation UUIDs, safe
  state events, and conservative create/approve/activate recovery. Migration
  `0006_core_onboarding` is current. Nine synthetic PostgreSQL/Redis integration
  tests cover eligibility, duplicate intent, uncertain-create exact-ID recovery,
  no blind retry when lookup misses, lifecycle completion, definite approval and
  activation rejection, cross-user mapping rejection and atomic outbox behavior.
  Exact client/account lookup after synthetic creation also passes live; see
  FINERACT_INTEGRATION.md.
- Stage 5B: authenticated `GET /api/v1/accounts/me` uses only the owner's primary
  mapping, reads Fineract through the adapter, validates account/client/product/
  external ID/currency, and returns a decimal-string NGN balance with active
  status. Missing mappings return 404; core failure/mismatch returns a safe 503.
  Five real-PostgreSQL route tests use a fake core adapter. See ACCOUNTS.md.
- Stage 5C: exact-UUID internal beneficiary add/list/delete APIs, with bounded
  owner-scoped listing, current sender/recipient eligibility, READY NGN account
  checks, UUID-ordered user/session rechecks, generic unavailable recipient errors,
  unique/self constraints and safe transactional outbox events. Six real
  PostgreSQL/Redis integration tests cover privacy, invalid recipients, disabled
  policy, owner scope, duplicate concurrency and database constraints. See
  BENEFICIARIES.md. Local policy remains disabled by default.

- Stage 6A: durable transfer intents and sender-scoped idempotency. Authenticated
  `POST /api/v1/transfers` resolves an exact saved beneficiary and creates a
  `CREATED` intent; `GET /api/v1/transfers/{id}` is sender-scoped. Canonical NGN
  amounts and payload fingerprints make identical retries return the same intent
  and changed payloads conflict. Intent and allowlisted outbox event commit
  atomically. Migration `0008_transfer_intents` adds this workflow.
- Stage 6B: local-only synthetic execution via
  `POST /api/v1/transfers/{id}/execute`, disabled by default and restricted to a
  development app using the loopback Fineract `default` tenant. The sender must
  re-enter their password. Sender/recipient locks, ownership, current eligibility,
  READY NGN mappings, capacity, and `User.is_locked` are rechecked synchronously.
  Migration `0010_transfer_execution` adds SUBMITTING/OUTCOME_UNKNOWN/SUCCEEDED/
  REJECTED states, immutable Core request snapshot, receipt fields and dispatch
  lease. Core submission occurs only after the short DB transaction commits.
  Success is stored atomically with committed capacity/outbox only after exact
  receipt verification. Ambiguous outcomes keep capacity UNKNOWN; recovery uses
  only the same snapshot/key and never a new key. See TRANSFERS.md.
- Stage 6C first slice: `GET /api/v1/transfers` returns the authenticated
  sender's bounded history (1–100 records) using stable creation-time/UUID keyset
  pagination. It exposes workflow status and safe timestamps/amounts only; Core
  references and error internals stay private. No migration was needed. Unknown
  outcomes without a saved Core receipt ID remain unresolved; do not infer the
  result. See TRANSFERS.md.
- Stage 6C recovery slice: migration `0011_transfer_receipt_recovery` stores
  returned but unverified Core detail/command IDs as candidates, separate from
  success receipts. The sender can reauthenticate and call
  `POST /api/v1/transfers/{id}/reconcile` to re-read that exact detail without
  another Core POST. Only a full match against the immutable snapshot commits
  capacity and success; mismatch/unavailable reads keep it UNKNOWN. The endpoint
  has the same local execution gate. It cannot resolve cases with no saved detail
  ID; no broad admin financial permission was added.
- Stage 6C operations visibility: `scripts/list_unknown_transfers.py` prints a
  bounded, read-only JSON report for unknown and expired-lease workflows. It is
  restricted to the loopback development DB and omits customer IDs and amounts.
  It does not reconcile or mutate financial state. Integration coverage confirms
  its result is bounded to minimal operational fields.

See `VALIDATION.md` for exact evidence and warnings.

## Next task

**Next: define a dedicated operations identity, independent evidence sources and
audit/maker-checker policy before adding any no-reference adjudication action.**

Keep unresolved outcomes blocked when neither exact same-key replay nor a saved
candidate detail read can return a verifiable receipt. No-reference outcomes need
a future operations review policy and independent evidence; do not assign that
power to the existing broad admin role. Broader Emergency Lock controls,
Shield rules/challenges, and Kafka remain future work. A first Flutter API slice
now covers registration/login, wallet reads, beneficiaries, transfer-intent
creation, and transfer history. Live execution/reconciliation is not wired to
Flutter; transfer intent is not a payment. Phone verification, no-reference
operations review, external bank funding, and other payment previews remain
unfinished. The local backend was not running during this client verification,
so no end-to-end API session was claimed. Do not enable execution outside the
local synthetic gate or invent tier caps.

Stage 4B is implemented, but no demo policy numbers/prerequisites are approved.
Its local policy stays disabled; all normal customers remain tier 0 until valid
explicit policy/evidence exists. KYC/contact are never officially verified.
Keep pending/unknown reservations when integrating later workflows. The module
is an internal limit foundation, not a claim of complete financial enforcement.
Core tests are opt-in; run scripts/test_fineract.py only for core changes.

The user now authorizes continuous incremental work across stages. They will
signal when their weekly quota reaches 5% or lower. On that signal finish a safe
checkpoint and update AGENTS.md/status/validation/prompt for a smaller model.
Do not re-ask for already authorized routine work or infer quota values.

## Still pending

no-reference operations identity/evidence/adjudication policy; broader Emergency Lock/Shield;
reviewed liveness implementation; Kafka infrastructure/outbox publisher/
consumers/DLQ; notifications/audit/support; hardening; Flutter API wiring.

## Environment constraints

- Kubernetes context `minikube` was unreachable; do not assume live resources.
- Core runtime has been started and verified for this phase on loopback 58443.
  It uses an official digest-pinned development snapshot, not the old checkout
  HEAD or release 1.16.1. The separate core PostgreSQL server has no host port.
- Existing projects use host 5432/5433/6379. Credify uses 55432/56379.
- Disk was 91% used, available RAM about 3.9 GiB at initial inspection.
- No Git repository currently exists in the Credify workspace.
- Local `.env` is a secret; do not print it or expand Compose config into output.
- Credify PostgreSQL/Redis have been stopped after Stage 6C verification. The
  pinned Fineract runtime was not started for Stage 6C and remains stopped.
  Volumes, credentials, TLS and synthetic fixtures remain.
  Recheck runtime state before assuming any service remains available.
- Ignored `.env` has retained KYC keys and synthetic collection enabled for smoke
  testing. Smoke data was purged/withdrawn; the temporary reviewer was demoted.
- Latest verification: Ruff passed; 123 files are formatted; migration upgrade
  and drift checks passed. 189 unit/API and 157 PostgreSQL/Redis integration
  tests passed. Eight synthetic Fineract tests from Stage 6B remain prior
  evidence; the live Core suite proved recovery by
  exact same-key replay after a committed transfer response was lost. One
  Starlette/TestClient HTTPX deprecation warning remains. Flutter is untouched;
  its 19 earlier tests are historical evidence.

