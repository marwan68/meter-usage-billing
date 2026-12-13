import json
from urllib.parse import parse_qs

import stripe

from app import db, payments


def test_fixture_lifecycle_and_payment_required(api):
    start = api.post("/checkout").json()
    assert start == api.post("/checkout").json()
    assert api.get("/usage").json()["plan"] == "Free"
    path = "/fixtures/subscription"
    payload = {"action": "complete", "session_id": start["id"]}
    assert api.post(path, json=payload, headers={"Authorization": "Bearer demo-birch"}).status_code == 409
    assert api.post(path, json=payload).json()["plan"] == "Pro"
    assert api.get("/usage").json()["limits"] == {"calls": 10000, "tokens": 1000000}
    assert api.post("/checkout").status_code == 409
    assert api.post(path, json={"action": "unpaid"}).json()["status"] == "past_due"
    blocked = api.post("/generate", headers={"Idempotency-Key": "test"}, json={})
    assert blocked.status_code == 402 and "payment" in blocked.json()["detail"]
    assert api.get("/usage").json()["used"]["calls"] == 0
    assert api.post(path, json={"action": "resume"}).json()["plan"] == "Pro"
    assert api.post(path, json={"action": "cancel"}).json()["plan"] == "Free"


def test_checkout_sdk_forgery_replay_and_cancellation(api, monkeypatch):
    calls = []

    def transport(self, method, url, headers, post_data=None, **kwargs):
        calls.append((method, url))
        if url.endswith("/checkout/sessions"):
            fields = parse_qs(post_data)
            assert fields["subscription_data[metadata][tenant]"] == ["atlas"]
            assert fields["line_items[0][price]"] == ["price_fixture"]
            data = dict(object="checkout.session", id="cs_test_example", expires_at=2100000000,
                        url="https://checkout.stripe.com/example")
        else:
            assert url.endswith("/subscriptions/sub_example")
            data = dict(object="subscription", id="sub_example", status="active",
                        items={"data": [{"price": {"id": "price_fixture"}}]},
                        metadata={"tenant": "atlas"})
        return json.dumps(data).encode(), 200, {}

    monkeypatch.setattr(stripe.RequestsClient, "request", transport)
    monkeypatch.setattr(payments, "MODE", "stripe_test")
    monkeypatch.setattr(payments, "SECRET", "placeholder")
    session = api.post("/checkout").json()
    assert session["id"] == "cs_test_example"
    obj = dict(id=session["id"], client_reference_id="atlas",
               subscription="sub_example", mode="subscription")

    def send(kind, eid, body, forged=False):
        raw = json.dumps(dict(object="event", id=eid, type=kind, livemode=False,
                              data={"object": body})).encode()
        sig = payments.sign(raw)
        return api.post("/webhooks/stripe", content=raw + (b" " if forged else b""),
                        headers={"Stripe-Signature": sig})

    assert send(payments.CHECKOUT, "evt_1", obj, True).status_code == 400
    assert api.get("/usage").json()["plan"] == "Free"
    assert send(payments.CHECKOUT, "evt_1", obj).json()["result"] == "processed"
    assert send(payments.CHECKOUT, "evt_1", obj).json()["result"] == "duplicate"
    assert len(calls) == 2
    assert api.get("/usage").json()["plan"] == "Pro"
    assert send(payments.DELETED, "evt_2", {"id": "sub_example"}).json()["plan"] == "Free"
    assert send(payments.CHECKOUT, "evt_3", obj).json()["result"] == "ignored"
    assert api.get("/usage").json()["plan"] == "Free"
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM stripe_events").fetchone()["n"] == 3
