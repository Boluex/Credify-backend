# Self-declared demo KYC

Stage 4A provides encrypted BVN/NIN submission, masked owner views, withdrawal,
protected review, audit history, retention cleanup and key rotation. This is a
**synthetic-data portfolio workflow**. It performs no government/provider lookup,
face matching, liveness or official identity verification. Demo approval does
not change `contact_verified`. Tier evaluation is handled separately by the
disabled-by-default policy in [TIERS_AND_LIMITS.md](TIERS_AND_LIMITS.md): when
configured, current demo approval can satisfy an explicit tier prerequisite.
Flutter is still unconnected.

## Enable the local workflow

Collection defaults off. From `backend/`, with the dedicated application
PostgreSQL/Redis stack available:

```sh
uv sync --locked
uv run alembic upgrade head
uv run python scripts/init_kyc_env.py --enable
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

The helper creates a Fernet key only when none exists, preserves existing keys,
updates the ignored `.env` and enforces mode 0600. It never displays keys. An
external process environment key configuration is left under operator control.
Restart the API to load changes. Enabling collection without keys fails startup
validation. A disabled deployment can still serve retained masked metadata and
process owner withdrawal. No decryption key is needed to remove retained data.

| Setting | Default / meaning |
| --- | --- |
| `CREDIFY_KYC_ENABLED` | false; explicitly enable synthetic collection |
| `CREDIFY_KYC_ENCRYPTION_KEYS` | JSON array of private Fernet keys; primary first |
| `CREDIFY_KYC_RETENTION_DAYS` | 7; configurable 1–30 for this demo |
| `CREDIFY_KYC_SUBMISSION_ATTEMPTS_PER_HOUR` | 5 per authenticated customer |
| `CREDIFY_KYC_ADMIN_RECENT_MINUTES` | 15; password login freshness, configurable 1–15 |

The seven-day default is an engineering choice for synthetic records, not a
statement of a legal retention obligation. Each submission stores its own
consent timestamp and expiry; changing the default does not extend existing
records. Consent version is `demo-self-declared-v1`. Change the version when
changing the collection purpose/notice. The API records acknowledgements; it
cannot prove that a client actually supplied synthetic rather than real numbers.
Do not use this workflow to collect real identifiers.

## Owner API

All paths below are under `/api/v1`. Owner routes require a bearer session;
`GET /kyc/policy` is public and contains only configuration/notice metadata.

| Method and path | Behavior |
| --- | --- |
| GET `/kyc/policy` | Enabled state, consent version, retention and accurate demo scope |
| POST `/kyc/submissions` | Collect a new encrypted submission; 201 |
| GET `/kyc/submissions` | Own latest records; default limit 50, maximum 100 |
| GET `/kyc/submissions/{id}` | Own masked metadata; another owner's ID returns 404 |
| POST `/kyc/submissions/{id}/withdraw` | Check expected revision, clear ciphertext/last four digits and retain an audit |

Submission JSON fields: `kind` (`bvn`/`nin`), `identifier`, `legal_name`,
`date_of_birth` (ISO date), `consent=true`, `demo_data_only=true`, and
`consent_version`. Both acknowledgements are strict booleans, not strings or
numbers. Identifier validation checks eleven ASCII digits and rejects repeated-
only digits; this is input validation, not authoritative verification. Dates
must be valid calendar dates from 1900 through today in Africa/Lagos.

Responses contain a masked identifier such as `*******8901`, workflow state,
revision, timestamps, retention state and `officially_verified=false`. They do
not contain the full identifier, legal name, DOB or ciphertext. `data_state`
means AVAILABLE, EXPIRED or PURGED according to retention/storage; it does not
certify decryption-key availability or identity correctness. Expired data is
hidden immediately even if the cleanup job has not run yet.

There is at most one active submission per owner/kind, enforced by a PostgreSQL
partial unique index as well as transaction locks. Rejected/withdrawn/expired
history is retained as metadata, and a fresh submission gets a fresh ID.
Resubmission purges an expired active predecessor before creating the new row.
Existing data cannot be edited in place: withdraw and submit again.

## Review API and operator access

Administrators are never granted by customer registration. For a synthetic local
reviewer, register a separate demo account, obtain its UUID from its own profile,
then use the operator-only command:

```sh
uv run python scripts/set_demo_admin.py CUSTOMER_UUID --grant
# To remove the role later:
uv run python scripts/set_demo_admin.py CUSTOMER_UUID --revoke
```

The helper supports only the dedicated local development/test application
database. It commits a durable security audit and safe outbox event and revokes
existing sessions when changing the role. Sign in again after a change. It is
not a production administrator-provisioning workflow and is not an HTTP API.
Possessing server/database operator access is its trust boundary.

| Method and path | Behavior |
| --- | --- |
| GET `/admin/kyc/submissions` | Masked queue; filter by supported status, capped limit |
| POST `/admin/kyc/submissions/{id}/start-review` | Claim a submission with `expected_revision` |
| POST `/admin/kyc/submissions/{id}/sensitive` | Assigned reviewer only; audited access to one retained record |
| POST `/admin/kyc/submissions/{id}/review` | `expected_revision`, demo decision and controlled reason code |

An administrator cannot review their own submission. Full-data access and review
mutations require a password login within the freshness window; refreshing an
old session does not satisfy this. Full-data access requires the current claim,
returns `Cache-Control: no-store`, and is released only after its audit/outbox
transaction commits. The current session, device eligibility, active/lock state
and role are rechecked under database locks. A role/session change between
initial authentication and the actual operation cannot bypass the check.

| Current state | Allowed next state |
| --- | --- |
| SUBMITTED | UNDER_REVIEW, WITHDRAWN, EXPIRED |
| UNDER_REVIEW | APPROVED_BY_ADMIN_FOR_DEMO, REJECTED, WITHDRAWN, EXPIRED |
| APPROVED_BY_ADMIN_FOR_DEMO | WITHDRAWN, EXPIRED |
| REJECTED | WITHDRAWN; a new submission may be created |
| WITHDRAWN / EXPIRED | Terminal history; submit a new record |

Claiming increments the revision. Demo approval requires an audited sensitive
read by that reviewer at the current revision. Allowed reason codes are
`demo_review_completed` for approval, or `incomplete_information` /
`inconsistent_information` for rejection. Free-text reasons and an official
VERIFIED decision are not accepted. Stale revisions or a competing claim return
409. A missing assigned reviewer can be replaced by a new claim; general staff
reassignment/lease management remains a support enhancement.

All mutations, audits and outbox intents commit together. Users are locked in
UUID order before sessions/submissions to avoid opposite reviewer/customer
deadlocks. Already-loaded ORM objects are refreshed under their locks to avoid
stale authorization attributes. No Redis lock or Kafka consumer authorizes a
review. Redis only limits collection attempts; its failure rejects collection.

## Protected storage and maintenance

The full identifier, legal name and DOB are encrypted as one versioned envelope.
The envelope binds submission UUID, owner UUID and kind; ciphertext copied to
another record fails context validation. Only the identifier's last four digits
and workflow/audit metadata are stored outside this envelope. These are not
anonymous records. Existing registration profile/contact fields are separate
and are not covered by this KYC encryption layer.

Fernet supplies authenticated encryption, and MultiFernet permits reading old
keys while encrypting with the primary key. Its ciphertext format includes a
visible creation timestamp. See the [cryptography documentation](https://cryptography.io/en/latest/fernet/).
This is application encryption, not full-disk encryption or a production KMS.
Generic logs/events are not an automatic redaction system: KYC events deliberately
contain only internal IDs, kind, status and revision. Durable KYC audits contain
action/reviewer/revision/state metadata, never sensitive identity content.

```sh
uv run python scripts/maintain_kyc.py purge-expired --batch-size 100
```

Run cleanup periodically as an operator; no scheduler was created. Expired
records cannot be revealed while cleanup is delayed. Cleanup clears live
ciphertext and last-four fields, updates active workflows to EXPIRED and writes
audit/event metadata atomically. It is bounded, idempotent and skips rows another
worker has locked. Withdrawal clears retained data immediately and works while
collection/keys are disabled. Failed audit writes roll back state and erasure
together; clients must handle/retry the failed operation. Database backups/WAL
and historical copies have separate retention needs; this does not claim secure
erasure of every copy.

For this **single local API**, stop the API process while leaving PostgreSQL
running, then prepare and apply rotation:

```sh
uv run python scripts/init_kyc_env.py --rotate-primary
uv run python scripts/maintain_kyc.py purge-expired
uv run python scripts/maintain_kyc.py rotate-keys --batch-size 100
# Restart the API to load the retained keyring.
```

The helper prepends a new key and retains old keys; it never retires keys for
you. Rotation validates record context and rewrites only old-key retained data.
It uses UUID cursor batches so rows expiring during a scan do not shift offsets.
Business revisions/expiry are not extended. Re-running already-primary rows
does not rewrite them or create duplicate rotation audits. Losing all applicable
keys makes data unavailable. Wrong keys/corruption fail closed with a static 503.
Before any future multi-process rollout, stage decryption-key availability across
all readers before switching writers. Retire old keys only after reviewing live
records and backup/recovery requirements; the local helper is not that rollout.

## What remains

Stage 4B implements configurable demo tier/limit policy, with withdrawal,
rejection and evidence expiry rechecked at tier/reservation/dispatch decisions.
No numerical policy is approved, so it remains disabled locally. This never
means official BVN/NIN or phone verification. Application/core account mapping, customer transfers, Shield,
liveness, Kafka workers and Flutter wiring remain later stages.
