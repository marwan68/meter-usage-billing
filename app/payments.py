"""Subscription sync shared by hosted test Checkout and offline fixtures."""

import hashlib
import hmac
import json
import os
import secrets
import time

import stripe

from .db import connect, lock, subscription
from .meter import Rejected

MODE = os.getenv("PAYMENT_MODE", "fixture")
BASE = os.getenv("BASE_URL", "http://localhost:3000").rstrip("/")
PRICE = os.getenv("STRIPE_PRICE_ID", "")
SECRET = os.getenv("STRIPE_SECRET_KEY", "")
SIGNING = os.getenv("STRIPE_WEBHOOK_SECRET", "")
if MODE == "fixture":
    SIGNING = secrets.token_hex(32)
    PRICE = "price_fixture"
elif MODE != "stripe_test" or not (SECRET.startswith("sk_test_")
                                  and PRICE.startswith("price_") and SIGNING.startswith("whsec_")):
    raise RuntimeError("Use fixture mode or supply valid Stripe test settings.")

CHECKOUT = "checkout.session.completed"
UPDATED = "customer.subscription.updated"
DELETED = "customer.subscription.deleted"


def client():
    return stripe.StripeClient(SECRET, http_client=stripe.RequestsClient(timeout=8))


def checkout(tenant):
    with connect() as db:
        lock(db, tenant)
        if subscription(db, tenant)["stripe_id"]:
            raise Rejected(409, "A subscription already exists.")
        previous = db.execute("""
            SELECT id,url FROM checkout_sessions WHERE tenant=%s AND NOT completed
            AND expires_at>now() AND (id LIKE 'fixture_%%')=%s ORDER BY expires_at DESC LIMIT 1
        """, (tenant, MODE == "fixture")).fetchone()
        if previous:
            return {**previous, "mode": MODE}
        if MODE == "fixture":
            sid = "fixture_" + secrets.token_hex(12)
            url, expires = "", int(time.time()) + 1800
        else:
            session = client().checkout.sessions.create({
                "mode": "subscription", "client_reference_id": tenant,
                "subscription_data": {"metadata": {"tenant": tenant}},
                "line_items": [{"price": PRICE, "quantity": 1}],
                "success_url": BASE + "/?checkout=complete", "cancel_url": BASE + "/",
            })
            sid, url, expires = session.id, session.url, session.expires_at
        db.execute("""
            INSERT INTO checkout_sessions (id,tenant,url,expires_at)
            VALUES (%s,%s,%s,to_timestamp(%s))
        """, (sid, tenant, url, expires))
        return {"mode": MODE, "id": sid, "url": url}


def receive(raw, signature):
    try:
        stripe.Webhook.construct_event(raw, signature, SIGNING)
        event = json.loads(raw)
        if event["livemode"] is not False:
            raise ValueError
        kind, eid, obj = event["type"], event["id"], event["data"]["object"]
        if not all(isinstance(x, str) and x for x in (kind, eid)) or not isinstance(obj, dict):
            raise ValueError
        if kind not in (CHECKOUT, UPDATED, DELETED):
            return {"result": "ignored"}
        with connect() as db:
            added = db.execute("""
                INSERT INTO stripe_events (id,kind) VALUES (%s,%s)
                ON CONFLICT DO NOTHING RETURNING id
            """, (eid, kind)).fetchone()
            if not added:
                return {"result": "duplicate"}
            return apply_event(db, kind, obj)
    except (ValueError, KeyError, TypeError, AttributeError, stripe.SignatureVerificationError):
        raise Rejected(400, "Invalid webhook signature or event.") from None


def apply_event(db, kind, obj):
    if kind == CHECKOUT:
        if obj.get("mode") != "subscription":
            return {"result": "ignored"}
        session = db.execute("SELECT tenant FROM checkout_sessions WHERE id=%s",
                             (obj["id"],)).fetchone()
        if not session or session["tenant"] != obj.get("client_reference_id"):
            return {"result": "ignored"}
        tenant, sub_id = session["tenant"], obj["subscription"]
    else:
        sub_id = obj["id"]
        owner = db.execute("SELECT tenant FROM subscriptions WHERE stripe_id=%s",
                           (sub_id,)).fetchone()
        if not owner:
            return {"result": "ignored"}
        tenant = owner["tenant"]
    lock(db, tenant)
    current = subscription(db, tenant)
    if kind == CHECKOUT:
        claimed = db.execute("""
            UPDATE checkout_sessions SET completed=true,url='' WHERE id=%s
            AND NOT completed RETURNING id
        """, (obj["id"],)).fetchone()
        if not claimed or current["stripe_id"]:
            return {"result": "ignored"}
    elif current["stripe_id"] != sub_id:
        return {"result": "ignored"}

    # Stripe delivery order is not guaranteed. Re-read authoritative state
    # while holding the tenant lock, even for a delayed Checkout event.
    if kind == DELETED:
        status = "canceled"
    else:
        sub = (client().subscriptions.retrieve(sub_id).to_dict_recursive()
               if MODE == "stripe_test" else obj["fixture_subscription"])
        if sub["metadata"]["tenant"] != tenant or sub["id"] != sub_id:
            raise ValueError
        status = sub["status"]
        if not any(item["price"]["id"] == PRICE for item in sub["items"]["data"]):
            status = "unsupported_price"

    if status in ("canceled", "incomplete_expired"):
        plan, status, sub_id = "Free", "active", None
    else:
        plan = "Pro" if status in ("active", "trialing") else "Free"
    db.execute("UPDATE subscriptions SET plan=%s,status=%s,stripe_id=%s WHERE tenant=%s",
               (plan, status, sub_id, tenant))
    return {"result": "processed", "plan": plan, "status": status}


def sign(raw):
    stamp = str(int(time.time()))
    mac = hmac.new(SIGNING.encode(), stamp.encode() + b"." + raw, hashlib.sha256)
    return f"t={stamp},v1={mac.hexdigest()}"


def simulate(tenant, action, session_id):
    if MODE != "fixture":
        raise Rejected(404, "Fixtures disabled.")
    with connect() as db:
        sub_id = subscription(db, tenant)["stripe_id"]
        if action == "complete":
            row = db.execute("""
                SELECT id FROM checkout_sessions WHERE tenant=%s AND id=%s
                AND expires_at>now() AND NOT completed
            """, (tenant, session_id)).fetchone()
            if not row or not session_id.startswith("fixture_"):
                raise Rejected(409, "Start a new fixture checkout first.")
            sub_id = "sub_" + session_id
        elif not sub_id or not sub_id.startswith("sub_fixture_"):
            raise Rejected(409, "No fixture subscription.")
    kind = {"complete": CHECKOUT, "unpaid": UPDATED, "resume": UPDATED, "cancel": DELETED}[action]
    info = {"id": sub_id, "metadata": {"tenant": tenant},
            "status": "past_due" if action == "unpaid" else "active",
            "items": {"data": [{"price": {"id": PRICE}}]}}
    obj = {"id": sub_id, "fixture_subscription": info}
    if kind == CHECKOUT:
        obj.update(id=session_id, subscription=sub_id, mode="subscription",
                   client_reference_id=tenant)
    raw = json.dumps({"id": "evt_" + secrets.token_hex(12), "object": "event",
                      "type": kind, "livemode": False, "data": {"object": obj}}).encode()
    return receive(raw, sign(raw))
