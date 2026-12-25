# Validation evidence

## 26 December 2026 event sub-wallet, web checkout & beneficiary directory

- `uv run --locked ruff format --check .` (181 files) and `uv run --locked ruff check .`: passed.
- `uv run --locked alembic upgrade head && uv run --locked alembic check`: migration `0021_event_subwallet_checkout` applied cleanly with no drift.
- `uv run --locked pytest -m 'not integration and not fineract'`: **203 passed**.
- `uv run --locked python scripts/test_integration.py tests/integration/test_fintech_sandbox.py tests/integration/test_persistence.py`: **9 passed** (including full `0021` downgrade/upgrade parity, fixed expiry validation, event sub-wallet settlement, public web checkout + confirmation, organizer withdraw to main wallet, and enriched beneficiary directory).
- Live end-to-end verification against running Docker backend + real core ledger confirmed event creation (`8200000011`), public `/pay/event/{code}` HTML checkout, `"I have made the payment"` verification crediting `₦15,000.00` to the event sub-wallet while main wallet remained unchanged, and organizer withdrawal moving `+₦15,000.00` into main wallet with sub-wallet returning to `₦0.00`.

## 25 December 2026 fintech sandbox, bills, and event ticketing

- `uv run --locked ruff format --check .` (179 files) and `uv run --locked ruff check .`: passed.
- `uv run --locked alembic upgrade head && uv run --locked alembic check`: migration `0020_fintech_sandbox` applied with no drift.
- `uv run --locked pytest -m 'not integration and not fineract'`: **203 passed** (including `deposit`/`withdraw` `paymentTypeId` serialization tests).
- `uv run --locked python scripts/test_integration.py`: **186 passed** (real PostgreSQL/Redis integration suite including `tests/integration/test_fintech_sandbox.py` covering KYC auto-approval, provisioning, idempotent demo funding, account lookup, electricity prepaid token, JAMB e-PIN, event creation, tiered ticket purchase, check-in duplicate rejection, and unified activity).
- `docker compose up -d --build --wait`: PostgreSQL, Redis, and FastAPI backend container healthy alongside isolated `credify-fineract` stack (`UP (TLS verified)`).
- Live end-to-end smoke test against `http://127.0.0.1:8000` with real Apache Fineract: verified demo funding, 10-digit account lookup, live P2P transfer execution (both accounts moved on Fineract), IKEDC prepaid electricity token + kWh, JAMB UTME PIN + serial, MTN airtime & 1GB data, event creation (Regular/Premium/Exclusive), buyer→organizer ticket purchase on Fineract, organizer ticket check-in + duplicate rejection, and unified `/api/v1/activity` feed.

## 21 December 2026 Compose backend service

- `docker compose config --quiet`: passed without printing expanded secrets.
- `docker compose --progress plain build backend`: built the Python 3.13 image
  with locked production dependencies. The first startup exposed an import-path
  error in the liveness setup command; the command was changed to module form,
  and the image rebuilt successfully.
- `docker compose up -d --wait`: PostgreSQL, Redis and backend became healthy.
  The backend applied the existing Alembic head and verified the pinned model.
- Host `GET /api/v1/health/live`: HTTP 200, `status=alive`.
- Host `GET /api/v1/health/ready`: HTTP 200, database and Redis both `ok`.
- `bash -n scripts/start_backend.sh` and `git diff --check`: passed.
- The existing `credify-dev` PostgreSQL volume was reused. No test or operation
  removed its data. The optional isolated Fineract stack was not started.

## 18 December 2026 commit verification

- `flutter analyze`: no issues; `flutter test`: 31 passed.
- `.venv/bin/ruff check .` and `.venv/bin/ruff format --check .`: passed.
- `.venv/bin/pytest -m 'not integration and not fineract'`: 202 passed.
- `.venv/bin/alembic upgrade head && .venv/bin/alembic check`: no schema drift.
- The full PostgreSQL/Redis integration run had 183 passes and two migration
  downgrade failures. After correcting the `0019` downgrade constraint names,
  both affected real PostgreSQL migration tests passed on a focused rerun. The
  full integration suite was not rerun after that correction.

## 16 December 2026 celebration preferences

- `uv run --locked ruff check` on changed backend files passed.
- `uv run --locked python scripts/test_integration.py tests/integration/test_celebrations.py`: 3 real PostgreSQL/Redis integration tests passed, including manual birthday set/clear and KYC source protection.
- `uv run --locked pytest -q tests/test_celebration_calendar.py`: 3 calendar rule tests passed.
- `uv run --locked python scripts/test_integration.py tests/integration/test_kyc.py`: 30 real PostgreSQL/Redis integration tests passed.
- `uv run --locked alembic upgrade head && uv run --locked alembic check`: migration applied to local Credify database and no drift detected.
- `uv run --locked pytest -q tests/test_migration_contract.py`: 1 passed.

Last runtime checks executed 13 December 2026 in `/home/deji/dev_ops/credify`. Tests below were run,
not inferred. Python dependency versions are pinned in `backend/uv.lock`.

## Current checkpoint: local passive liveness demo (Stage 8A/8B)

Intel Open Model Zoo `anti-spoof-mn3` ONNX was downloaded only after the review
in LIVENESS_EVALUATION.md. The local file matched the upstream 12,270,179-byte
size and SHA-384. ONNX Runtime loaded a 1×3×128×128 input and 1×2 output; a
zero tensor produced two finite probabilities summing to approximately one.
Real model inference on a blank synthetic JPEG returned inconclusive. This is
an integration/shape check, not a real-face accuracy or presentation attack test.

```text
uv run --locked ruff check .
All checks passed!
uv run --locked ruff format --check .
154 files already formatted
uv run --locked alembic upgrade head && uv run --locked alembic check
No new upgrade operations detected.
uv run --locked pytest -q -m 'not integration and not fineract'
199 passed, 189 deselected
uv run --locked python scripts/test_integration.py --tb=short
181 passed, 207 deselected
flutter analyze
No issues found!
flutter test -r compact
25 passed
flutter build apk --debug --dart-define=API_BASE_URL=http://10.0.2.2:8000/api/v1
Built build/app/outputs/flutter-apk/app-debug.apk (Android emulator URL)
flutter build apk --debug --dart-define=API_BASE_URL=http://127.0.0.1:8000/api/v1
Built build/app/outputs/flutter-apk/app-debug.apk (USB phone via adb reverse)
curl --fail http://127.0.0.1:8000/api/v1/health/ready
database=ok, redis=ok
```

The PostgreSQL/Redis integration cases covered owner scope, single use,
expiry, invalid/oversized JPEG, provider failure, coarse result persistence,
unchanged tier and the real model's blank-image result. The fake positive
provider is test-only and proves the API state transition, not model accuracy.
No Android device/emulator was attached, so no live camera test was claimed.
After the full backend suite, a focused expiry-during-inference case was added;
it exposed a stale ORM identity-map read. The final locked row now reloads from
PostgreSQL, and the focused liveness integration suite passed four cases after
the fix. The full suite above preceded this final guard.

## Current continuation checkpoint: transfer-bound Shield challenges Stage 7B

Migrations `0015_shield_challenges` and `0016_shield_settings_revision` add a
durable assessment/challenge record and monotonic settings revision. Sender-owned
password-confirmed issue/confirm routes bind a challenge to the exact transfer,
settings policy and five-minute expiry. Reissue, expiry, changed details and any
settings update invalidate it; concurrent confirmation is single use. The public
response always has `authorization_complete=false`. No Core dispatch, capacity
change, trusted verifier or complete risk rule was added.

```text
.venv/bin/ruff check .
All checks passed!
.venv/bin/ruff format --check .
144 files already formatted
.venv/bin/alembic upgrade head
Applied without error.
.venv/bin/alembic check
No new upgrade operations detected.
.venv/bin/python scripts/test_integration.py -k 'shield_challenge or migration_upgrade_downgrade_and_metadata_match' --tb=short
5 passed, 378 deselected
.venv/bin/pytest -p no:cacheprovider -m 'not integration and not fineract' --tb=short
197 passed, 186 deselected
.venv/bin/python scripts/test_integration.py --tb=short
178 passed, 205 deselected
```

Integration tests used the dedicated PostgreSQL/Redis stack and fake Core
adapter for transfer cases. New cases cover password failure, owner scope,
exact detail matching, expiry, reissue, replay denial, concurrent single use,
changed transfer/settings invalidation and execution remaining blocked even
after detail confirmation. The full suite passed migration downgrade/upgrade
and metadata parity. Live Fineract and Flutter tests were not rerun. The
existing TestClient/HTTPX deprecation warning remains. The full integration
run preceded the final recipient-snapshot guard; the four focused challenge
cases, Ruff and formatting were rerun afterward and passed.

## Prior checkpoint: Shield rule configuration Stage 7B

Migration `0014_shield_rule_config` stores optional local Night Guard hours and
an exact NGN threshold. Full owner settings updates validate both when enabled.
The pure evaluator handles Lagos midnight, inclusive threshold boundaries and
unconfigured/unavailable signals. It is not wired as transfer authorization;
every enabled Shield selection still blocks Core dispatch pending verified
transfer-bound challenges. No numerical defaults were chosen.

```text
.venv/bin/ruff check .
All checks passed!
.venv/bin/ruff format --check .
141 files already formatted
.venv/bin/alembic upgrade head
Applied without error.
.venv/bin/alembic check
No new upgrade operations detected.
.venv/bin/pytest -p no:cacheprovider tests/test_shield_rules.py --tb=short
8 passed
.venv/bin/python scripts/test_integration.py -k 'shield_settings or large_threshold_round_trips_exactly_and_evaluates_from_database or migration_upgrade_downgrade_and_metadata_match' --tb=short
9 passed, 370 deselected
.venv/bin/pytest -p no:cacheprovider -m 'not integration and not fineract' --tb=short
197 passed, 182 deselected
.venv/bin/python scripts/test_integration.py --tb=short
174 passed, 205 deselected
```

The integration suite used the dedicated PostgreSQL/Redis stack and fake Core
adapter for transfer cases. Migration upgrade/downgrade/metadata parity passed.
The new cases cover invalid/float thresholds, missing/equal/offset hours,
exact threshold round-trip and persisted rule evaluation. The live Fineract
suite and Flutter tests were not rerun. The existing TestClient/HTTPX warning
remains.

## Prior checkpoint: Shield settings Stage 7B first slice

Added owner-scoped `GET`/`PUT /api/v1/me/shield`, password-confirmed durable
settings, safe transactional change events and a fail-closed execution check for
enabled controls whose verifiers do not yet exist. Migration head is
`0013_shield_settings`; the application database was upgraded. No Night Guard
hours, threshold, risk decision or challenge is implemented yet.

```text
.venv/bin/ruff check .
All checks passed!
.venv/bin/ruff format --check .
137 files already formatted
.venv/bin/alembic upgrade head
Applied without error.
.venv/bin/alembic check
No new upgrade operations detected.
.venv/bin/pytest -p no:cacheprovider -m 'not integration and not fineract' --tb=short
189 passed, 175 deselected
.venv/bin/python scripts/test_integration.py -k 'shield_settings or enabled_unavailable_shield or migration_upgrade_downgrade_and_metadata_match' --tb=short
3 passed, 361 deselected
.venv/bin/python scripts/test_integration.py --tb=short
167 passed, 197 deselected
```

The integration suite used the dedicated PostgreSQL/Redis stack and a fake Core
adapter for transfer cases. New cases cover owner isolation, password failure,
full-replacement validation, safe event payload and blocking an existing
transfer intent when a control is enabled. Migration upgrade/downgrade/metadata
parity passed. Live Fineract and Flutter tests were not rerun. The existing
TestClient/HTTPX deprecation warning remains.

## Prior checkpoint: Emergency Lock activation Stage 7A

`POST /api/v1/me/emergency-lock` now atomically sets the customer lock, revokes
all sessions and writes a safe outbox intent. Outgoing transfer dispatch holds
sender and recipient row locks during the Core call to serialize with activation.
There is no customer unlock route; independent recovery verification is missing.
The schema head remains `0012_operations_identity`; no migration was needed.

```text
.venv/bin/ruff check .
All checks passed!
.venv/bin/ruff format --check .
130 files already formatted
.venv/bin/alembic check
No new upgrade operations detected.
.venv/bin/pytest -p no:cacheprovider -m 'not integration and not fineract' --tb=short
189 passed, 172 deselected
.venv/bin/python scripts/test_integration.py -k 'emergency_lock or migration_upgrade_downgrade_and_metadata_match' --tb=short
3 passed, 358 deselected (before the final in-flight race case was added)
.venv/bin/python scripts/test_integration.py -k 'emergency_lock' --tb=short
3 passed, 359 deselected
.venv/bin/python scripts/test_integration.py --tb=short
165 passed, 197 deselected
```

The full integration suite used the dedicated PostgreSQL/Redis stack and fake
Core adapter for transfers. The added cases cover password failure, revocation
of two sessions and refresh credentials, denied login, blocked execution of an
existing intent, and activation waiting for a Core submission in flight. Migration
upgrade/downgrade parity passed in the full suite. The live Core suite and
Flutter tests were not rerun. One existing TestClient/HTTPX deprecation warning
remains.

## Prior checkpoint: operations identity Stage 6D

Added `OPERATIONS_REVIEW.md`, a distinct `operations` role with local audited
maker/checker duty grants, and a bounded, audited operations case-list route.
Migration head is `0012_operations_identity`. No adjudication action, transfer
state transition, capacity release, Core call or policy enablement was added.
The route is local development/test only; grants use an operator-only script.
No-reference outcomes remain blocked without exact Core evidence. Next is Stage
7A Emergency Lock activation, session revocation and a safe recovery policy.

```text
.venv/bin/ruff check --no-cache .
All checks passed!
.venv/bin/ruff format --check --no-cache .
129 files already formatted
.venv/bin/alembic upgrade head
.venv/bin/alembic check
No new upgrade operations detected.
.venv/bin/pytest -p no:cacheprovider -m 'not integration and not fineract' --tb=short
189 passed, 169 deselected
.venv/bin/python scripts/test_integration.py --tb=short
161 passed, 197 deselected
.venv/bin/python scripts/test_integration.py -k 'operations_identity or migration_upgrade_downgrade_and_metadata_match' --tb=short
5 passed, 354 deselected (after the final role and downgrade guards)
```

The integration suite uses the dedicated `credify_test` PostgreSQL database and
Redis, with a fake Core adapter for transfer service cases. Its migration test
upgraded, downgraded and compared metadata with the new schema. The three new
operations tests cover denied broad-admin access, session invalidation on grant
and revoke, audited queue access, and rejection of a customer with a beneficiary
relationship. A fourth operations test confirms migration downgrade refuses to
turn an operations principal into a customer. The live Fineract suite was not rerun because no Core adapter or
execution behavior changed. One existing TestClient/HTTPX deprecation warning
remains. The full integration run preceded final narrow role/downgrade guards;
the four operations tests and migration parity were rerun afterward.

## Prior checkpoint: saved-receipt recovery Stage 6C

Stage 6A provides owner-scoped intent POST/GET routes and sender-scoped
idempotency. Stage 6B adds a local-only execute route requiring password
reauthentication, a default-off feature switch and the explicitly configured demo
policy. Stage 6C adds sender-scoped, cursor-paged workflow history, limited to
safe workflow fields, and read-only re-verification of a saved candidate receipt.
Migration `0011_transfer_receipt_recovery` stores unverified candidate IDs apart
from verified receipts. Execution/recovery remains restricted
to development + loopback Core tenant `default`; broader Shield and Emergency
Lock controls are future work. Unknown outcomes without a saved receipt ID
cannot be safely reconciled automatically. See `TRANSFERS.md`; next is a narrow
operations review policy for these no-reference cases.
Migration head at that checkpoint: `0011_transfer_receipt_recovery`.

```text
uv run ruff check .
All checks passed!
uv run ruff format --check .
123 files already formatted
uv run alembic upgrade head && uv run alembic check
No new upgrade operations detected.
uv run pytest -m 'not integration and not fineract' --tb=short
189 passed, 166 deselected
uv run python scripts/test_integration.py --tb=short
157 passed, 197 deselected (full suite before the diagnostic-only case)
uv run python scripts/test_integration.py -k unknown_transfer_diagnostics --tb=short
1 passed, 354 deselected
uv run python scripts/list_unknown_transfers.py --limit 20
[]
uv run python scripts/test_fineract.py --tb=short
8 passed, 343 deselected
```

The integration suite covers Stages 6A–6C with real PostgreSQL/Redis, including
intent idempotency, unauthorized reads, password reauthentication, execution
default-off, capacity state transitions, definite rejection, malformed receipt
handling, Core read failure and lost-response replay using an immutable Core
request snapshot. The live pinned-Core suite includes the simulated commit/lost
response followed by an exact same-key retry; it returned the original detail ID
and confirmed the sender/recipient balances changed only once. The 8 live Core
tests use synthetic demo accounts. Stage 6C adds real PostgreSQL/Redis checks for
sender-scoped history, stable pagination, response privacy, empty histories,
invalid cursors, candidate receipt persistence, read-only matching/mismatching
reconciliation, and proof that reconciliation never issues another Core POST.
Migration tests include upgrade/downgrade parity for `0011`. Tests did not execute through the public app
against Fineract; service orchestration uses a fake adapter in PostgreSQL tests.
One existing Starlette/TestClient HTTPX deprecation warning remains.

The local diagnostics command was also run against the dedicated development
database and returned an empty JSON list. It is restricted to that loopback DB;
it displays no customer IDs or amounts and makes no state changes. The 8 live
Fineract tests above were last run at the Stage 6B checkpoint, not during this
Stage 6C validation.

## Prior checkpoint: demo tiers and limits Stage 4B

Stage 4B added **85 cases**: 44 exact-money/configuration/day-boundary cases and
41 real PostgreSQL/Redis/API cases. **288 cases ran and passed in this stage**:
171 unit/API/mock and 117 persistence/API cases. Together with 8 prior unchanged
live Fineract cases, evidence covers 296 backend cases across suites. Live core
and Flutter tests were not rerun for these application-only changes.

```text
uv run ruff check .
All checks passed!
uv run ruff format --check .
90 files already formatted
uv run alembic upgrade head
0005_demo_limits applied to the application database
uv run alembic check
No new upgrade operations detected.
uv run pytest -m 'not integration and not fineract' --tb=short
171 passed, 125 deselected
uv run python scripts/test_integration.py --tb=short
117 passed, 179 deselected
```

The real PostgreSQL suite passed full migration downgrade/upgrade/metadata
parity. New cases cover exact caps, malformed/float amounts, complete monotonic
policy validation, Lagos midnight/year rollover, current approved evidence,
withdrawal/rejection/expiry, contact prerequisite and audited promotion/demotion.
The full synthetic HTTP review flow reaches the test-configured demo tier while
contact ownership and official verification stay false.

Concurrent distinct reservations cannot oversubscribe; identical workflows
deduplicate. Changed financial input/owner conflicts. State/event/assignment
rollback, revoked sessions and stale loaded user restrictions are tested.
Tier audit failure cannot partially issue login credentials or rotate refresh
credentials; retry with the original refresh succeeds after failure is removed.

Tests also verify shared usage across policy versions/tier downgrades, pending
and UNKNOWN carry-forward, late settlement, no UNKNOWN release/redispatch,
pre-dispatch reauthorization after changed policy/evidence/account restrictions,
and internal settlement after a subsequent account lock/policy disable. These
are limit workflow fixtures, not live core transfers. No default caps were
enabled locally and no Fineract/Flutter source or dependency lock changed.

The existing upstream HTTPX/TestClient warning remains unsuppressed. Supporting
Credify services were stopped after verification, preserving volumes/secrets.

## Synthetic KYC Stage 4A checkpoint

Stage 4A added **61 cases**: 31 validation/encryption/configuration and 30 real
PostgreSQL/Redis/API cases. Evidence totals **211 backend cases across suites**:
127 unit/API/mock, 76 PostgreSQL/Redis, and 8 previously verified live core cases.
The unchanged live Fineract suite was not rerun for KYC-only work.

```text
uv sync
cryptography 51.0.1 installed and locked
uv run ruff check .
All checks passed!
uv run ruff format --check .
79 files already formatted
uv run alembic upgrade head
0004_demo_kyc applied to the application database
uv run alembic check
No new upgrade operations detected.
uv run pytest -m 'not integration and not fineract'
127 passed, 84 deselected
uv run python scripts/test_integration.py --tb=short
76 passed, 135 deselected
```

Migration tests exercised clean upgrade/downgrade/re-upgrade and metadata parity
for the new KYC/audit tables. Coverage includes consent/shape/date validation,
masked responses, authenticated encryption and record/owner/kind context binding,
wrong keys/corruption, rotation, retention, withdrawal, PostgreSQL constraints,
cross-owner denial, fresh administrator login, claim/revision enforcement,
audited sensitive access before demo approval and unchanged tier/contact status.
Sensitive inputs were checked against logs and event payloads.

Failure/concurrency checks include simultaneous duplicate submissions, opposite
reviewer/customer lock sets, role/session changes after authentication, Redis
outage, and rollback of submission/access/decision/withdrawal when auditing fails.
Rotation cursor testing handles earlier records expiring during the scan.
Operator role changes are durably audited and revoke old sessions.

An actual HTTP/CLI smoke test used a temporary loopback API and synthetic records
in the dedicated application database. It passed masked collection, role CLI
grant/session invalidation, fresh login, claimed/audited sensitive access, demo
approval with tier still 0, offline key preparation and two-row batch rotation,
API restart/decryption, expiry masking, CLI purge, and withdrawal of approved demo
data. The temporary reviewer was demoted afterward. No secrets or sensitive
responses were displayed. The temporary API was terminated; supporting services
were stopped after verification, preserving volumes/private configuration.

The existing upstream HTTPX/TestClient deprecation warning remains unsuppressed.
No Flutter source/integration changed; Flutter/native/core tests were not repeated.

## Identity Stage 3B checkpoint

Stage 3B added 19 real PostgreSQL/Redis cases. Current evidence totals **150
passing backend cases across suites**: 96 unit/API/mock, 46 PostgreSQL/Redis,
8 previously verified live core cases. Migration `0003_refresh_devices` applied
to the application database and clean test upgrade/downgrade; Alembic found no
drift. Ruff passed; 61 files were already formatted.

```text
uv run pytest -m 'not integration and not fineract'
96 passed, 54 deselected
uv run python scripts/test_integration.py --tb=short
46 passed, 104 deselected
```

New checks cover access/refresh rotation, absolute expiry, hashed refresh storage,
committed replay revocation, concurrent single-use/replay handling, logout/session
revocation, locked/inactive users, device ownership/revocation, cross-user API
denial and database FK enforcement, client trust/owner injection rejection,
lock-between-authentication-and-mutation denial, and rollback/nonconsumption on
outbox or Redis failure. No refresh token, access token or device label is put
in event payloads. Redis rate limiting also protects refresh.

Actual HTTP smoke testing for Stage 3A passed against the application database:
registration 201, login/profile 200, logout 204, then revoked token 401. A separate
Stage 3B HTTP smoke check also passed against the restarted factory: readiness,
device creation, bound login, refresh rotation, old-access rejection, replay
revocation, device revocation, denied re-login with the revoked device, owned
session listing and logout. Only status summaries were displayed; no credentials
were printed. Core tests were not repeated for
these identity-only changes; the earlier results remain separately recorded.

Temporary API and both Credify Compose stacks were stopped after verification,
preserving their volumes, local configurations and TLS material. Unrelated
project services were left running. See README for exact restart commands.

## Identity Stage 3A checkpoint

After the core checkpoint, Stage 3A added 15 identity/password validation cases
and 19 real API/persistence cases. Migration `0002_identity` applied successfully,
and Alembic reported no schema drift. Current evidence totals **131 passing
backend cases across suites**: 96 unit/API/mock, 27 PostgreSQL/Redis, 8 live core.

```text
uv run ruff check .
All checks passed!
uv run ruff format --check .
56 files already formatted
uv run alembic upgrade head
Success
uv run alembic check
No new upgrade operations detected.
uv run pytest -m 'not integration and not fineract'
96 passed, 35 deselected
uv run python scripts/test_integration.py --tb=short
27 passed, 104 deselected
```

Identity checks include real Argon2id hashing, duplicate normalized contacts,
concurrent registration uniqueness/atomicity, opaque token hashing and expiry,
logout revocation, generic wrong/missing/disabled/locked credential failure,
durable lock/account-state rechecks, rejection of client-selected roles/tiers,
real Redis counters and TTL, ignored untrusted forwarding headers, Redis-down
rejection and rollback when outbox writing fails. Logs/events were checked for
submitted contact/password/token absence. Phone shape acceptance never marks
ownership verified, and no tier is granted by registration.

The live core setup helper was rerun with existing credentials and fixtures;
generated credentials were retained and balances were unchanged, confirming the
synthetic opening fixture was not deposited twice. Live core tests were not
repeated for identity-only changes. The upstream TestClient warning remains.

## Fineract checkpoint (preceding Stage 3A)

The foundation results below remain the earlier evidence. Subsequent work added
50 mocked adapter cases and 8 opt-in live core cases. **97 backend cases have
passed across these suites** (81 unit/API/mock, 8 PostgreSQL/Redis foundation,
8 live core). Stage 3 identity is the next active implementation task.

- `uv run pytest -m 'not integration'` before the live suite was added:
  81 passed, 8 foundation cases deselected.
- `uv run python scripts/test_fineract.py --tb=short`: 7 original live cases
  passed against the pinned core.
- `uv run python scripts/test_fineract.py -k changed_payload --tb=short`:
  the additional live changed-payload case passed (1 passed, 96 deselected).
- Ruff checks passed and 45 Python files were formatted at the core checkpoint.
- `scripts/check_fineract.py --wait 180`: UP with TLS verification enabled.
- Runtime `/actuator/info` reported source commit
  `a75b3b7056c0b76077e69701711d1443d54d77e4`, describe
  `1.16.1-1183-ga75b3b7-dirty`. Image digest is pinned in Compose. This is an
  official development image; the dirty build marker is recorded, not hidden.
- Real Fineract Liquibase startup/migrations succeeded on the separate local
  PostgreSQL 17 server. Generated certificate validation and rotated API
  credentials were exercised, with no TLS bypass or displayed secrets.
- Configured NGN, explicit cash-accounting GL mappings/liability-transfer mapping,
  two active savings accounts and a labelled synthetic opening ledger fixture.

Live cases exercise balances/currency, customer/application/approval/activation,
internal movement, same-key duplicate suppression, insufficient-funds rejection,
known-detail lookup, missing resources and certificate trust. The lost-response
case performs a real core transfer then injects a simulated response loss; it
proves the adapter does not retry. It does not prove fully automatic recovery
when no reference is available. Changed-payload testing confirmed core idempotency
returns the old result rather than validating a new payload; Credify needs its
own canonical fingerprint in its future transfer workflow.

Setup testing exposed and corrected actual compatibility details: container UID
access to the private keystore, core password policy (12–50 characters with
composition/no consecutive repeated characters), mandatory person legalFormId,
and mandatory demo-deposit paymentTypeId. Confirmed rejected fixture commands
were retained in local history; corrected requests used separately reviewed
operation keys. No uncertain financial command was blindly retried.

## Backend foundation (initial pass)

From `backend/`:

| Command | Result |
| --- | --- |
| `uv sync` | Resolved dependencies, created local `.venv` and lockfile |
| `python3 scripts/init_local_env.py` | Created ignored `.env` with generated local credentials and mode 0600 |
| `docker compose up -d --pull never --wait --wait-timeout 40` | Dedicated PostgreSQL/Redis containers healthy; reused cached images |
| `uv run alembic upgrade head` | Initial application migration applied to fresh `credify_app` |
| `uv run --locked alembic check` | No new upgrade operations detected |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked ruff format --check .` | 31 files already formatted |
| `uv run pytest -m 'not integration'` | 31 passed; 8 integration cases deselected |
| `uv run --locked python scripts/test_integration.py` | 8 passed against real PostgreSQL/Redis; 31 unit/API cases deselected |

The **39 backend test cases** cover required/incomplete settings, secret-safe
configuration display, origin rules, live/ready distinction, outdated migrations,
dependency failures, correlation IDs, generic error contracts, sensitive-input
omission in application logs/errors, docs exposure policy, migration-head
consistency, real upgrade/downgrade/upgrade and metadata parity, UUID/JSONB/timezone
persistence, explicit transaction rollback/no implicit commit, inbox uniqueness,
database check constraints, actual readiness and expiring Redis state.

Unit/API dependency failures use test doubles. Persistence/migration/Redis checks
use the real isolated development services, with `credify_test` separate from the
application database. No SQLite substitute was used. No Fineract, Kafka, customer
authentication, transfer or biometric test is claimed.

The installed Starlette TestClient emits one upstream deprecation warning about
its HTTPX compatibility path recommending HTTPX2. Tests pass using the locked
versions. No warning was suppressed. Treat a future TestClient migration as a
separate dependency task. Alembic's path-separator warning was resolved by setting
`path_separator = os`.

## Actual HTTP smoke test

Started the API with:

```sh
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

Real curl requests returned HTTP 200 with:

```json
{"status":"alive"}
```

and:

```json
{"status":"ready","checks":{"database":"ok","redis":"ok"}}
```

Compose confirmed healthy services on loopback 55432/56379. The API and these
Credify containers were stopped after verification; configuration and PostgreSQL
volume were preserved. No unrelated project's services were stopped or modified.

## Flutter regression checks

From the workspace root:

```text
flutter analyze
No issues found!

flutter test
19 tests passed.
```

No Flutter source, dependencies, branding or sample-state boundaries changed.
No native build, camera, biometric, web release build or external integration
validation was run in this backend pass.

## Environment audit limitations

Bounded Kubernetes queries failed with `no route to host` for the configured
minikube API. No cluster state or operator version could be confirmed. Fineract
source inspection is not a running integration test. See the repository audit
for observed files, versions, resource constraints and the phased continuation.
