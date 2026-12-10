# Synthetic demo tiers and limit reservations

Stage 4B implements configurable Tier 1/2/3 eligibility, a current owner view,
and PostgreSQL reservations for future outgoing transfer workflows. Everything
is scoped to synthetic demo data and NGN demo amounts. No financial transfer
endpoint or extra account/balance ledger is created by this module.

## Configuration and eligibility

The supplied requirements approve no numerical caps or tier prerequisites. The
application therefore defaults to:

```dotenv
CREDIFY_DEMO_TIER_POLICY={"enabled":false}
```

This pass leaves the private local configuration at that default. Do not copy
the arithmetic fixtures in tests into a product policy. No value in this module
represents a legal or regulatory limit.

To configure a future demo policy, provide one JSON object in that environment
variable. `app/core/tier_policy.py` is the exact validated schema:

| Field | Contract |
| --- | --- |
| `enabled` | Explicit JSON boolean; false by default |
| `version` | Operator label, 1–64 ASCII letters/digits/dot/underscore/hyphen |
| `currency` | NGN only |
| `timezone` | Africa/Lagos only; fixed to prevent a configuration change resetting usage |
| `rules` | Exactly three rules in tier order 1, 2, 3 when enabled |
| Rule `tier` | Strict integer 1, 2 or 3 |
| Rule `approved_kinds` | Explicit nonempty, unique array containing bvn, nin or both |
| Rule `require_contact_verified` | Explicit JSON boolean; no implicit choice |
| Rule `per_transfer_ngn` | Positive decimal **string**, at most 16 integer digits and 2 fractional digits |
| Rule `daily_ngn` | Positive decimal string at least as large as its per-transfer cap |

Higher tiers must retain lower-tier evidence/contact requirements and cannot
lower either cap. Invalid, incomplete or unknown fields fail startup validation;
there is no fallback to permissive values. Policies are immutable Pydantic
objects. A SHA-256 digest of the validated policy accompanies tier audits and
reservations, so changing caps under the same operator label remains detectable.

With no enabled policy or with unmet prerequisites the current tier is 0.
Otherwise the highest satisfied rule wins. An evidence kind counts only while
its submission is `APPROVED_BY_ADMIN_FOR_DEMO`, retained and unexpired. Pending,
under-review, rejected, withdrawn, purged and expired submissions do not count.
Expiry is checked at decision time, independently of the maintenance job.

Tier evaluation uses approval/retention metadata. It does not decrypt KYC on
every request, contact a government service, or claim that an identifier/name
belongs to the customer. KYC review never marks contact ownership verified.
The contact-verification workflow is still absent, so rules requiring it cannot
be reached by ordinary customers. There is no client tier assignment, admin
tier override endpoint, or automatic promotion on registration.

`User.tier` is an audited **projection**. Login, refresh, `/me`, `/me/limits`, new
reservations and dispatch checks recalculate eligibility while holding the user
lock. Tier changes and their audit/outbox intent commit together. Login/refresh
perform this inside the credential transaction, including rollback on audit
failure. A stored tier can lag between requests; financial authorization must
always use `current_rule` through the reservation/dispatch service, never a
previous profile response or a plain `User.tier` read.

## API

Authenticated `GET /api/v1/me/limits` returns only the owner's current policy
label/digest, tier, Lagos day, NGN caps, used capacity and remaining capacity.
All money fields serialize as strings. Ineligible/disabled caps are null and
remaining capacity is `"0.00"`; existing reservations still count as used.

`scope` is `SYNTHETIC_DEMO`, `officially_verified` is false and
`transfers_available` is false. These describe the current implementation;
successful tier evaluation does not supply the missing transfer/Shield workflow.
The service rechecks the live session/device/account under locks. It accepts
neither another user's ID nor a customer-supplied policy. There are no HTTP
reservation, dispatch, settlement or release operations.

## Capacity and day boundaries

The day changes at **00:00 Africa/Lagos**, currently 23:00 UTC on the preceding
UTC date. The helper requires aware timestamps and normalizes them to that
timezone. Amounts use Python Decimal and PostgreSQL NUMERIC(18,2), never float.
Fractions smaller than a kobo are rejected rather than rounded. Exact caps are
inclusive. Remaining capacity is clamped to zero after a policy/tier downgrade.

For the requested day, usage is the sum of each non-released reservation when
**any** of these holds:

- It was reserved on that day.
- It is still RESERVED or UNKNOWN, regardless of its original day.
- It was committed on that day.

A row is counted once per day by one SQL OR expression. Unresolved work carries
forward indefinitely; midnight, expiry, policy replacement, demotion and a user
lock do not release it. A late success counts on its original reservation day
and on its resolution day, a deliberately conservative cross-day rule. A success
fully reserved/resolved on an earlier day does not consume today's capacity.
Usage is shared across tiers and policy versions, so changing a version or
upgrading/downgrading cannot reset the allowance.

## Internal reservation state machine

| From | Operation | To | Checks |
| --- | --- | --- | --- |
| Absent | `reserve_capacity` | RESERVED | Exact NGN, current evidence/account/policy, per-transfer and daily caps |
| RESERVED | `begin_dispatch` | UNKNOWN | Recheck current account/evidence/policy/caps; persist before any future core call |
| RESERVED | `release_capacity` | RELEASED | Only safe pre-dispatch cancellation |
| UNKNOWN | `commit_capacity` | COMMITTED | Future trusted workflow must establish exact authoritative core success |

Repeating the same reservation UUID/owner/normalized amount/currency returns
its existing row without reserving again, including terminal rows. A changed
owner/amount/currency conflicts. A reservation UUID is a trusted server workflow
ID, **not** a complete sender-scoped HTTP idempotency implementation: recipient,
accounts, currency and amount still need the transfer's canonical fingerprint.
Repeating COMMITTED settlement or RELEASED cancellation is an event-free no-op.
Terminal rows cannot dispatch again. UNKNOWN cannot dispatch or release. This
stage intentionally has no UNKNOWN-to-RELEASED path; add one only with the later
workflow's proven rejection/reconciliation contract and tests.

These are internal primitives in `app/modules/tiers/reservations.py`. Every
mutation requires an explicit caller transaction, locks/reloads the user before
reservation/evidence access, and writes safe outbox intent in that transaction.
Concurrent requests for one user serialize even when no reservation exists yet.
The primitive does not commit, create a core account or call Fineract. The
design uses PostgreSQL's default READ COMMITTED isolation; changes to isolation
or lock order require review. See [PostgreSQL 17 row-lock semantics](https://www.postgresql.org/docs/17/explicit-locking.html).

## Required later transfer integration

The future transfer service must authenticate and recheck sender/recipient,
owned account mappings, canonical idempotency and synchronous Shield/challenges.
Lock every involved user in UUID order before calling these primitives; KYC
review already follows that order. Save transfer creation plus its reservation
and events in one transaction. Persist the dispatch state plus UNKNOWN capacity
before making a single Fineract submission outside that transaction. A process
crash before the call is also conservative UNKNOWN; it never licenses a retry.

An identical reservation response does **not** authorize another dispatch.
Recheck eligible RESERVED work using `begin_dispatch` immediately before the
durable dispatch boundary. Session/Shield restrictions need the future transfer
service's own final check too. Record exact core references and verify core
outcomes before internal settlement. Reconciliation may record an already
executed success even after KYC expiry/account lock or policy disable; those
restrictions must prevent new work rather than hide a historical outcome.

No scheduler expires reservations. No real financial workflow has been wired to
this module, and core no-reference recovery remains unresolved as documented in
FINERACT_INTEGRATION.md. This pass tests persistence/eligibility with synthetic
fixtures, not live core orchestration.

## Local operation and checks

Apply migration `0005_demo_limits` with `uv run alembic upgrade head`. It creates
`limit_reservations` and `tier_assignment_audit`; readiness requires this head.
Run the normal README lint, unit and integration commands. PostgreSQL checks
cover concurrent distinct/identical reservations, atomic tier/credential/event
rollback, stale loaded users, ownership, exact caps, day carry-forward,
demotion, reauthorization and the full synthetic KYC review-to-tier path.

Keep the policy disabled until the demo policy choices are supplied. Stop all
local API/workflow processes before changing policy configuration and restart
them together with the same policy. Do not run old and new policy workers
concurrently. This local environment-variable design does not provide a
coordinated production policy rollout; a future shared version/activation scheme
is needed before multiple independently configured workers are deployed.
