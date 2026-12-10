# Owned account and wallet view

Stage 5B exposes one read-only endpoint:

```http
GET /api/v1/accounts/me
Authorization: Bearer <access token>
```

The route has no user or Fineract ID parameter. It looks up the signed-in user's
`primary_wallet` mapping in Credify PostgreSQL, then fetches that mapped account
through the request-scoped Fineract adapter. It verifies the core account ID,
client ID, product ID, external ID and currency against the saved mapping before
returning anything. It does not search the customer directory or use a local
balance cache.

Successful response:

```json
{
  "purpose": "primary_wallet",
  "is_active": true,
  "currency": "NGN",
  "balance": "1234.50"
}
```

`balance` is serialized as a decimal string with the precision reported by the
core. An invalid precision, malformed response, owner/product mismatch, missing
core account or unavailable core returns a static `account_unavailable` 503.
An authenticated user without a Credify mapping receives `account_not_found` 404.
The endpoint never substitutes zero for a missing or failed read. Standard auth
failure returns 401.

Fineract credentials and TLS settings come from the backend-only
`.env.fineract`/environment configuration. The adapter is created and closed per
request. The local demo tier policy remains disabled; this read endpoint does not
create accounts or grant eligibility. No balance is stored in Credify.

The route integration tests use real PostgreSQL ownership mappings and a fake
Fineract adapter. Direct reads and external-ID lookup are also covered by the
separate opt-in live Fineract suite. The composed HTTP-to-live-core path has not
been exercised as one end-to-end test.
