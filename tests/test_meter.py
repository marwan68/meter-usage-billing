from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app import db, worker


def post(api, key="a", tenant="atlas", **counts):
    return api.post("/generate", headers={"Idempotency-Key": key,
                    "Authorization": "Bearer demo-" + tenant}, json=counts)


def usage(api):
    return api.get("/usage").json()


def test_price_and_replay(api):
    counts = dict(input_tokens=1000, cached_input_tokens=400,
                  output_tokens=250, reasoning_tokens=100)
    first = post(api, **counts)
    assert first.status_code == 200
    assert first.content == post(api, **counts).content
    assert post(api, input_tokens=1).status_code == 409
    assert usage(api)["used"] == {"calls": 1, "tokens": 1250, "cost_microusd": 6800}
    assert post(api, "b", input_tokens=10, cached_input_tokens=10).json()["cost_microusd"] == 1010
    assert usage(api)["used"]["cost_microusd"] == 7810


def test_call_boundary_and_retry_after(api):
    with db.connect() as conn:
        conn.execute("""
            INSERT INTO usage_events (tenant,request_key,counts,tokens,cost_microusd,occurred_at)
            SELECT 'atlas', i::text, '{}', 0, 1000, now() FROM generate_series(1,999) i
        """)
    assert post(api).status_code == 200
    over = post(api, "b")
    assert over.status_code == 429 and "calls" in over.json()["detail"]
    assert int(over.headers["Retry-After"]) > 0
    assert post(api).status_code == 200
    assert usage(api)["used"]["calls"] == 1000


@pytest.mark.parametrize("same", [True, False], ids=["same_key", "last_token"])
def test_concurrent(api, same):
    gate = Barrier(8)

    def attempt(i):
        gate.wait(timeout=10)
        return post(api, "same" if same else str(i), input_tokens=100000)

    with ThreadPoolExecutor(8) as pool:
        responses = list(pool.map(attempt, range(8)))
    assert sum(r.status_code == 429 for r in responses) == (0 if same else 7)
    assert len({r.json()["event_id"] for r in responses if r.status_code != 429}) == 1
    assert usage(api)["used"] == {"calls": 1, "tokens": 100000, "cost_microusd": 401000}


def test_key_isolation_and_month_rollover(api):
    assert api.get("/usage", headers={"Authorization": "Bearer unknown"}).status_code == 401
    assert post(api, input_tokens=100000).status_code == 200
    assert post(api, tenant="birch", input_tokens=1).status_code == 200
    assert usage(api)["used"]["tokens"] == 100000
    with db.connect() as conn:
        conn.execute("UPDATE usage_events SET occurred_at=date_trunc('month',now())-interval '1 second'")
    assert usage(api)["used"]["calls"] == 0
    assert post(api, "new", input_tokens=100000).status_code == 200


def test_validation_and_rejected_actions(api):
    for bad in [{"output_tokens": -1}, {"cached_input_tokens": 1},
                {"reasoning_tokens": 9}, {"tenant_id": "birch"},
                {"input_tokens": 1.2}, {"input_tokens": True}]:
        assert post(api, **bad).status_code == 422
    assert api.post("/generate", json={}).status_code == 422
    assert post(api, input_tokens=100001).status_code == 429
    assert usage(api)["used"]["calls"] == 0
    assert post(api, input_tokens=1).status_code == 200


def test_alert_delivery_and_terminal_failure(api, monkeypatch, caplog):
    post(api, input_tokens=100000)
    assert worker.process_one()
    assert usage(api)["alerts"] == ["80% of your monthly tokens allowance reached."]

    def fail(*args):
        raise RuntimeError

    monkeypatch.setattr(worker, "deliver", fail)
    for attempt in (1, 2, 3):
        assert worker.process_one()
        with db.connect() as conn:
            job = conn.execute("UPDATE alert_jobs SET due=now() WHERE threshold=100 RETURNING *").fetchone()
            assert job["attempts"] == attempt
            assert job["state"] == ("pending" if attempt < 3 else "failed")
    assert "failed after three attempts" in caplog.text
    assert not worker.process_one()
