# Verification evidence

The checks below ran against the local Docker Compose stack with Python 3.12 and PostgreSQL 17. A temporary build override mounted the workspace trust bundle for pip. No certificate or private setting is in this project. A fresh Compose volume was used for the final run.

## Automated acceptance results

Run the startup and seed steps from README.md, then run the test command below. It uses a disposable database. The warning is a Starlette test client dependency deprecation.

```sh
docker compose exec -T api python -m pytest -p no:cacheprovider -v
```

```text
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-8.4.1, pluggy-1.7.0 -- /usr/local/bin/python
rootdir: /srv
plugins: anyio-4.16.0
collecting ... collected 9 items

tests/test_meter.py::test_price_and_replay PASSED                        [ 11%]
tests/test_meter.py::test_call_boundary_and_retry_after PASSED           [ 22%]
tests/test_meter.py::test_concurrent[same_key] PASSED                    [ 33%]
tests/test_meter.py::test_concurrent[last_token] PASSED                  [ 44%]
tests/test_meter.py::test_key_isolation_and_month_rollover PASSED        [ 55%]
tests/test_meter.py::test_validation_and_rejected_actions PASSED         [ 66%]
tests/test_meter.py::test_alert_delivery_and_terminal_failure PASSED     [ 77%]
tests/test_payments.py::test_fixture_lifecycle_and_payment_required PASSED [ 88%]
tests/test_payments.py::test_checkout_sdk_forgery_replay_and_cancellation PASSED [100%]

=============================== warnings summary ===============================
../usr/local/lib/python3.12/site-packages/starlette/testclient.py:51
  /usr/local/lib/python3.12/site-packages/starlette/testclient.py:51: DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.
    _PortalFactoryType = Callable[[], AbstractContextManager[anyio.abc.BlockingPortal]]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
========================= 9 passed, 1 warning in 1.29s =========================
```

## Proof by requirement

| Check | What the passing test verifies |
| --- | --- |
| Record once, retry safely | test_price_and_replay asserts byte-identical responses, one counted call and 409 on key conflict. test_concurrent[same_key] sends eight simultaneous copies and requires one ID. |
| Enforce plan limits | test_call_boundary_and_retry_after inserts 999 calls, permits the 1,000th and rejects the next. test_concurrent[last_token] allows one of eight competing full-quota requests. |
| 429 and 402 | test_call_boundary_and_retry_after checks the error text and Retry-After. test_fixture_lifecycle_and_payment_required checks 402, a payment message and no usage while past due. |
| Monthly totals and pricing | test_price_and_replay checks 6,800 microUSD followed by 7,810 cumulative. test_key_isolation_and_month_rollover moves events into the prior month and checks the reset. |
| Subscription Checkout | test_fixture_lifecycle_and_payment_required starts Free, checks session reuse, completes a signed fixture and asserts both Pro limits. test_checkout_sdk_forgery_replay_and_cancellation checks the actual Stripe SDK's outgoing price and tenant fields against a mocked HTTP transport. |
| Signatures and replay | test_checkout_sdk_forgery_replay_and_cancellation changes one byte after signing. It asserts 400 and Free, then processes a valid event once, ignores a duplicate and verifies a late Checkout cannot undo cancellation. |
| Persistence and isolation | The suite applies both migrations. test_key_isolation_and_month_rollover uses the same request key in two tenants, checks distinct totals and rejects an unknown bearer. The lifecycle test rejects cross-tenant checkout completion. |
| Input validation | test_validation_and_rejected_actions checks invalid subsets, types, unknown fields, missing key and rejection without consumption. |
| Background work | test_alert_delivery_and_terminal_failure checks delivery, three forced failures, a failed job and a log alert. |
| Run instructions and documentation | Startup output below. README.md contains setup, seed, diagram and limitations. DESIGN.md, BUILDLOG.md, .env.example and capstone.yaml accompany the source. |

**Stripe coverage.** The default demo uses the SDK with signed fixtures, as allowed in FlyRank's Q&A. No hosted Stripe test Checkout was completed. The README gives the optional sandbox procedure. No live money was used.

## Direct local observations

After startup, Compose reported the following service states. The seed command reported both tenants.

```text
api running healthy
db running healthy
worker running
Local demo tenants ready: atlas and birch.
```

The browser smoke check ran in Chromium at 1350 × 920 and 375 × 812. Its output was

```text
PASS: usage, retry, upgrade, failed payment, resume, cancellation, tenant switch, mobile width
```

A separate HTTP probe used Birch, with POST /generate bodies containing only input_tokens. The first two requests used 100000 tokens and the key proof. The third used 1 token and the key overflow. The final request sent unsigned JSON to the Stripe endpoint.

```text
proof 200 {"event_id":3,"tokens":100000,"cost_microusd":401000,"counts":{"input_tokens":100000,"output_tokens":0,"reasoning_tokens":0,"cached_input_tokens":0},"occurred_at":"2026-12-13T23:56:34.405823+00:00"}
proof 200 {"event_id":3,"tokens":100000,"cost_microusd":401000,"counts":{"input_tokens":100000,"output_tokens":0,"reasoning_tokens":0,"cached_input_tokens":0},"occurred_at":"2026-12-13T23:56:34.405823+00:00"}
overflow 429 {"detail":"Monthly tokens quota exceeded. Used 100000 of 100000. Requested 1. Resets 2027-01-01T00:00:00+00:00."}
usage {'calls': 1, 'tokens': 100000, 'cost_microusd': 401000}
forgery 400
```

A subsequent GET /usage returned these worker alerts.

```text
['100% of your monthly tokens allowance reached.', '80% of your monthly tokens allowance reached.']
```

## Independent price calculation

Using RATES in app/pricing.py, 1,000 input tokens include 400 cached and 250 output tokens include 100 reasoning. The request consumes 1,250 tokens.

| Item | Calculation | microUSD |
| --- | --- | ---: |
| API call | 1 × 1,000 | 1,000 |
| Fresh input | (1,000 − 400) × 4 | 2,400 |
| Cached input | 400 × 1 | 400 |
| Output including reasoning | 250 × 12 | 3,000 |
| Total | $0.006800 | 6,800 |

A second call with 10 fully cached input tokens costs another 1,010 microUSD. The resulting monthly total of 7,810 matches the assertion against GET /usage.
