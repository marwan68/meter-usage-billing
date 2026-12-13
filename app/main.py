from contextlib import asynccontextmanager
from typing import Annotated, Literal

import stripe
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import db, meter, payments
from .pricing import Generation


@asynccontextmanager
async def lifespan(app):
    db.migrate()
    yield


app = FastAPI(title="Meter • Usage & Billing", lifespan=lifespan)


def authenticate(auth: Annotated[HTTPAuthorizationCredentials | None,
                                 Depends(HTTPBearer(auto_error=False))]):
    if auth:
        with db.connect() as conn:
            row = conn.execute("SELECT id FROM tenants WHERE key_hash=%s",
                               (db.digest(auth.credentials),)).fetchone()
            if row:
                return row["id"]
    raise HTTPException(401, "A valid tenant key is required.", headers={"WWW-Authenticate": "Bearer"})


Tenant = Annotated[str, Depends(authenticate)]


@app.exception_handler(meter.Rejected)
async def explain(request: Request, exc: meter.Rejected):
    return JSONResponse({"detail": exc.reason}, exc.status, headers=exc.headers)


@app.get("/health")
def health():
    with db.connect() as conn:
        conn.execute("SELECT 1 FROM plans")
    return {"status": "ok"}


@app.post("/generate")
def generate(tenant: Tenant, action: Generation,
             idempotency_key: Annotated[str, Header(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")]):
    return meter.record(tenant, idempotency_key, action)


@app.get("/usage")
def usage(tenant: Tenant):
    return {**meter.summary(tenant), "mode": payments.MODE}


@app.exception_handler(stripe.StripeError)
async def provider_error(request: Request, exc: stripe.StripeError):
    return JSONResponse({"detail": "Stripe test service unavailable. Check test settings."}, 502)


@app.post("/checkout")
def checkout(tenant: Tenant):
    return payments.checkout(tenant)


@app.post("/webhooks/stripe")
async def webhook(request: Request, stripe_signature: Annotated[str, Header()] = ""):
    return await run_in_threadpool(payments.receive, await request.body(), stripe_signature)


class Fixture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["complete", "cancel", "unpaid", "resume"]
    session_id: str = Field(default="", max_length=128)


if payments.MODE == "fixture":
    @app.post("/fixtures/subscription")
    def fixture(tenant: Tenant, event: Fixture):
        return payments.simulate(tenant, event.action, event.session_id)


app.mount("/", StaticFiles(directory="app/static", html=True), name="dashboard")
