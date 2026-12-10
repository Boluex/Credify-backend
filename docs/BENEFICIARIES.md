# Internal beneficiaries

Stage 5C stores owner-scoped references to eligible Credify users. There is no
contact search, recipient directory, external bank destination or transfer
execution route.

## API

- `POST /api/v1/beneficiaries` accepts exactly `recipient_user_id` (a Credify
  user UUID already known to the caller). Extra fields such as contact/email are
  rejected. A new reference returns 201; repeating the same request returns the
  existing reference with 200.
- `GET /api/v1/beneficiaries?limit=50` lists only the authenticated owner's saved
  references. `limit` is bounded from 1 to 100.
- `DELETE /api/v1/beneficiaries/{beneficiary_id}` removes only the authenticated
  owner's reference. A reference belonging to another owner appears not found.

Responses contain only the beneficiary UUID, recipient UUID and creation time.
They do not contain the recipient's name/contact or any Fineract identifiers.
Outbox events contain only the beneficiary UUID, not the recipient UUID or PII.

## Eligibility and safety

Adding a beneficiary requires the demo policy to be enabled and both the owner
and recipient to meet current policy eligibility. The owner must be a customer
with a ready NGN primary account. The recipient must be a distinct active,
unlocked customer with current eligibility and a ready NGN primary account.
Onboarding must be `READY`; a pending savings application is not an eligible
recipient. Missing, self, locked, inactive, ineligible, unmapped and not-ready
recipients share the same `beneficiary_unavailable` 404 response. A locally
disabled demo policy rejects creation with 503; no defaults were enabled.

The create operation locks owner and recipient in UUID order, rechecks the
caller's session, and commits the row with a safe outbox event. Database
constraints enforce uniqueness and reject self-beneficiaries. Duplicate requests
are serialized by the owner lock and return the existing row. Listing and delete
are owner-scoped; delete remains available if a recipient later becomes
ineligible.

A saved beneficiary is only a reference. Any future transfer must recheck
beneficiary ownership, recipient active/locked state, current policy eligibility,
ready account mapping, currency and self-transfer rules at submission time.
This stage does not authorize transfers and does not prove that the recipient
remains eligible after the reference was saved.
