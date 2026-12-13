# Customer authentication

Stages 3A/3B implement customer registration, password login, rotating refresh,
profile/logout, owned devices and session management. Flutter is not yet connected.
These customer credentials are separate
from the internal Fineract service/admin credential.

## API contract

All routes use `/api/v1`. Bodies are JSON; do not send passwords in URLs.

| Route | Request / result |
| --- | --- |
| POST `/auth/register` | `full_name`, `contact`, `password`; 201 safe user profile |
| POST `/auth/login` | `contact`, `password`, optional owned `device_id`; access/refresh pair, lifetimes, session ID and user |
| POST `/auth/refresh` | `refresh_token`; replacement access/refresh pair for the same session |
| GET `/me` | Bearer access token; current user's safe profile |
| POST `/auth/logout` | Bearer access token; 204, session durably revoked |
| GET `/auth/sessions` | Bearer token; owner's sessions, latest 50 by default, limit 1–100 |
| DELETE `/auth/sessions/{id}` | Bearer token; revoke an owned session, including refresh |
| POST/GET `/devices` | Register/list owned device records; label and platform, no granted trust |
| DELETE `/devices/{id}` | Revoke an owned device and all linked sessions |
| POST `/me/emergency-lock` | Bearer token plus current password; 204 after durable lock and revocation of every session |

Email addresses are normalized to ASCII email form/lowercase with deliverability
checks disabled. Nigerian phone input `08031234567` normalizes to
`+2348031234567`. Collection/shape validation does not verify phone ownership,
email delivery or legal identity. New users have `contact_verified=false`, role
`customer`, **tier 0** (onboarding). Registration cannot grant a tier or admin role.

Login/refresh and `/me` now recalculate the audited demo tier from the configured
current evidence policy; see [TIERS_AND_LIMITS.md](TIERS_AND_LIMITS.md). Login and
refresh keep tier/audit/event changes inside the credential transaction. The
policy defaults disabled; this does not verify contact ownership or legal identity.

Registration requires a 15–128 character password/passphrase. It is not trimmed
or subjected to arbitrary composition rules. Null characters are rejected.
The existing unconnected Flutter preview still says 8 characters; update that
when wiring the real client. Fineract's separate local administrator has a
different upstream password policy; do not apply it to customer passphrases.

Passwords use Argon2id via argon2-cffi defaults, with a four-operation per-process
concurrency bound and a dummy-hash verification path for unknown users. Verify
and rehash behavior follows the
[Argon2 library guidance](https://argon2-cffi.readthedocs.io/en/stable/howto.html).
Customer access tokens are 256-bit random opaque secrets, not JWTs. Only SHA-256
digests are stored in PostgreSQL; the raw value is returned once at login.
Default lifetime is 15 minutes, configurable between 1 and 60.

Every protected request checks the durable session, expiration, revocation,
active user and lock state. Redis eviction cannot resurrect/revoke a session or
authorize a request. Login failure is generic for unknown, incorrect, inactive
or locked credentials. Registration conflicts return a generic 409; this is not
a claim of registration-enumeration resistance.

## Abuse and event behavior

Registration/login use Redis atomic increment/expiry counters per immediate peer
and normalized contact. Defaults: 30 attempts per peer, 8 per contact, 60-second
fixed window, separately per action. Keys hash contact/peer values; those hashes
are pseudonymous counters, not cryptographic anonymization of email addresses.
No raw contact is placed in the key. Untrusted X-Forwarded-For headers do not
override the peer. Configure trusted proxies deliberately when deploying.
Redis failure rejects new registration/login with 503. Existing bearer sessions
can still be checked against PostgreSQL and logged out. These are initial abuse
controls, not a complete internet-facing denial-of-service defense.

User/session changes and safe identity outbox intents commit together. Events
contain contact kind or internal session IDs, not contacts, names, passwords,
access tokens or hashes. Application logging never records request bodies or
Authorization headers. Start uvicorn with `--no-access-log` as documented.

## Refresh and device policy

Refresh tokens are separate 256-bit opaque secrets whose digests are stored in
PostgreSQL. Default family lifetime is 7 days, configurable 1–30; refresh does
not extend that absolute expiry. Rotation replaces access and refresh tokens;
the previous access token stops working immediately. Consumed refresh digests
remain for reuse detection. One partial unique index permits only one current
refresh credential per session. User/session locks serialize rotation/revocation.

Replaying a consumed refresh token durably revokes that session before returning
401, and writes a safe security outbox event. Clients must serialize refresh
requests. If the refresh response is lost or concurrent refresh triggers replay,
require a new login; there is no replay grace period. Revocation affects that
session, not every independent login. Expired/revoked/restricted/unknown sessions
cannot refresh. Redis failure rejects refresh before consuming the token.
Event-write failure rolls the entire rotation back. A cleanup job for expired
sessions/retained digests remains a hardening task; do not remove replay records
while their session family can still be used.

Device records have server-generated IDs and an authenticated owner. Labels and
platform are self-declared, not hardware attestation or identity proof. New
devices are untrusted; clients cannot assign trust or an owner. A composite
database foreign key also prevents binding another user's device to a session.
Revocation blocks linked access/refresh and subsequent login using that device
ID. An unbound control session can still manage the account. Device labels are
omitted from events. Lock state is reloaded under the mutation lock so an account
locked between authentication and device creation cannot register a device.

Migration 0003 keeps older access-only sessions valid until their existing
expiry; those sessions have no refresh credential and require a new login for
refresh support. Current migration head is `0016_shield_settings_revision`.

Stage 6D adds a distinct `operations` role and separately audited maker/checker
duty grants for local synthetic case diagnostics. The broad `admin` role does not
grant case access. Grant changes revoke existing sessions; see
[OPERATIONS_REVIEW.md](OPERATIONS_REVIEW.md).

Emergency Lock activation is available to customers with a valid bearer session
and current password. The route uses the authentication attempt limiter. It sets
the durable `is_locked` restriction, revokes all access/refresh session families,
and writes a safe outbox event in one PostgreSQL transaction. A failed password
or failed transaction changes none of them. Further login, refresh and protected
requests are denied from PostgreSQL state even if Redis loses its keys or Kafka
is unavailable. All existing devices remain untrusted; none can unlock the user.

There is deliberately no customer unlock route. A locked customer cannot use an
old token or password alone to remove the restriction. Recovery requires a
separately designed, independently verified support process; contact possession
and legal identity verification are not implemented. Until that process exists,
the account stays locked. Password reset, contact verification/delivery and
production administrator onboarding remain unimplemented.
