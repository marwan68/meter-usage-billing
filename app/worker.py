"""Deliver in-app notifications without slowing down generation."""

import logging
import time

import psycopg

from .db import connect

log = logging.getLogger("alerts")


def deliver(db, job):
    message = f"{job['threshold']}% of your monthly {job['metric']} allowance reached."
    db.execute("UPDATE alert_jobs SET state='sent', message=%s WHERE id=%s",
               (message, job["id"]))


def process_one():
    with connect() as db:
        job = db.execute("""
            SELECT * FROM alert_jobs WHERE state='pending' AND due<=now()
            ORDER BY due,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """).fetchone()
        if not job:
            return False
        try:
            # Roll back just the delivery attempt before recording failure.
            with db.transaction():
                deliver(db, job)
        except Exception:
            attempts = job["attempts"] + 1
            state = "failed" if attempts >= 3 else "pending"
            db.execute("""
                UPDATE alert_jobs SET attempts=%s, state=%s, due=now()+make_interval(secs=>%s)
                WHERE id=%s
            """, (attempts, state, 2 ** attempts, job["id"]))
            if state == "failed":
                log.error("ALERT: job %s failed after three attempts", job["id"])
        return True


if __name__ == "__main__":
    while True:
        try:
            if not process_one():
                time.sleep(2)
        except psycopg.Error:
            log.error("ALERT: queue unavailable, retrying in five seconds")
            time.sleep(5)
