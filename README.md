# Meter • Usage Metering & Billing Engine

Meter tracks two tenants' monthly API calls, AI tokens and estimated cost. It enforces plan limits and synchronizes subscriptions from signed Stripe events. The default dashboard simulates generation and Checkout locally. No AI account, payment account or card is needed for the local demo.

## Start on Windows

1. Download and install [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop/) if needed. Open it once to finish setup. Use Linux containers.
2. Right-click the project ZIP, choose **Extract All**, and open the extracted folder containing `compose.yaml`.
3. Double-click **Start Meter.cmd**. The first run needs internet access. The launcher checks the local Docker engine, tries to open Docker Desktop if needed, starts the services, seeds both demo accounts and opens [the dashboard](http://127.0.0.1:3000/).
4. Double-click **Stop Meter.cmd** to stop the project and keep your data. Run **Start Meter.cmd** again to resume.

These launchers use the local Windows Docker engine, the Compose project name `flyrank-capstone-metering-billing` and simulated payments. If you already started a different copy on port 3000, stop that copy first. For Stripe test Checkout use the manual commands below.

## Run locally from a terminal

Install Docker Desktop with Compose v2.20+ or Docker Engine with the Compose plugin. Start Docker and open a terminal in the folder containing `compose.yaml`. The first build downloads images and Python packages. Keep port 3000 free.

```sh
docker compose up --build -d --wait
docker compose exec -T api python -m app.seed
```

Open [the dashboard](http://localhost:3000/) or [interactive API docs](http://localhost:3000/docs). The seed step creates Atlas Studio and Birch Labs. It preserves existing usage. Reload the page if you opened it before seeding.

```sh
docker compose exec -T api python -m pytest -p no:cacheprovider -v
```

The tests create and drop their own temporary PostgreSQL database. To stop the app while retaining demo data, run `docker compose down`. To inspect worker failures, use `docker compose logs worker`.

## Three-minute demonstration

1. With Atlas selected, send the default request. On a fresh database, the dashboard shows one call, 1,250 tokens and $0.006800. Retry it. The event number and totals stay the same.
2. Switch to Birch. Enter 100000 for input and zero for the other fields. Send once, then send again with the same values using **Send request**. The first reaches the limit. The second has a new key and returns 429. Refresh after a few seconds to see the worker's quota alerts.
3. Choose **Upgrade to Pro** and confirm. The signed fixture changes the plan and keeps this month's usage. Simulate a missed payment and try to send again to see 402. Resume Pro, then cancel to return to Free.

## HTTP contract

Demo bearer values are public placeholders, `demo-atlas` and `demo-birch`. In Swagger select **Authorize** and enter just the value. The server resolves the tenant from its key digest. Every tenant query uses that identity. Body fields cannot override it.

```sh
curl -i http://localhost:3000/generate \
  -H 'Authorization: Bearer demo-atlas' \
  -H 'Idempotency-Key: example-1' \
  -H 'Content-Type: application/json' \
  -d '{"input_tokens":1000,"cached_input_tokens":400,"output_tokens":250,"reasoning_tokens":100}'

curl http://localhost:3000/usage -H 'Authorization: Bearer demo-atlas'
```

| Route | Behavior |
| --- | --- |
| GET /health | Checks database availability |
| POST /generate | Records one call and its tokens. An empty JSON object uses zero tokens. |
| GET /usage | Returns the month, tenant, plan, status, limits, usage, cost, five recent events and alerts |
| POST /checkout | Returns a pending session ID and a hosted URL in Stripe test mode. Only the webhook grants Pro. |
| POST /fixtures/subscription | Local mode only. Send `{"action":"complete","session_id":"<id>"}` or an action of `unpaid`, `resume` or `cancel`. |
| POST /webhooks/stripe | Requires raw JSON and a valid Stripe-Signature. Returns 400 for invalid signatures and 200 for duplicates. |

Use a fresh Idempotency-Key for each new action, up to 128 letters, numbers or characters from `_.:-`. Keys remain scoped to one tenant across months. Retrying the same normalized counts returns the saved receipt even after quota or plan changes. Reusing a successful key with other counts returns 409. Rejected actions leave keys unused. Invalid input returns 422. Missing or unknown tenant keys return 401.

## Quotas and pricing

| Plan | Calls per UTC calendar month | Tokens per UTC calendar month |
| --- | ---: | ---: |
| Free | 1,000 | 100,000 |
| Pro | 10,000 | 1,000,000 |

Limits are inclusive. Going over either returns 429 with a Retry-After in seconds. Inactive or past-due subscriptions return 402. Cancellation restores Free. Usage carries across plan changes and resets by date range at the next UTC month boundary.

[Pricing](app/pricing.py) uses fixed demonstration rates in millionths of a US dollar. Each call costs 1,000 units, each fresh input token 4, each cached input token 1 and every output token 12. Provide **inclusive totals** for input and output. Cached tokens are a subset of input. Reasoning tokens are a subset of output. Negative, fractional and inconsistent counts fail validation.

```text
tokens = input + output
microUSD = 1000 + 4 × (input − cached) + cached + 12 × output
```

The cost shown estimates activity across both plans. Stripe's recurring subscription price is separate. Meter stores each event's integer cost, so later price changes leave previous totals intact.

## Architecture

```text
Dashboard / HTTP client
        |
        v
FastAPI routes and validation ----> billing and pricing ----> PostgreSQL
        |                                  |                     |
        |                            UTC month rollup      alert_jobs queue
        v                                                        |
Checkout session ---> Stripe test mode or local fixture          v
                             |                            Python worker
                             v                                   |
                    signed webhook ---> subscriptions      in-app alerts
```

[Design](DESIGN.md) describes the choices. [Migrations](migrations) apply at startup under an advisory lock. Each write locks its tenant row before reading totals, including the subscription update path. A unique tenant/key constraint adds a second guard against duplicate records. A read uses a consistent transaction snapshot. The worker claims jobs with SKIP LOCKED, publishes in-app alerts at 80% and 100%, retries after two and four seconds and logs a terminal alert after three failures.

## Optional hosted Stripe test Checkout

Use a separate Compose project so fixture subscriptions stay separate from Stripe subscriptions. Stop the local demo first with `docker compose down`. Create a recurring Pro price in a Stripe sandbox. Use test mode throughout. With the Stripe CLI authenticated to that sandbox, leave this running in another terminal.

```sh
stripe listen --events checkout.session.completed,customer.subscription.updated,customer.subscription.deleted --forward-to localhost:3000/webhooks/stripe
```

Copy `.env.example` to `.env`. Set PAYMENT_MODE to `stripe_test`, STRIPE_SECRET_KEY to the test secret, STRIPE_PRICE_ID to the recurring price ID, and STRIPE_WEBHOOK_SECRET to the listener signing secret. Keep the file local. The default BASE_URL points to localhost. Live keys are rejected.

```sh
docker compose -p meterstripe up --build -d --wait
docker compose -p meterstripe exec -T api python -m app.seed
```

Open the dashboard, select **Upgrade to Pro** and confirm. On Stripe's test page use test card 4242 4242 4242 4242, a future expiration and a test CVC. Refresh usage after the CLI shows successful delivery. A browser redirect alone cannot change the plan. Cancel the test subscription in Stripe and verify that the tenant returns to Free. A standalone `stripe trigger checkout.session.completed` event lacks the matching local session and is ignored. The automated SDK test replays a signed matching event.

To switch back, run `docker compose -p meterstripe down`, restore PAYMENT_MODE to `fixture` and use the normal run commands. Only the API receives Stripe environment settings.

## Limits and evidence

- This is a local teaching project. The dashboard can switch between two publicly known demo keys. PostgreSQL trusts clients on the isolated Compose network and publishes no host port. Keep the app on localhost. Production deployment needs private credentials, account permissions and database authentication.
- The default fixture signs events in the API process and uses the same verification and synchronization logic as the webhook route. Hosted Checkout was tested through a mocked SDK transport. A real sandbox purchase remains unverified.
- The simulated endpoint does no model inference. There are no invoices, overages, taxes, refunds or prorated charges. Monthly rollups scan indexed events for the tenant. The worker delivers alerts inside the app when you refresh.
- See [evidence](EVIDENCE.md), [the build log](BUILDLOG.md) and [the evaluator manifest](capstone.yaml). This copy is local. FlyRank's submission process calls for a separate public repository URL.
