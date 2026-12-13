from .db import connect, digest, migrate


def seed():
    migrate()
    with connect() as db:
        for name in ("atlas", "birch"):
            db.execute("INSERT INTO tenants VALUES (%s,%s) ON CONFLICT DO NOTHING",
                       (name, digest("demo-" + name)))
            db.execute("INSERT INTO subscriptions (tenant) VALUES (%s) ON CONFLICT DO NOTHING",
                       (name,))


if __name__ == "__main__":
    seed()
    print("Local demo tenants ready: atlas and birch.")
