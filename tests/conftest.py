import os
from uuid import uuid4

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg import sql
import pytest
from fastapi.testclient import TestClient

os.environ["PAYMENT_MODE"] = "fixture"
from app import db, seed
from app.main import app


@pytest.fixture(scope="session")
def database():
    original = os.environ["DATABASE_URL"]
    name = "meter_test_" + uuid4().hex
    with psycopg.connect(original, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            os.environ["DATABASE_URL"] = make_conninfo(original, dbname=name)
            seed.seed()
            yield
        finally:
            os.environ["DATABASE_URL"] = original
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture
def api(database):
    with db.connect() as conn:
        conn.execute("TRUNCATE usage_events, alert_jobs, checkout_sessions, stripe_events")
        conn.execute("UPDATE subscriptions SET plan='Free', status='active', stripe_id=NULL")
    with TestClient(app, headers={"Authorization": "Bearer demo-atlas"}) as test:
        yield test
