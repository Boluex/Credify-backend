# Continuation status

## 26 December 2026 event sub-wallets, fixed expiry, Remita/Flutterwave-style web checkout & beneficiary directory

- **Migration `0021_event_subwallet_checkout`:** Added fixed `expiry_option` presets
  (`2_weeks`, `3_weeks`, `1_month`, `2_months`, max 2 months; custom expiry dates rejected),
  `expires_at`, dedicated per-event Fineract sub-wallet columns (`subwallet_core_account_id`,
  `subwallet_account_number` formatted `82XXXXXXXX`), `event_checkout_sessions`, and
  `event_withdrawals`.
- **Event Sub-Wallet & Organizer Withdraw:** Paid event tickets (both in-app and via shared
  web checkout links) settle into the event's dedicated sub-wallet. Organizers monitor live
  sub-wallet balances on the event dashboard and transfer settled funds into their main
  Credify wallet via `POST /api/v1/events/{event_id}/withdraw`.
- **Public Event Checkout Website (`GET /pay/event/{event_code}`):** Shareable event and
  tier-specific links carry the event code (`EVT-XXXXXX`) and render a mobile-first bank
  transfer checkout page showing exact tier pricing, dedicated event account number, payment
  code, countdown, and `"I have made the payment"` verification (`POST /api/v1/events/public/checkout/{checkout_code}/confirm`),
  crediting the event sub-wallet and issuing ticket passes.
- **Beneficiary Directory & Clean Copy:** Added `GET /api/v1/accounts/beneficiaries` for
  persistent saved beneficiary names and 10-digit account numbers while keeping
  `/api/v1/beneficiaries` privacy contract unchanged; removed internal core-banking vendor
  names from user-facing strings.

## 25 December 2026 interactive fintech sandbox, bills & event ticketing

Added the local development interactive fintech sandbox (`CREDIFY_DEMO_SANDBOX_ENABLED`,
default `false`, rejected in production) alongside full bills & utilities and event
ticketing modules backed directly by real Apache Fineract savings accounts:

- **Synthetic KYC auto-approval & wallet provisioning:** In development sandbox mode,
  `POST /api/v1/kyc/submissions` encrypts/audits the submission and immediately approves it
  (`APPROVED_BY_ADMIN_FOR_DEMO`) so customers reach Tier 1 (BVN) / Tier 2 (NIN) right away.
  `POST /api/v1/accounts/me/provision` activates the Fineract client + NGN savings account
  and assigns a unique 10-digit account number (`81{core_account_id:08d}`).
- **Demo funding, recipient lookup & unified activity:** `POST /api/v1/accounts/me/demo-fund`
  credits real Fineract savings accounts via `CoreBankingAdapter.deposit` (idempotent,
  capped at ₦1,000,000.00); `GET /api/v1/accounts/lookup` resolves active recipients by
  10-digit account number, email, or phone; `GET /api/v1/activity` aggregates incoming and
  outgoing transfers, demo fundings, bill payments, and event ticket purchases/sales.
- **Bills & utilities (`/api/v1/bills/*`):** Catalog, meter/profile verification, and
  idempotent Fineract-debited payments (`CoreBankingAdapter.withdraw`) for 8 Nigerian
  electricity DISCOs (generating 20-digit STS prepaid tokens + kWh), education PINs
  (JAMB UTME/DE, WAEC Result/GCE, NECO, NABTEB with PIN + serial), and MTN/Airtel/Glo/9mobile
  airtime & data plans.
- **Event ticketing (`/api/v1/events/*`):** Event creation with expected attendance and
  1–6 custom ticket tiers (e.g. Regular, Premium, Exclusive), browse/search/mine listings,
  atomic `FOR UPDATE` ticket purchases settling buyer → organizer directly in Fineract
  (`submit_transfer`), QR ticket pass codes (`CRDTKT-...`), `/events/tickets/me`, and
  organizer `/events/{id}/check-in` rejecting duplicate check-ins.
- **Migration head:** `0020_fintech_sandbox` (`account_number` on `core_account_mappings`,
  plus `wallet_fundings`, `bill_payments`, `events`, `event_ticket_tiers`, `event_tickets`).
- **Docker Compose:** Attached `backend` to `credify-fineract_default` with optional
  `.env.fineract` and mounted local Fineract CA certificate for live core connectivity.

## 21 December 2026 Compose API startup

The local Compose stack now includes the FastAPI backend alongside PostgreSQL
and Redis. Its image uses locked Python dependencies; the container applies
migrations and verifies the pinned liveness model before starting Uvicorn. The
model has a separate named volume, while the existing customer PostgreSQL volume
is retained. Compose startup and both host health endpoints passed. The host API
startup script now requests only PostgreSQL and Redis
so it can still run Uvicorn on the host without a port conflict. Fineract remains
an optional isolated stack, not an API startup dependency. See README and
VALIDATION.md for the actual checks on this change.

## 16 December 2026 app update

The customer celebration preferences API now stores seven event selections,
first-signup completion and an optional birthday month/day in PostgreSQL.
Synthetic KYC submission copies DOB month/day; withdrawal and retention purge
clear it. A separate manual reminder birthday can be set/cleared without
verification, and source tracking protects it from KYC updates. Migration head
is `0019_celebration_birthday_source`. The app's local
PostgreSQL named volume was inspected and already persists; it contained five
users. See `CELEBRATIONS.md` and `VALIDATION.md`. The upcoming endpoint computes
reviewed fixed/annual observances, while unconfirmed Eid has no date. Reminder
delivery and an admin date editor are not implemented in this backend slice.

Updated 16 December 2026. Treat this file as the resume checkpoint; verify runtime
state again. Original requirements are the two Word files in `backend/`.

## Earlier checkpoint: local Android liveness demo

Stage 8A selected Intel Open Model Zoo `anti-spoof-mn3` after reviewing code and
weight licence/provenance, input/output and limitations. Stage 8B now has a
pinned/checksummed local model setup, bounded JPEG capture, owner-scoped
five-minute single-use attempts, server-side ONNX inference, no raw media in
PostgreSQL/logs, and a Flutter front-camera flow. Read LIVENESS_EVALUATION.md.
This is passive single-photo anti-spoofing only; it does not match an identity,
change tier or authorize money movement. The user asked to leave other stages
for now. The liveness feature has no default-off flag; local setup obtains the
reviewed model automatically. No Android device was attached for a live camera
run. Other financial gates remain as recorded below.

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
- Stage 6D operations foundation: `docs/OPERATIONS_REVIEW.md` defines separate
  maker/checker duties, exact positive evidence, the missing negative-evidence
  contract and decision audit requirements. Migration `0012_operations_identity`
  adds a dedicated operations role, one revocable duty per user, and grant/access
  audit. A local operator helper grants/revokes duties and invalidates sessions;
  it cannot convert customers with financial/KYC activity or existing admins.
  The loopback-only authenticated `/operations/transfers/cases` endpoint shows
  bounded minimal diagnostics with an access audit. There is no financial
  decision route; transfer and capacity behavior is unchanged.
- Stage 7A Emergency Lock activation: authenticated customers confirm their
  current password at `POST /api/v1/me/emergency-lock`. One PostgreSQL commit sets
  the durable lock, revokes every access/refresh session family and writes an
  allowlisted event. A dispatch guard holds sender/recipient user locks during
  the Core submission/receipt read. Lock activation waits for a call already in
  flight; once activation commits, no further Core POST may begin for that user.
  There is no unlock route because independent recovery verification is absent.
  Uncertain outcomes retain capacity. No migration was required.
- Stage 7B first slice: owner-scoped GET/PUT `/api/v1/me/shield` persists six
  Boolean Shield selections with current-password confirmation and a safe
  transactional event. Migration `0013_shield_settings` introduced the table. Any enabled
  selection blocks outgoing Core dispatch until its rule and trusted verification
  path are implemented; no setting silently enables a missing verifier. Local
  hours, thresholds, risk decisions and challenges are not implemented yet.
- Stage 7B rule configuration slice: migration `0014_shield_rule_config` stores
  optional Lagos Night Guard hours and an exact NGN large-transaction threshold.
  The password-protected full settings update validates them when enabled. A
  pure rule evaluator handles midnight, inclusive threshold boundaries and
  unconfigured/unavailable signals. It does not authorize transfers; every
  enabled Shield selection still blocks Core dispatch. See `SHIELD.md`.
- Stage 7B challenge metadata slice: migrations `0015_shield_challenges` and
  `0016_shield_settings_revision` persist transfer-bound assessment signals,
  decision, exact detail snapshots, settings revision and five-minute expiry.
  Sender-owned password-confirmed issue and explicit detail-confirm routes
  invalidate on reissue, expiry, transfer changes or any settings update.
  Confirmation is single use but never authorizes Core dispatch or changes
  capacity. No trusted verifier is connected; `authorization_complete` is
  always false. See `SHIELD.md`.

See `VALIDATION.md` for exact evidence and warnings.

## Next task

**Next after the requested liveness demo: complete Stage 7B remaining risk
rules and trusted verification policy.** Keep numerical policy disabled until
explicit demo choices exist. Challenge detail confirmation is not a trusted
identity factor or transfer authorization.

Prove a supported, exact Core evidence source and finality contract before any
no-reference rejection or capacity release. The policy documents why no such
negative evidence exists today. The operations foundation does not provide final
adjudication. Proceed to the remaining Shield controls while
that evidence dependency is unresolved.

Keep unresolved outcomes blocked when neither exact same-key replay nor a saved
candidate detail read can return a verifiable receipt. No-reference outcomes need
a future operations adjudication process and independent evidence; do not assign that
power to the existing broad admin role. Shield rules/challenges and Kafka remain
future work. A first Flutter API slice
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

independent negative evidence/adjudication; independently verified Emergency
Lock recovery; Shield rules/challenges;
production validation and identity binding for the local liveness demo; Kafka infrastructure/outbox publisher/
consumers/DLQ; notifications/audit/support; hardening; Flutter API wiring.

## Environment constraints

- Kubernetes context `minikube` was unreachable; do not assume live resources.
- Core runtime has been started and verified for this phase on loopback 58443.
  It uses an official digest-pinned development snapshot, not the old checkout
  HEAD or release 1.16.1. The separate core PostgreSQL server has no host port.
- Existing projects use host 5432/5433/6379. Credify uses 55432/56379.
- Disk was 91% used, available RAM about 3.9 GiB at initial inspection.
- `backend/` is its own Git repository, separate from the parent Flutter repo.
- Local `.env` is a secret; do not print it or expand Compose config into output.
- Credify PostgreSQL/Redis were restarted for Stage 7A verification. The
  pinned Fineract runtime was not started for Stage 6C and remains stopped.
  Volumes, credentials, TLS and synthetic fixtures remain.
  Recheck runtime state before assuming any service remains available.
- Ignored `.env` has retained KYC keys and synthetic collection enabled for smoke
  testing. Smoke data was purged/withdrawn; the temporary reviewer was demoted.
- Latest verification: Ruff, migration upgrade/drift, 199 unit/API tests and
  181 PostgreSQL/Redis integration tests passed after the liveness demo.
  Focused liveness and prior challenge/migration cases passed. See
  `VALIDATION.md` for commands and evidence boundaries.
  3 focused Emergency Lock integration cases passed, plus migration parity in
  the full suite. Eight synthetic Fineract tests from Stage 6B remain prior
  evidence; the live Core suite proved recovery by
  exact same-key replay after a committed transfer response was lost. One
  Starlette/TestClient HTTPX deprecation warning remains. Flutter liveness capture
  is connected and its 25 tests pass; no Android camera device was attached.
  A debug Android APK compiled for the emulator base URL; focused liveness
  integration cases were rerun after the final expiry-during-inference guard.

