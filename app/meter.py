from datetime import timedelta
from math import ceil

from psycopg.types.json import Jsonb

from .db import connect, lock, subscription


class Rejected(Exception):
    def __init__(self, status, reason, headers=None):
        self.status, self.reason, self.headers = status, reason, headers


def month(db, tenant):
    now = db.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    total = db.execute("""
        SELECT count(*) AS calls, coalesce(sum(tokens),0) AS tokens,
               coalesce(sum(cost_microusd),0)::bigint AS cost_microusd
        FROM usage_events WHERE tenant=%s AND occurred_at >= %s AND occurred_at < %s
    """, (tenant, start, end)).fetchone()
    return now, start, end, total


def receipt(event):
    return {"event_id": event["id"], "tokens": event["tokens"],
            "cost_microusd": event["cost_microusd"], "counts": event["counts"],
            "occurred_at": event["occurred_at"].isoformat()}


def record(tenant, key, action):
    with connect() as db:
        lock(db, tenant)
        prior = db.execute("SELECT * FROM usage_events WHERE tenant=%s AND request_key=%s",
                           (tenant, key)).fetchone()
        if prior:
            if prior["counts"] != action.model_dump():
                raise Rejected(409, "This key already identifies a different request.")
            return receipt(prior)

        plan = subscription(db, tenant)
        if plan["status"] not in ("active", "trialing"):
            raise Rejected(402, "Subscription inactive. Resolve payment before generating.")
        now, start, end, used = month(db, tenant)
        for metric, quantity in (("calls", 1), ("tokens", action.tokens)):
            limit = plan[metric + "_limit"]
            projected = used[metric] + quantity
            if projected > limit:
                raise Rejected(429, f"Monthly {metric} quota exceeded. Used {used[metric]} "
                               f"of {limit}. Requested {quantity}. Resets {end.isoformat()}.",
                               {"Retry-After": str(ceil((end - now).total_seconds()))})
            for threshold in (80, 100):
                if used[metric] * 100 < threshold * limit <= projected * 100:
                    db.execute("""
                        INSERT INTO alert_jobs (tenant,period,plan,metric,threshold)
                        VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
                    """, (tenant, start.date(), plan["plan"], metric, threshold))
        event = db.execute("""
            INSERT INTO usage_events (tenant,request_key,counts,tokens,cost_microusd,occurred_at)
            VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
        """, (tenant, key, Jsonb(action.model_dump()), action.tokens, action.cost(), now)).fetchone()
        return receipt(event)


def summary(tenant):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        plan = subscription(db, tenant)
        _, start, end, used = month(db, tenant)
        recent = db.execute("""
            SELECT * FROM usage_events WHERE tenant=%s AND occurred_at >= %s AND occurred_at < %s
            ORDER BY occurred_at DESC,id DESC LIMIT 5
        """, (tenant, start, end)).fetchall()
        alerts = db.execute("""
            SELECT message FROM alert_jobs WHERE tenant=%s AND period=%s AND plan=%s
            AND state='sent' ORDER BY id DESC
        """, (tenant, start.date(), plan["plan"])).fetchall()
    return {"tenant": tenant, "plan": plan["plan"], "status": plan["status"],
            "start": start, "reset": end, "used": used,
            "limits": {"calls": plan["calls_limit"], "tokens": plan["tokens_limit"]},
            "recent": [receipt(row) for row in recent],
            "alerts": [row["message"] for row in alerts]}
