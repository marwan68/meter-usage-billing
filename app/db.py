import os
from hashlib import sha256
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row,
                           options="-c timezone=UTC", connect_timeout=5)


def digest(key):
    return sha256(key.encode()).hexdigest()


def migrate():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(83092)")
        db.execute("CREATE TABLE IF NOT EXISTS migrations(name text PRIMARY KEY)")
        for path in sorted(Path("migrations").glob("*.sql")):
            if db.execute("SELECT 1 FROM migrations WHERE name=%s", (path.name,)).fetchone():
                continue
            db.execute(path.read_text())
            db.execute("INSERT INTO migrations VALUES (%s)", (path.name,))


def lock(db, tenant):
    row = db.execute("SELECT id FROM tenants WHERE id=%s FOR UPDATE", (tenant,)).fetchone()
    if not row:
        raise ValueError("Unknown tenant")


def subscription(db, tenant):
    return db.execute("""
        SELECT s.*, p.calls_limit, p.tokens_limit FROM subscriptions s
        JOIN plans p ON s.plan=p.name WHERE tenant=%s
    """, (tenant,)).fetchone()
