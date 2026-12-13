# Usage metering and billing • design

A SaaS tenant needs to know how much of its monthly allowance remains and how much its activity costs. A retry must never consume the allowance twice. This service simulates generation. Collecting money for overages is outside its scope.

| Plan | API calls | AI tokens |
| --- | ---: | ---: |
| Free | 1,000 | 100,000 |
| Pro | 10,000 | 1,000,000 |

Limits reset at 00:00 UTC on the first of each month. An upgrade keeps the current month's usage. Each generation consumes one call and the sum of input and output tokens. Cached input is part of input and reasoning is part of output. Record integer microdollars at write time so a future rate change cannot reprice history.

## Contract

- A bearer key identifies one tenant. Store only its SHA-256 digest. The request body cannot select another tenant.
- `POST /generate` requires an Idempotency-Key. Validate counts and lock the tenant in PostgreSQL. Return the stored result for a matching retry, or 409 if the key was reused with a different payload. Check both quotas and insert one event in the same transaction. Exactly reaching a limit succeeds. Excess returns 429. An unpaid subscription returns 402. Rejections consume nothing.
- `GET /usage` returns the current plan, subscription status, month, totals, limits and cost.
- `POST /checkout` creates a Pro session. Only verified events at `POST /webhooks/stripe` change a subscription. Verify the raw bytes before processing. Deduplicate event IDs in the same transaction as the update. Support signed fixtures for local demos and Stripe test mode for hosted Checkout.

## Layers and storage

```
HTTP / FastAPI  ->  metering + pricing  ->  PostgreSQL
                ->  checkout + webhook ->  subscription state
background worker  ->  quota alerts with retry and failure reporting
```

Tenants have one subscription pointing to a plan. Usage events have a unique (tenant, key) and an index on tenant and time. The tenant row serializes concurrent writers including subscription changes. Deduplicate alerts per tenant, month, plan and threshold. The database is the source for usage and Stripe supplies subscription state in test mode.

## Verification

Exercise repeated and competing requests, exact boundaries, UTC rollover, cross-tenant access, token arithmetic, bad signatures, replay, upgrade and cancellation. Capture reproducible results in EVIDENCE.md.
