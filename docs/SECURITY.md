# Current security boundaries and next requirements

This is a local learning/portfolio backend. Registration/login/profile/logout
and a separately tested core adapter exist. Encrypted self-declared synthetic
KYC/review owner-scoped account/beneficiary references and local-only transfer intent/execute
endpoints also exist. Execution is default-off and limited to loopback synthetic
Fineract in development; broader Shield rules and independently verified lock
recovery remain pending.
See TRANSFERS.md.
Do not expose it as a
financial service or collect real identifiers/biometrics during development.

## Implemented

- Missing database/cache configuration fails validation. No shared-database
  fallback. Secret settings do not expose their values in normal repr/JSON.
- Generated local `.env` has mode 0600 and is ignored. Example values are not
  deployment credentials. PostgreSQL and Redis bind loopback on separate ports.
- Request IDs are generated server-side. JSON access logs use route templates,
  status, method and duration, omitting body, query, headers, and exception text.
- Unexpected exceptions return a generic error and log only the exception class.
  Validation errors omit submitted input/context. HTTP exception details are
  deliberately not echoed. ApplicationError messages must be static/public-safe.
- Responses carry request IDs, no-store and nosniff headers. CORS defaults deny
  browser origins and only accepts explicit configured HTTP(S) origins.
- SQLAlchemy disables parameter display. Do not enable SQL echo or raw upstream
  exception logging. Start uvicorn with `--no-access-log` to avoid its separate
  request URL/query logging.
- Migration-aware readiness fails closed on database/Redis errors. Liveness does
  not depend on the database/cache. Redis reconnect operations have no retry loop.

These controls are not a general automatic redaction system. Future developers
must preserve safe logging and event schemas. Dependency libraries, reverse
proxies and deployment log configuration need separate review before exposure.

## Required before customer workflows

Identity Stages 3A/3B provide Argon2id hashing, generic login failures, durable
opaque access/refresh sessions, rotation/reuse revocation, device ownership and
Redis-backed abuse controls; see AUTHENTICATION.md. Stage 7A adds durable
customer Emergency Lock activation and all-session revocation. Safe unlock
remains blocked pending an independently verified recovery process. Never treat a Flutter boolean or local
preferences as authorization.

KYC Stage 4A implements explicit demo consent, shape validation, encrypted identity
envelopes, masked owner views, fresh-login/assigned-reviewer access, role/session
rechecks, durable audit/outbox, withdrawal, retention purge and key rotation.
See KYC.md for exact scope and operational limits. Last-four digits and workflow
metadata are deliberately outside the encrypted envelope; registration profile
fields remain separate. Log neither BVN/NIN nor full date of birth. Demo approval
never means official government verification. Configured demo eligibility can
use current approved evidence; see TIERS_AND_LIMITS.md. Before
any real-data use, approve privacy/retention, key management and backup/recovery
policies; current defaults and consent are explicitly for synthetic demo data.

Stage 4B adds disabled-by-default configured demo tier rules, audited current
eligibility, exact Decimal caps and PostgreSQL-serialized capacity reservations.
Stored/displayed tiers never authorize financial execution. Dispatch rechecks
current evidence/account/caps; UNKNOWN capacity survives midnight and cannot be
released or dispatched again through this module. Stage 6B local execution rechecks current rules and reserves sender capacity.
Execution stays disabled by default; there is no approved numerical demo policy. All later workers must use one policy;
the local configuration design does not coordinate a production policy rollout.

Local synthetic execution uses sender-scoped canonical idempotency, an immutable
Core request snapshot/key, atomic capacity/workflow/outbox transitions, single
dispatch leases, and exact receipt checks. Ambiguous outcomes retain capacity.
Recovery either replays the exact saved key/payload or re-reads a previously saved
candidate detail without another Core POST. Outcomes with no saved receipt remain
unknown; a restricted operations review policy is not implemented. Broader
production Shield controls remain pending.
No retries may produce a second financial transfer.

Shield: emergency restrictions are synchronous and durable independently of
Kafka/Redis. Night Guard uses a configured timezone, including crossing midnight.
Fresh challenges bind user, transfer, recipient, amount, currency and expiry;
consume atomically and reject replay. No fail-open when assessment is unavailable.

Liveness: review repository and weights licences separately, provenance and
dependencies before downloading or integrating models. Validate actual media
content, size and format, with bounded inference. Define minimal retention.
Anti-spoofing is not face matching and does not establish account-holder identity.

Operations: TLS and least-privilege credentials outside loopback development,
secret management, backups/recovery, rate limiting, safe proxy configuration,
and reviewed dependency/container versions. Production mode merely hides docs;
it does not supply these missing controls.

