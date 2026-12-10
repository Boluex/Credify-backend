# Fineract integration contract

Investigated 7 December 2026. Source findings below are distinct from live-test
evidence, which belongs in VALIDATION.md. Credify never writes Fineract tables.

## Version and runtime decision

Official stable documentation identifies release **1.16.1**, published
26 October 2026; local release tag resolves to
`c643dab306fe29798951591ce825fd5e5272923e`. The existing source checkout's HEAD
is an older development commit, so do not run it as if it were this release.
[Release](https://github.com/apache/fineract/releases/tag/1.16.1),
[release source](https://github.com/apache/fineract/tree/c643dab306fe29798951591ce825fd5e5272923e).

Registry inspection found no `apache/fineract:1.16.1`, `1.16.0`, `1.15.0`, or
image for the 1.16.1 release commit. Do not write those nonexistent tags into
Compose. The published recent artifacts are development commit images; old
release tags stop at 1.12.1. The release has no GitHub binary assets. A 1.16.1
source build needs Java 25; this host has Java 21 and effectively no Gradle
dependency cache, while upstream requests a 12 GiB Gradle heap by default.
Building that unchanged is unsuitable for the observed local resource budget.
[Image catalogue](https://hub.docker.com/r/apache/fineract/tags),
[release build](https://github.com/apache/fineract/blob/c643dab306fe29798951591ce825fd5e5272923e/fineract-provider/build.gradle).

For the isolated learning runtime, select the official **development snapshot**
at source commit `a75b3b7056c0b76077e69701711d1443d54d77e4`, pinned to image digest
`sha256:00b656e7abac40b2cf470fadc0c39664d8b9cb86bbe84bbd486347fa3612db3a`.
Registry reports approximately 298 MB compressed. This choice avoids a local
Java build and floating `latest`; it is **not** the 1.16.1 release. Record the
image's runtime build metadata and retest contracts before changing the digest.
[Pinned source](https://github.com/apache/fineract/tree/a75b3b7056c0b76077e69701711d1443d54d77e4),
[commit image metadata](https://hub.docker.com/v2/repositories/apache/fineract/tags/a75b3b7056c0b76077e69701711d1443d54d77e4).

The snapshot moves account transfers to `fineract-account-transfer/` and savings
to `fineract-savings/`. Inspect this exact source, not older paths, for adapters.
Core command processing has also changed since the release. API requests and
idempotency need live contract tests; source inspection alone does not prove
correct execution or recovery.

## Dedicated topology

- Independent Compose project `credify-fineract` and independent PostgreSQL
  container/volume. No connection to Credify's application database/container.
- Separate Fineract databases `fineract_tenants` (tenant metadata) and
  `fineract_default` (the configured financial tenant). Only setup/entrypoint
  creates these databases; application code accesses the supported REST API.
- Reuse cached PostgreSQL 17 Alpine as an explicitly tested local compatibility
  choice. Upstream Compose currently names 18.3; do not claim version parity.
  Actual migration/startup tests must establish that this runtime works on 17.
- Database has no host port. Fineract API binds **127.0.0.1:58443** only.
- Generated local TLS CA/server certificate/PKCS12, trusted explicitly by the
  adapter. Never use `verify=False` or the public embedded keystore.
- Local secrets in ignored `.env.fineract`, keys under ignored `.local/fineract`.
  Separate generated database, tenant-master, keystore and API passwords.
- Bound Java heap and container memory; no Kafka, debug agent, tracing exporter,
  UI or unrelated dependency. Local development only.

## API boundary

Base URL: `https://127.0.0.1:58443/fineract-provider/api/v1/`.
Tenant header: `Fineract-Platform-TenantId: default`. Basic authentication is
backend-to-core for the local demo, with a rotated/generated credential.
Customers never receive that credential. JSON content type is explicit.
Use verified TLS, explicit timeouts, response size limits and no transport retry.
[Snapshot properties](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-provider/src/main/resources/application.properties).

## Customer and account mapping: Stage 5A

`app/modules/accounts` stores tenant-scoped user/client and primary savings-account
references, immutable onboarding intent, operation keys and lifecycle state. It
does not expose an HTTP route. The service makes no financial balance writes.
After an ambiguous create it reads by the persisted external ID; a missing or
mismatched record goes to manual review and is never automatically recreated.
The local demo eligibility policy remains disabled.

The pinned runtime's exact client and savings external-ID lookups were verified
after synthetic creation with `scripts/test_fineract.py -k
real_customer_and_savings_lifecycle_through_adapter`. The live savings response
names its product field `savingsProductId`; the typed adapter accepts that field
and the `productId` shape used by existing adapter fixtures. See VALIDATION.md
for the complete live test result. This proves lookup and normal lifecycle
behavior for the pinned image, not every network timeout/crash timing. The
application's recovery rules still refuse a second POST when lookup misses.

| Operation | Supported path |
| --- | --- |
| List offices | GET `offices` |
| Enable currency | GET/PUT `currencies` |
| Accounting setup | `glaccounts`, `financialactivityaccounts` |
| Savings product | POST/GET `savingsproducts` |
| Create client | POST `clients` with office, active status, activation date and external ID |
| Read/recover client mapping | GET `clients/{id}` or `clients/external-id/{externalId}` |
| Create savings application | POST `savingsaccounts` with clientId, productId, submittedOnDate and externalId |
| Approve/activate | POST `savingsaccounts/{id}?command=approve`, then `?command=activate` |
| Read savings/balance | GET `savingsaccounts/{id}`; summary.accountBalance is core authority |
| Submit internal transfer | POST `accounttransfers` |
| Read transfer transactions for known detail | GET `accounttransfers?accountDetailId={detailId}` |
| Read an individual transaction | GET `accounttransfers/{transactionId}` |
| Read command audit | GET `audits/{commandId}` or bounded, authorized audit listing |

The pinned source commit provides GET `clients/external-id/{externalId}` and
GET `savingsaccounts/external-id/{externalId}` paths for exact external-ID
retrieval. The client route is visible in the pinned
[ClientsApiResource source](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-provider/src/main/java/org/apache/fineract/portfolio/client/api/ClientsApiResource.java).
The savings source is packaged in the pinned image but was not available in the
local older source checkout during Stage 5A; the adapter paths are covered by
mocked tests. A live lookup/create-timeout test against the pinned runtime is
still required before claiming that the running image has those same semantics.
After an uncertain create, the application only reads by its persisted external
ID and validates tenant context, office/client/product and returned ID. A
missing result does not authorize another create: it becomes manual review.

The transfer request includes from/to office, client and account IDs, both
account types **2** (savings), `transferAmount` as decimal string,
`transferDate`, `dateFormat`, `locale`, and a correlation description. No NIBSS,
NUBAN, external bank fields or external settlement is involved. Core rejects
cross-currency savings transfers. Credify must validate NGN before submission.
[Transfer API](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-account-transfer/src/main/java/org/apache/fineract/portfolio/account/api/AccountTransfersApiResource.java),
[request DTO](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-account-transfer/src/main/java/org/apache/fineract/portfolio/account/data/request/AccountTransferRequest.java).

**Do not confuse IDs:** POST resourceId is an account-transfer **detail ID**.
GET `accounttransfers/{id}` retrieves a transfer **transaction ID**. Use the
accountDetailId list filter for the former and validate the actual result set.
Do not assume both numeric IDs happen to match in an empty development database.
[Write service](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-provider/src/main/java/org/apache/fineract/portfolio/account/service/AccountTransfersWritePlatformServiceImpl.java),
[read service](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-account-transfer/src/main/java/org/apache/fineract/portfolio/account/service/AccountTransfersReadPlatformServiceImpl.java).

## Demo account and accounting policy

Tenant `default`, timezone `Africa/Lagos`, an explicitly chosen office, NGN with
two decimal places. Configure a named Credify demo savings product, zero nominal
interest, zero minimum opening balance, no overdraft, no fees/tax/lock-in that
could silently alter a transfer. Account lifecycle is submit → approve → activate.

Use cash-based Fineract accounting and explicit GL mappings for savings reference
(asset), savings control/transfers in suspense (liability), interest/writeoff
(expense), fee/penalty/overdraft income (income), and liability-transfer financial
activity where required. All financial entries remain in Fineract.
Use separate named GL accounts rather than implying accounting is disabled.
The runtime setup must discover/validate enum IDs and mandatory fields from
actual templates. Source example builders are guidance, not arbitrary business
policy. Live setup confirmed person clients require `legalFormId: 1`, and a
synthetic savings deposit requires an explicit paymentTypeId. The generated
administrator password must match the observed core's 12–50 character policy,
composition requirements and ban on consecutive repeated characters. Initial
test money may be created by an explicit demo-admin Fineract
savings deposit command only in this isolated runtime. It is synthetic ledger
fixture data, never a Credify funding endpoint or claim of an external deposit.
[Upstream accounting example](https://github.com/apache/fineract/blob/c643dab306fe29798951591ce825fd5e5272923e/integration-tests/src/test/java/org/apache/fineract/integrationtests/client/feign/modules/SavingsRequestBuilders.java).

## Idempotency and recovery: established limits

The configured header is explicitly **Idempotency-Key**. The older architecture
text spells its default `Idemptency-Key`; actual application properties use the
correct spelling. Set the property explicitly and prove behavior in live tests.
Keys in the inspected command model are limited to 50 characters. Generate
stable backend UUID keys per workflow operation, persist before submitting, and
fingerprint the canonical payload separately in Credify. Never expose an
arbitrary client key directly as a tenant-wide core command key.

Fineract command processing associates a key with action/entity and distinguishes
under-processing, processed and errored commands. The pinned runtime has a unique
command constraint and cached result behavior. A same-key POST is still a command,
not a read-only status query: it executes if no command exists. Stage 6B therefore
permits it only for an immutable request snapshot and the same persisted operation
UUID. The live lost-response test now confirms an exact repeat after a committed
transfer returns the original receipt without a second balance change. Never
change the request or generate a new key during recovery.
[Command processing](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-core/src/main/java/org/apache/fineract/commands/service/SynchronousCommandProcessingService.java),
[header filter](https://github.com/apache/fineract/blob/a75b3b7056c0b76077e69701711d1443d54d77e4/fineract-core/src/main/java/org/apache/fineract/infrastructure/core/filters/IdempotencyStoreFilter.java).

The release transfer DTO has no externalId field. Its read API accepts an
externalId query parameter, but the inspected release read service does not
use that value to filter transfers. This is **not** an exact correlation lookup.
The snapshot must be checked too. Never infer that an accepted query parameter
actually implements a uniqueness or recovery guarantee.

Known detail ID: read the filtered financial transactions and validate sender,
recipient, amount, currency, date, description and reversal state against the
frozen workflow snapshot. Stage 6C exposes this as sender-reauthenticated,
read-only recovery only for a saved candidate detail ID; command IDs alone do not
prove a financial transfer.
No returned reference after timeout: preserve OUTCOME_UNKNOWN, the exact Core
request snapshot, operation key and timestamps. Stage 6B recovers by replaying only
that exact request with the same key, relying on the pinned Core command record; it
then reads the returned detail ID and validates the exact transaction. If the Core
returns no verifiable receipt and no candidate detail ID was saved, keep capacity
reserved and leave the workflow unknown. The broad admin role is not a financial
reconciliation permission. Never match only amount/date/recipient, assume an empty
query means no execution, or submit with a new key.

Stage 2 adapter tests must include duplicate same-key submission, changed
payload, rejected transfer, timeout-after-submit, malformed response, different
detail/transaction IDs, and failed/ambiguous recovery. A live successful transfer
alone does not establish every crash/retry guarantee.

## Stage 2 completion gate

Reproducible isolated startup, generated/rotated credentials, verified TLS,
actual image metadata and migration success, configured NGN accounting/product,
two active demo savings accounts, typed adapter, real internal transfer and
duplicate-key evidence. Record mocked tests separately. If runtime setup fails,
document it without reporting stage 2B/2C complete.
