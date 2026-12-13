# Transfer operations review policy

Updated 12 December 2026. This policy defines the controls required before a
no-reference transfer can be adjudicated. It does not authorize a transfer state
change or release reserved capacity. The backend now has a local operations
identity and minimal case queue, but no adjudication endpoint or independent
negative evidence source.

## Current boundary

A `SUBMITTING` lease that expires or an `OUTCOME_UNKNOWN` workflow is a case to
investigate. Its `UNKNOWN` capacity remains held. The existing local diagnostic
report may identify the workflow, and the sender may retry the exact frozen Core
request and operation key or verify a saved candidate detail ID. Only the exact
receipt check in the existing transfer service may mark success. Neither a
timeout nor a missing search result proves failure. A broad `admin` role, KYC
reviewer, customer, or local diagnostic operator has no financial adjudication
permission.

## Required identity and separation

The implemented foundation adds a distinct `operations` user role and one
revocable `case_maker` or `case_checker` duty per principal. The local
`scripts/set_operations_duty.py` helper converts only an active, unlocked
customer with no KYC, beneficiary, Core onboarding/mapping or transfer activity.
It rejects the demo `admin` role. Grant changes are audited, emit a safe outbox
event and revoke existing sessions. Revocation leaves the principal in the
`operations` role, so it cannot silently return to customer activity. The demo
admin helper cannot convert an operations principal. Current grants do not
authorize financial decisions.

The local `GET /api/v1/operations/transfers/cases` route requires an active duty,
an unlocked operations principal and a session created within 15 minutes. It
checks the grant again under a database lock, returns only bounded diagnostic
fields and records a durable access audit. It is restricted to the dedicated
loopback development/test database. It does not read Core or mutate a transfer
or reservation.

Before decisions exist, require an additional independent factor. The maker
and checker must be different principals; neither may
act on a transfer they own or received. A checker cannot alter the maker's
evidence or decision proposal. Grants must be checked again inside the decision
transaction, with ordered locks on affected users and the workflow. The current
local grants and recent login are not a substitute for this future decision
control or a production operator identity.

## Evidence and decisions

An admissible positive result requires an authoritative Fineract transfer detail
that matches the frozen sender and recipient Core account/client/office IDs,
amount, NGN currency, transfer date, workflow description and non-reversed
status. A saved candidate detail or exact same-key replay can supply that detail;
the existing verifier is the decision path. Screenshots, balance differences,
amount/date searches, customer reports and operator assertions are leads only.
They cannot commit capacity or mark success.

There is currently **no admissible negative evidence source** for a no-reference
case. A future negative proof must be tied to the exact Core operation key and
frozen request, cover the complete submission window, establish that Core will
not later execute or replay it, and be obtained through a supported Core API or
independently verifiable reconciliation export. Its scope, completeness and
finality must be proven against the pinned Core runtime before use. A missing
detail search, a single account balance, or a lack of a callback is insufficient.
Until that proof exists, no maker/checker pair can mark `REJECTED`, release
capacity, clear the case or authorize a new transfer on the same operation key.

Case review may record `OPEN`, `EVIDENCE_REQUESTED` and `BLOCKED` status without
changing transfer or reservation state. If authoritative evidence is unavailable,
escalate the case and keep it blocked. Do not introduce a manual override that
converts uncertainty into a final financial result.

## Durable record and atomicity required for future implementation

Each case needs a stable workflow ID, immutable evidence entries with source,
collection time, Core tenant, exact operation-key linkage, content digest and
restricted evidence location. Keep raw financial or personal data out of logs,
outbox payloads and customer responses. Record who opened a case, every evidence
read, maker proposal, checker decision, grant change and state transition with
timestamps and reasons. Reject duplicate or stale decisions using workflow and
case revisions. The final decision, transfer state, capacity state, audit entry
and safe outbox event must commit atomically. Never make a Core financial POST
from an operations decision transaction. Store evidence with retention and
access controls appropriate to its sensitivity, and preserve an immutable audit
trail for later review.

Implementation gates: prove the evidence source on synthetic ambiguous cases;
test cross-user access, grant revocation, self-approval, stale revisions,
concurrent reviewers, rollback on audit failure, and unchanged workflow/capacity
when evidence is absent or mismatched. Verify PostgreSQL migration and the live
Core contract. The policy alone does not satisfy those gates.
