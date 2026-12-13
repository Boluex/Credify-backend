# Shield configuration and current rule boundary

Stage 7B stores customer-owned selections. `GET /api/v1/me/shield` returns the
current values. `PUT /api/v1/me/shield` requires the current password and a full
set of six Boolean selections. Missing flags are rejected. Changes and a safe
outbox event commit together. Defaults remain off. Emergency Lock is separate
and cannot be disabled through this route.

Night Guard configuration uses `night_start_local` and `night_end_local` as
`HH:MM` strings in Africa/Lagos. Distinct times are required when enabled.
The start is inclusive and end exclusive; `22:00` to `06:00` crosses midnight.
Large Transaction Shield uses `large_threshold_ngn`, an exact positive NGN
decimal string, when enabled. The threshold is inclusive. No threshold or
protected hours were chosen by the application or enabled by default.

The pure rule evaluator returns explainable `TRIGGERED`, `CLEAR`, `UNCONFIGURED`
or `UNAVAILABLE` signals. It handles Lagos midnight and exact Decimal
comparisons. Double Check, Location Guard, Scam Alert and adaptive rules
remain unavailable. All enabled selections still block local Core dispatch with
`shield_verification_unavailable`, including when Night Guard or the large
threshold would currently evaluate clear. That conservative gate stays until
trusted verification and authorization integration are implemented and tested.
There is no client-supplied `is_live` or location value that can release a
transfer.

An authenticated sender can `POST /api/v1/transfers/{workflow_id}/shield/challenges`
with their current password when a Shield selection is enabled and the intent is
still `CREATED`. This persists the exact owner, workflow, recipient, beneficiary,
amount, NGN currency, transfer fingerprint, settings revision/digest, rule signals,
decision and five-minute expiry. The public response omits recipient IDs and
amounts and always says `authorization_complete=false`. A reissue invalidates an
older pending challenge. `POST .../challenges/{challenge_id}/confirm` requires
the same password and explicit beneficiary UUID, amount and NGN currency.
Confirmation is single use under database locks. Expired challenges and changed
transfer/settings details are rejected and marked accordingly. Confirmation is
only a record that the sender repeated the details; it is not an independent
identity factor, risk clearance or permission to submit to Core.

Migration head is `0016_shield_settings_revision`. Settings revision increments
on every update, including an identical replacement, so stale challenges cannot
survive a settings write with the same timestamp. Earlier settings rows with
enabled flags but missing configuration remain blocked; migrations do not invent
hours or thresholds. Persisted challenges do not change transfer or reservation
state. A trusted verifier, remaining rules and authorization integration are
pending.
