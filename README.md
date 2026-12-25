# Credify backend

FastAPI modular monolith for Credify's learning/portfolio backend. The current
deliverable includes the application foundation and a tested Fineract adapter
with an isolated synthetic core runtime, plus registration/login/profile/logout.
Refresh rotation/reuse detection, device ownership and session revocation are
implemented. Encrypted self-declared demo KYC and protected review are also
implemented. Configurable synthetic demo tiers and durable limit reservations
are implemented; policy defaults disabled until prerequisites/caps are chosen.
Durable Fineract client/account mappings and synthetic onboarding recovery are
implemented behind an internal service. Owner-scoped wallet reads, exact-UUID beneficiaries, and sender-idempotent
transfer intent/execution routes are available. Execution is limited to synthetic
local development, disabled by default, and only targets loopback Fineract tenant
`default`; it is not a production payment service. Customer-owned transfer
history and read-only recovery for saved receipt references are implemented.
No-reference adjudication, broader Shield rules and Kafka workers remain pending.
An owner-scoped passive liveness demo accepts one Android JPEG capture and returns
a model assessment. It does not match identity or change account tier. See
[LIVENESS_EVALUATION.md](docs/LIVENESS_EVALUATION.md). Dedicated local operations identities can read a bounded
unresolved-case queue, but cannot change financial outcomes. The review policy
and evidence blockers are in [OPERATIONS_REVIEW.md](docs/OPERATIONS_REVIEW.md).
Flutter has an initial API slice, but live transfer execution is not wired to it.
Customers can activate a durable Emergency Lock through
`POST /api/v1/me/emergency-lock` with their current password. It revokes all
sessions. An independently verified unlock process is pending; there is no
customer unlock route. See [AUTHENTICATION.md](docs/AUTHENTICATION.md).
Owner-scoped `GET` and `PUT /api/v1/me/shield` store password-confirmed Shield
selections. Enabled selections block local transfer dispatch until their rules
and trusted verification paths are implemented. See [TRANSFERS.md](docs/TRANSFERS.md).
Night Guard hours and an exact NGN large-transaction threshold can be configured
without enabling execution; the current rule evaluator never authorizes a
transfer. See [SHIELD.md](docs/SHIELD.md).
Sender-owned Shield challenge routes persist a transfer-bound assessment and
single-use detail confirmation. They never release an outgoing transfer; the
trusted verification path remains pending. See [SHIELD.md](docs/SHIELD.md).

Read [the audit](../docs/REPOSITORY_AUDIT.md), [current status](docs/STATUS.md)
and [the continuation prompt](../docs/BACKEND_AGENT_PROMPT.md) before expanding
the application. The two supplied Word documents remain unchanged in this folder.

Celebration reminder choices and first-signup completion are stored per customer
in PostgreSQL. See [CELEBRATIONS.md](docs/CELEBRATIONS.md). Existing users remain
in the named PostgreSQL volume across normal Compose restarts; do not use
`docker compose down -v` unless intentionally deleting local data.

## Local setup

To run the whole local API stack in Docker, from `backend/`:

```sh
python3 scripts/init_local_env.py
docker compose up --build -d --wait
curl --fail http://127.0.0.1:8000/api/v1/health/ready
```

Compose starts PostgreSQL, Redis and FastAPI. The backend container applies
Alembic migrations, verifies or downloads the pinned liveness model, then starts
Uvicorn. The model has its own named volume; the existing PostgreSQL volume is
preserved. The API binds host loopback port **8000**. Use `docker compose logs
backend` to inspect startup and `docker compose stop` to stop the stack. This
stack does not start the separate Fineract demo, which is optional for API
startup and remains under `infrastructure/fineract/`.

To run the API directly on the host instead, use Python 3.13 and uv:

```sh
uv sync --locked
python3 scripts/init_local_env.py
docker compose up -d --wait
uv run --locked alembic upgrade head
uv run --locked python scripts/init_liveness_model.py
uv run --locked uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

Or use the host API convenience script (starts PostgreSQL/Redis, applies
migrations, configures `adb reverse tcp:8000 tcp:8000` when an Android device
is connected, and runs Uvicorn on `127.0.0.1:8000`; pass `--with-fineract`
to also start the isolated Fineract stack, `--web` for Flutter web CORS, or
`--stop` to stop containers):

```sh
./scripts/start_backend.sh
```

The init script creates `.env` once, with a generated local PostgreSQL password
and permissions 0600. It preserves existing configuration. Do not paste `.env`
into chat, commit it, or print expanded Compose config (it includes passwords).
`.env.example` describes the variables. This stack is for local development.

Compose project `credify-dev` uses its own PostgreSQL database/volume and Redis
container. PostgreSQL binds loopback **55432**, Redis **56379**. Existing services
on 5432/6379 are unrelated. No Fineract or Kafka image is pulled by this stack.
To require cached images, add `--pull never` to `docker compose up`.

Use a new terminal to check:

```sh
curl --fail http://127.0.0.1:8000/api/v1/health/live
curl --fail http://127.0.0.1:8000/api/v1/health/ready
```

Interactive API documentation: `http://127.0.0.1:8000/docs` (development/test).
OpenAPI: `/openapi.json`. Both are disabled when `CREDIFY_ENVIRONMENT=production`.
Production mode does not make this foundation production-ready.

`live` checks the HTTP process only. `ready` returns 200 only when PostgreSQL has
the expected Alembic revision and Redis answers PING; otherwise 503. A database
without the migration returns unavailable; an existing but outdated revision
returns migration_required. The probe does not claim Fineract/Kafka readiness.

For Flutter web later, allow its exact development origin using JSON such as
`CREDIFY_CORS_ORIGINS=["http://localhost:3000"]`. Browser hostnames and ports must
match. Origins default to none. Native apps do not use browser CORS. Keep Fineract
credentials on the backend, never in Flutter.

## Test liveness on Android

Start the backend with `./scripts/start_backend.sh`. This verifies the pinned
model download on first start and checks it on later starts. Sign up and log in
in the Flutter app, then open **Account verification → Try liveness check**.
Grant Android camera permission and press **Capture face**. The backend reports
`LIVE_LIKELY`, `SPOOF_LIKELY` or `INCONCLUSIVE`; no result verifies identity or
unlocks a transfer. The temporary phone capture is deleted after upload, and
the backend does not store the image. This is a passive single-photo demo.

For an Android emulator (with a front camera configured):

```sh
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000/api/v1
```

For a USB Android phone with debugging enabled, run `adb reverse tcp:8000
tcp:8000` (the startup script also tries this), then:

```sh
flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8000/api/v1
```

Run Flutter commands from the repository root.
If using the locally built APKs, install `build/app/outputs/flutter-apk/credify-emulator-debug.apk`
for an emulator or `build/app/outputs/flutter-apk/credify-phone-debug.apk` for a USB phone.
The phone build needs `adb reverse tcp:8000 tcp:8000`. APKs are local build artifacts,
not committed to GitHub.

## Checks

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -m 'not integration and not fineract'
uv run --locked alembic check
uv run --locked python scripts/test_integration.py
```

The integration helper creates **credify_test**, separate from **credify_app**,
using this dedicated local PostgreSQL server. It requires the local application
URL to identify `credify_app`. Tests clean application rows and exercise migration
downgrade/upgrade only inside the test database. Never point this helper at
a shared or live database. It does not use SQLite as a substitute for PostgreSQL.
Redis checks use a random `credify:test:` key with TTL and remove only that key;
they do not FLUSHDB. Integration tests skip if their explicit test URL is absent.

To use an independently provisioned test database instead of the helper, set
`CREDIFY_TEST_DATABASE_URL` to a PostgreSQL URL whose database is exactly
`credify_test`, set `CREDIFY_TEST_REDIS_URL`, then run `uv run pytest -m integration`.
Keep credentials in environment variables, not shell command arguments.

Stop the API with Ctrl+C. Stop these supporting services with:

```sh
docker compose stop
```

`docker compose down` removes this project's containers/network while preserving
its named PostgreSQL volume. Avoid `down -v` unless deliberately erasing Credify
development data. Never run cleanup against StreamForge or another project.

## Source map

- `app/main.py`: application factory, resource lifecycle, safe request logging.
- `app/core/`: validated settings, static public errors, JSON logs.
- `app/api/`: `/api/v1` router and health probes.
- `app/database/`: SQLAlchemy base, explicit session boundaries, outbox/inbox models.
- `app/cache.py`: bounded Redis connection/read configuration, no retry loop.
- `migrations/`: Alembic baseline for event persistence, **no financial ledger**.
- `tests/`: HTTP/configuration tests and real PostgreSQL/Redis integration tests.
- `scripts/`: local config, isolated integration runner, Word requirements reader,
  and a loopback-only read-only unknown-transfer report.
- `uv.lock`: exact tested dependency resolution; use `uv sync --locked`.

The baseline tables reserve durable event intent and consumer deduplication.
They do not publish events or implement consumer side effects. A future publisher
must confirm delivery before marking publication; consumers must atomically
deduplicate with their actual side effects. Generic JSONB payloads are not an
automatic PII filter. Future services must use explicit safe event schemas.

Read original requirements without Office dependencies:

```sh
python3 scripts/read_requirements.py brief
python3 scripts/read_requirements.py prompt
```

See [architecture](docs/ARCHITECTURE.md), [security boundaries](docs/SECURITY.md)
and [validation evidence](docs/VALIDATION.md).
The implemented identity contract and its current limits are in
[AUTHENTICATION.md](docs/AUTHENTICATION.md).
For synthetic BVN/NIN collection, encrypted storage, reviewer setup, withdrawal,
retention and key rotation, read [KYC.md](docs/KYC.md). Collection defaults off;
`uv run python scripts/init_kyc_env.py --enable` explicitly prepares local demo
configuration. Do not use real identifiers.
For Stage 5A internal onboarding models and recovery, read
[account onboarding](docs/FINERACT_INTEGRATION.md#customer-and-account-mapping-stage-5a).
Its exact external-ID lookups pass against the pinned core; there is no
customer-facing account creation endpoint yet. The authenticated read-only
`GET /api/v1/accounts/me` view is documented in [ACCOUNTS.md](docs/ACCOUNTS.md).
For the
disabled-by-default demo policy, current `GET /api/v1/me/limits`, tier eligibility
and internal reservation contract, read
[TIERS_AND_LIMITS.md](docs/TIERS_AND_LIMITS.md). Reservation capacity is separate
from a Fineract balance; saved beneficiaries and transfer intents do not move
money unless local development execution is explicitly enabled with an approved
demo policy. Read [TRANSFERS.md](docs/TRANSFERS.md) for the API, local gate and
recovery behavior. For
beneficiary ownership/eligibility limits, read
[BENEFICIARIES.md](docs/BENEFICIARIES.md).

The local operations queue is `GET /api/v1/operations/transfers/cases` and
requires a separate operations principal with a recent login and active
`case_maker` or `case_checker` duty. To grant a duty to a pristine synthetic
development user, use
`uv run python scripts/set_operations_duty.py USER_UUID --grant-maker` (or
`--grant-checker`); use `--revoke` to remove it. This helper is
restricted to the dedicated loopback development database and revokes existing
sessions on changes. The queue cannot adjudicate a financial outcome. Read
[OPERATIONS_REVIEW.md](docs/OPERATIONS_REVIEW.md) before using it.

## Isolated Fineract demo

The exact image/source choice, accounting policy and recovery limits are in
[FINERACT_INTEGRATION.md](docs/FINERACT_INTEGRATION.md). This is a digest-pinned
official development snapshot, not the 1.16.1 release. It uses a separate
database/container/volume and locally generated TLS certificates. Only synthetic
demo money is used. It has no external banking or funding integration.

From `backend/`:

```sh
uv run python scripts/init_fineract_env.py
docker compose --env-file .env.fineract -f infrastructure/fineract/compose.yml up -d
uv run python scripts/check_fineract.py --wait 180
uv run python scripts/setup_fineract_demo.py --rotate-initial-password --seed-demo
uv run python scripts/test_fineract.py
```

First startup applies the core's migrations and can take a few minutes. API
port is loopback **58443**; the core database has no host port. No API credential
or TLS key is displayed. `.env.fineract` and `.local/fineract/` are ignored and
must be retained together. The init script never replaces existing material.
The demo setup command is restricted to the dedicated loopback URL/tenant. It
rotates the known installation password immediately, sets up NGN cash accounting,
creates two active savings accounts and creates a single synthetic opening ledger
fixture. It records each command before submission and stops on uncertain outcomes;
rerunning does not blindly repeat a deposit. The rotated local administrator is
for this isolated demo; deploy a least-privilege core service identity before
any nonlocal deployment. The application never falls back to bootstrap credentials.

Live core tests are opt-in, marked `fineract`, and separate from mocked adapter
tests. They create synthetic accounts/transfers and leave test references under
`.local/fineract/test-runs/`; do not run them against customer data. A deliberately
simulated lost response wraps a **real committed core transfer**; this is distinct
from an actual network fault. Recovery with no returned reference remains a later
workflow task. Core idempotency does not reject changed payloads: Credify must
enforce its own canonical-request fingerprint.

To stop only this stack, preserving its data:

```sh
docker compose --env-file .env.fineract -f infrastructure/fineract/compose.yml stop
```

