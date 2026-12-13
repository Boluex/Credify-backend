# Transfer intents, execution and history: Stages 6A–6C

Updated 7 December 2026. Stage 6A records durable intents; Stage 6B adds local synthetic execution and
same-key recovery. Fineract remains the sole source of balances and ledger
entries. Both the execution switch and demo policy are disabled by default; the
execution switch is accepted only in development and only for the loopback `default`
Core tenant.

## Routes

- `POST /api/v1/transfers` creates or replays an authenticated sender's intent.
- `GET /api/v1/transfers` returns a bounded, cursor-paged history for the sender.
- `GET /api/v1/transfers/{workflow_id}` reads only that sender's workflow.
- `POST /api/v1/transfers/{workflow_id}/reconcile` rechecks a previously saved
  Core receipt reference using read-only Core access.

The POST body contains `beneficiary_id` (the exact saved beneficiary UUID),
`amount` (a decimal string), and `currency` (`NGN`). The required
`Idempotency-Key` header is a UUID. Requests reject unknown fields. The intent response contains a workflow UUID, beneficiary UUID when still
present, canonical two-decimal amount, currency, state and creation time. It does
not return recipient user IDs, the idempotency hash, Core references or the Core
operation key. `execution_available` is false unless local execution and the
configured demo policy are both enabled.

New intents return HTTP 202. A byte-independent retry with the same sender,
key, beneficiary and canonical amount returns the same intent with HTTP 200.
Using that key for a different beneficiary or amount returns a safe conflict.
Keys are hashed and unique per sender, so different senders may use the same
UUID. Amounts are normalized through the shared NGN money parser before the
fingerprint is calculated. Thus equivalent valid decimal representations map
to one amount; invalid, nonpositive, excessive-scale and excessive-range values
are rejected.

Creation checks current sender eligibility, transfer cap, primary READY NGN
account and saved-beneficiary ownership, plus the recipient's current account
and eligibility. Unknown/unavailable recipients receive a generic not-found
response. Sender and recipient rows are locked in UUID order. Exact idempotent
replay is resolved before new-request policy and eligibility checks, allowing a
safe retry to retrieve its original workflow if policy or recipient state later
changes. A beneficiary deletion may null the workflow's FK; its UUID snapshot
remains part of the replay fingerprint.

## Persisted behavior and limits

Migrations `0008_transfer_intents` and `0009_transfer_sender_cleanup` add the
workflow model; `0010_transfer_execution` adds local dispatch/recovery fields;
`0011_transfer_receipt_recovery` stores unverified candidate receipt references
separately from verified receipts.
Each intent stores sender, beneficiary reference and recipient UUID snapshot,
canonical NGN amount, sender-scoped idempotency-key hash, canonical request
fingerprint, and a unique Core operation UUID. The transaction also writes an
allowlisted outbox event; that event intentionally omits recipient identity and
financial credentials.

Stage 6A initially used only the `CREATED` state and did not reserve capacity or
invoke Core. Stage 6B extends the state model as described below. When the demo
policy is disabled, a new request receives 503; this does not block reading or
replaying a previously created request.

## Stage 6B local execution

`POST /api/v1/transfers/{workflow_id}/execute` requires the sender's current
password again. The path binds reauthentication to the exact sender-owned
workflow; failed attempts use the authentication rate limiter. The endpoint is
not available unless `CREDIFY_TRANSFER_EXECUTION_ENABLED=true`, the demo limit
policy is explicitly configured, the app environment is `development`, and
Fineract settings point to HTTPS loopback with tenant `default`. Settings reject
the execution switch in production. The checked-in default is false.

Before any POST, the service locks sender and recipient in UUID order, rechecks
the authenticated session, active/locked status, beneficiary, current eligibility,
READY NGN mappings and policy limits. It reads both Core account records without
holding database locks, then rechecks the local authorization and mappings. One
transaction creates the sender's capacity reservation, freezes an exact Core
request snapshot and operation UUID, writes the `SUBMITTING` claim and safe
outbox event, and changes capacity to `UNKNOWN`. That transaction commits before
network submission. A bounded lease prevents overlapping requests while the Core
POST and receipt read are in flight.

The frozen snapshot includes Core tenant, account/client/office/product IDs,
account external IDs, exact amount/currency, Lagos transfer date, workflow UUID
and stable operation UUID. A retry must match the same snapshot fingerprint and
uses the same Core key and payload. A live pinned-Core test now simulates a
committed transfer whose response is lost, repeats the exact request/key, and
checks that the original detail ID is returned and balances do not move twice.
A changed payload with that key remains forbidden.

After submission, Credify reads the transfer by its returned detail ID and checks
that exactly one row matches sender, recipient, office, NGN amount, date, workflow
description and non-reversed status. Only then does one transaction store the
Core receipts, mark `SUCCEEDED`, commit capacity and write the safe event. A
typed definite Core rejection marks `REJECTED` and releases the `UNKNOWN`
reservation. Timeouts, malformed responses and mismatched receipts become
`OUTCOME_UNKNOWN`; capacity stays reserved. A retry after the lease expires
replays only the exact persisted request/key, allowing recovery from a crash
before the POST, a lost response, or a failed local commit after Core success.
A retry that cannot recover a matching receipt stays unknown; there is no new
operation key or blind resend.

## Stage 6C customer history

`GET /api/v1/transfers?limit=50&cursor=...` returns only the authenticated
sender's own workflows, newest first. `limit` is between 1 and 100. The opaque
cursor carries the last row's creation time and workflow UUID, giving stable
keyset pagination when multiple records share a timestamp. Invalid cursors are
rejected. Each item contains the workflow UUID, beneficiary UUID if it still
exists, canonical amount/currency, Credify workflow state, creation time and
completion time. It omits recipient user IDs, Core receipt/command IDs, Core
operation keys, idempotency data and internal error details. This is workflow
history, not a substitute for the Core's authoritative balance or ledger.

If a Core POST returns a receipt reference but Credify cannot read/verify its
detail, the candidate detail and command IDs are stored separately from verified
receipts. `POST /api/v1/transfers/{workflow_id}/reconcile` requires the sender's
password again and checks only that exact detail ID against the frozen transfer
snapshot. It never sends another Core command. An exact matching receipt marks
the workflow successful and commits its UNKNOWN capacity atomically; a mismatch
leaves both UNKNOWN. Core read failure returns a retryable error while preserving
UNKNOWN. A missing candidate returns 409; use the existing exact same-key replay
path when a response reference was never saved. This route is available only
through the same local execution gate and loopback Core adapter.
The transfer response sets `reconciliation_available` only when the sender's
workflow has a saved candidate reference; the reference itself stays private.

When Credify has no Core detail ID, the pinned Core API has no exact lookup by
operation key or description that can safely prove the transfer's result. Keep
the workflow and capacity `OUTCOME_UNKNOWN` until a same-key replay returns a
receipt that passes the existing exact verification. If that cannot happen, the
case needs a future authorized operations review process; never infer success
from amount/date or release reserved capacity based on a guess. The broad `admin`
role is not used for customer transfer reconciliation. The required identity,
evidence and dual-control design is in [OPERATIONS_REVIEW.md](OPERATIONS_REVIEW.md).

For local synthetic troubleshooting, run:

```sh
uv run python scripts/list_unknown_transfers.py --limit 50
```

This prints a read-only JSON queue of `OUTCOME_UNKNOWN` and expired
`SUBMITTING` workflows. It is restricted to the dedicated loopback development
database. Output is limited to workflow UUID, state, timestamps, lease expiry,
candidate-receipt availability, static error code and reservation state; it omits
amounts and customer IDs. It does not call Core, mutate a workflow or resolve an
outcome. A missing reservation appears as `MISSING` for diagnosis; never repair it
by guessing.

The existing `User.is_locked` field is rechecked synchronously for sender and
recipient. Stage 7A adds customer Emergency Lock activation and all-session
revocation. A dispatch holds both user row locks while the Core submission and
receipt read are in flight. Activation waits for a submission that already holds
those locks; if activation commits first, a claimed dispatch cannot submit to
Core. A claim stopped after its commit remains `OUTCOME_UNKNOWN` with capacity
held, because an earlier same-key attempt could already have reached Core.
Settlement of a Core call begun before activation can be recorded after the lock;
that only records the authoritative outcome and does not authorize a new call.
The local path still needs broader Shield rules and risk challenges. Do not use
it for customer funds or deploy it as a production money-movement service.

Stage 7B adds owner-scoped persisted Shield selections. Until the corresponding
rule and trusted verifier exist, any enabled selection returns
`shield_verification_unavailable` before a Core dispatch. This also applies to
same-key execution recovery; read-only receipt reconciliation remains separate.
These selections are disabled by default and do not imply a working risk control.
The sender can issue a transfer-bound Shield challenge and confirm the exact
beneficiary/amount/currency. Those actions persist a safe decision and are
single use, but `authorization_complete` remains false and execution stays
blocked until independent verification and authorization integration exist.
