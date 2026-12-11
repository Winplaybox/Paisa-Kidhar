"""Premium Registry plan via Dodo Payments (a digital product the platform sells to the couple).

Guest gifts never go through Dodo — they are direct UPI transfers to the couple.
Premium is activated ONLY after a signature-verified webhook AND an authoritative re-fetch of the payment.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ... import domain
from ...core.admob import KEY_LOOKUP_ERRORS
from ...core.errors import AppError, NotFound
from ...core.play import PlayClient, PlayError
from ...core.security import Identity, current_identity, rate_limit
from ...core.settings import Settings
from ..deps import audit, http, owned_registry, pool, rec, settings
from .auth import ensure_profile

log = logging.getLogger("paisa.billing")
router = APIRouter(prefix="/v1", tags=["billing"])
WEBHOOK_TOLERANCE_S = 300
APP_TAG = "paisa_kidhar"
ORDER_TABLES = {"premium": "paisa.orders", "shagun_card": "paisa.card_orders"}  # fixed identifiers, never user input


class CheckoutIn(BaseModel):
    registry_id: str


class PlayVerifyIn(BaseModel):
    registry_id: str
    purchase_token: str = Field(min_length=20, max_length=4096)


@router.get("/billing/plans")
async def plans(cfg: Settings = Depends(settings)):
    return {"payments_enabled": cfg.payments_enabled,
            "play_billing": {"enabled": cfg.play_billing_enabled, "product_id": cfg.play_premium_product_id},
            "plans": [{
        "code": "premium_registry", "name": "Premium Registry", "price_paise": cfg.premium_price_paise, "currency": "INR",
        "billing": "one-time, per registry",
        "features": ["Up to 50 goals", "5 premium themes", "No ads for you or your guests", "Custom registry link",
                     "Full insights + CSV export"]}],
        "shagun_card": {"enabled": cfg.payments_enabled and bool(cfg.dodo_shagun_card_product_id),
                        "rewarded_enabled": bool(cfg.admob_rewarded_ad_unit_id),
                        "price_paise": cfg.shagun_card_price_paise, "designs": list(domain.CARD_TEMPLATES),
                        "occasions": list(domain.CARD_OCCASIONS), "languages": list(domain.CARD_LANGS)}}


@router.post("/billing/checkout", dependencies=[rate_limit("checkout", 10, 600)])
async def checkout(body: CheckoutIn, ident: Identity = Depends(current_identity), db=Depends(pool),
                   cfg: Settings = Depends(settings), client=Depends(http)):
    if not cfg.payments_enabled:
        raise AppError("Premium checkout isn't open yet.", code="payments_disabled", status=503)
    r = await owned_registry(db, body.registry_id, ident.user_id)
    if r["plan"] == "premium":
        raise AppError("This registry is already Premium.", code="already_premium", status=409)
    profile = await ensure_profile(db, ident)
    order = await db.fetchrow("""insert into paisa.orders(owner_id, registry_id, plan_code, amount_paise)
                                 values ($1::uuid,$2,'premium_registry',$3) returning *""",
                              ident.user_id, r["id"], cfg.premium_price_paise)
    payload = {
        "product_cart": [{"product_id": cfg.dodo_premium_product_id, "quantity": 1}],
        "customer": {"email": profile["email"] or ident.email, "name": profile["display_name"] or profile["username"]},
        "billing_currency": "INR",
        "billing_address": {"country": "IN"},
        "return_url": f"{cfg.checkout_return_url}?order={order['id']}",
        "metadata": {"app": APP_TAG, "kind": "premium", "order_id": str(order["id"]), "registry_id": str(r["id"]), "user_id": ident.user_id},
    }
    res = await client.post(f"{cfg.dodo_base_url}/checkouts", json=payload,
                            headers={"authorization": f"Bearer {cfg.dodo_payments_api_key}"})
    if res.status_code >= 300:
        log.error("dodo checkout failed status=%s", res.status_code)
        await db.execute("update paisa.orders set status='failed' where id=$1", order["id"])
        raise AppError("Payment page couldn't be opened. Please try again.", code="checkout_failed", status=502)
    data = res.json()
    await db.execute("update paisa.orders set provider_session_id=$2 where id=$1", order["id"], data.get("session_id"))
    await audit(db, ident.user_id, "billing.checkout_created", "order", str(order["id"]))
    return {"order_id": str(order["id"]), "checkout_url": data.get("checkout_url")}


@router.post("/billing/play/verify", dependencies=[rate_limit("play_verify", 20, 600)])
async def play_verify(body: PlayVerifyIn, request: Request, ident: Identity = Depends(current_identity), db=Depends(pool),
                      cfg: Settings = Depends(settings), client=Depends(http)):
    """Activate Premium from a Google Play purchase made in the Android app.

    The purchase is re-fetched from Google (never trusted from the app), must be bound to this user and registry through
    the obfuscated account/profile ids set at purchase time, is acknowledged, and its Play orderId is stored unique.
    """
    if not cfg.play_billing_enabled:
        raise AppError("Premium purchases aren't open yet.", code="payments_disabled", status=503)
    r = await owned_registry(db, body.registry_id, ident.user_id)
    play: PlayClient | None = request.app.state.play
    if play is None:
        raise AppError("Premium purchases aren't open yet.", code="payments_disabled", status=503)
    try:
        p = await play.get_product(client, cfg.play_package_name, cfg.play_premium_product_id, body.purchase_token)
    except PlayError:
        log.exception("play verify upstream error")
        raise AppError("Couldn't confirm the purchase with Google Play. Please try again.", code="play_unavailable", status=502) from None
    if p is None:
        raise AppError("This purchase couldn't be found.", code="purchase_invalid", status=400)
    state = p.get("purchaseState")
    if state == 2:
        return JSONResponse({"status": "pending"}, status_code=202)  # slow payment method; the app retries later
    play_order = str(p.get("orderId") or "")
    if state != 0 or not play_order:
        raise AppError("This purchase isn't completed.", code="purchase_invalid", status=400)
    if p.get("obfuscatedExternalAccountId") != ident.user_id or p.get("obfuscatedExternalProfileId") != str(r["id"]):
        log.warning("play purchase binding mismatch order=%s", play_order)
        raise AppError("This purchase belongs to a different account or registry.", code="purchase_mismatch", status=403)
    async with db.acquire() as conn, conn.transaction():
        row = await conn.fetchrow("select id, owner_id, registry_id from paisa.orders where provider='google_play' and provider_payment_id=$1 for update", play_order)
        if row is None:
            row = await conn.fetchrow(
                """insert into paisa.orders(owner_id, registry_id, plan_code, amount_paise, provider, provider_payment_id, status)
                   values ($1::uuid,$2,'premium_registry',$3,'google_play',$4,'succeeded') returning id, owner_id, registry_id""",
                ident.user_id, r["id"], cfg.premium_price_paise, play_order)
            await audit(conn, ident.user_id, "billing.premium_activated", "registry", str(r["id"]), {"provider": "google_play", "order_id": str(row["id"])})
        elif str(row["owner_id"]) != ident.user_id or row["registry_id"] != r["id"]:
            raise AppError("This purchase is already used.", code="purchase_used", status=409)
        await conn.execute("update paisa.registries set plan='premium', premium_since=coalesce(premium_since, now()) where id=$1", r["id"])
    if p.get("acknowledgementState") == 0:
        try:
            await play.acknowledge(client, cfg.play_package_name, cfg.play_premium_product_id, body.purchase_token)
        except PlayError:
            log.exception("play acknowledge failed order=%s", play_order)  # Premium is already active; Play retries via the app's next verify
    return {"status": "premium", "registry_id": str(r["id"])}


@router.get("/billing/orders/{order_id}")
async def order_status(order_id: str, ident: Identity = Depends(current_identity), db=Depends(pool)):
    o = await db.fetchrow("select id, registry_id, plan_code, amount_paise, currency, status, created_at, updated_at "
                          "from paisa.orders where id=$1::uuid and owner_id=$2::uuid", order_id, ident.user_id)
    if not o:
        raise NotFound("Order not found.")
    return rec(o)


def verify_standard_webhook(secret: str, body: bytes, headers) -> bool:
    """Standard Webhooks: base64(HMAC-SHA256(secret, f"{id}.{ts}.{body}")), header 'v1,<sig> ...', 5-minute window."""
    wid, ts, sig_header = headers.get("webhook-id", ""), headers.get("webhook-timestamp", ""), headers.get("webhook-signature", "")
    if not (secret and wid and ts.isdigit() and sig_header):
        return False
    if abs(time.time() - int(ts)) > WEBHOOK_TOLERANCE_S:
        return False
    raw = secret[6:] if secret.startswith("whsec_") else secret
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception:
        return False
    expected = base64.b64encode(hmac.new(key, f"{wid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    return any(p.partition(",")[0] == "v1" and hmac.compare_digest(p.partition(",")[2], expected) for p in sig_header.split())


@router.get("/webhooks/admob/reward", include_in_schema=False, dependencies=[rate_limit("admob_webhook", 300, 60)])
async def admob_reward(request: Request, db=Depends(pool), cfg: Settings = Depends(settings), client=Depends(http)):
    if not cfg.admob_rewarded_ad_unit_id:
        raise NotFound()
    try:
        verified = await request.app.state.admob.verify(request.scope["query_string"], client)
    except KEY_LOOKUP_ERRORS:
        log.warning("AdMob verifier keys unavailable")
        return JSONResponse({"ok": False}, status_code=503)
    if not verified:
        return JSONResponse({"ok": False}, status_code=401)
    message, params = verified
    event_id = params.get("transaction_id", "")
    if params.get("ad_unit") != cfg.admob_rewarded_ad_unit_id.split("/", 1)[1] or not 0 < len(event_id) <= 128:
        return JSONResponse({"ok": False}, status_code=400)
    if not params.get("user_id") and not params.get("custom_data"):
        return {"ok": True, "ignored": True}  # AdMob Console URL verification; no draft or grant.
    try:
        card_id, gift_id = UUID(params["custom_data"]), UUID(params["user_id"])
    except (KeyError, ValueError):
        return JSONResponse({"ok": False}, status_code=400)

    async with db.acquire() as conn, conn.transaction():
        if await conn.fetchval("select 1 from paisa.payment_events where provider='admob_reward' and event_id=$1", event_id):
            return {"ok": True, "duplicate": True}
        gift = await conn.fetchrow(
            """select c.status, r.plan, r.status as registry_status, r.moderation
               from paisa.contributions c join paisa.registries r on r.id=c.registry_id
               where c.id=$1 for update of c""", gift_id,
        )
        if (not gift or gift["status"] not in ("guest_marked_paid", "confirmed") or gift["plan"] == "premium"
                or gift["registry_status"] != "published" or gift["moderation"] != "ok"):
            return JSONResponse({"ok": False}, status_code=409)
        draft = await conn.fetchval(
            "select 1 from paisa.card_orders where id=$1 and contribution_id=$2 and provider='admob_reward' and status='created'",
            card_id, gift_id,
        )
        blocked = await conn.fetchval(
            """select 1 from paisa.card_orders where contribution_id=$1 and provider='dodo'
               and (status in ('created','succeeded') or (provider_session_id is not null and status != 'refunded'))""", gift_id,
        )
        if not draft or blocked:
            # Concurrent delivery of the same transaction can commit while this request waits on the gift lock.
            if await conn.fetchval("select 1 from paisa.payment_events where provider='admob_reward' and event_id=$1", event_id):
                return {"ok": True, "duplicate": True}
            return JSONResponse({"ok": False}, status_code=409)
        inserted = await conn.fetchval(
            """insert into paisa.payment_events(provider, event_id, event_type, payload_sha256, payload, processed_at)
               values ('admob_reward',$1,'reward.earned',$2,$3::jsonb,now())
               on conflict (provider, event_id) do nothing returning id""",
            event_id, hashlib.sha256(message).hexdigest(), json.dumps(params),
        )
        if not inserted:
            return {"ok": True, "duplicate": True}
        await conn.execute("update paisa.card_orders set status='succeeded' where id=$1", card_id)
        await audit(conn, None, "billing.shagun_card_rewarded", "card_order", str(card_id))
    return {"ok": True}


@router.post("/webhooks/dodo", include_in_schema=False, dependencies=[rate_limit("webhook", 300, 60)])
async def dodo_webhook(request: Request, db=Depends(pool), cfg: Settings = Depends(settings), client=Depends(http)):
    body = await request.body()
    if len(body) > 256_000:
        return JSONResponse({"ok": False}, status_code=413)
    if not verify_standard_webhook(cfg.dodo_payments_webhook_key, body, request.headers):
        return JSONResponse({"ok": False}, status_code=401)
    event = json.loads(body)
    etype = str(event.get("type") or "")
    data = event.get("data") or {}
    meta = data.get("metadata") or {}
    event_id = request.headers["webhook-id"]

    inserted = await db.fetchval(
        """insert into paisa.payment_events(provider, event_id, event_type, payload_sha256, payload)
           values ('dodo',$1,$2,$3,$4::jsonb) on conflict (provider, event_id) do nothing returning id""",
        event_id, etype, hashlib.sha256(body).hexdigest(), body.decode())
    if not inserted:
        return {"ok": True, "duplicate": True}
    if meta.get("app") != APP_TAG or not meta.get("order_id"):
        return {"ok": True, "ignored": True}  # another WinPlayBox product on the same Dodo account

    kind = meta.get("kind") or "premium"
    if kind not in ORDER_TABLES:
        return {"ok": True, "ignored": True}
    table = ORDER_TABLES[kind]
    provider_filter = " and provider='dodo'" if kind == "shagun_card" else ""
    payment_id = str(data.get("payment_id") or "")
    order_id = str(meta["order_id"])
    done = "update paisa.payment_events set processed_at=now() where provider='dodo' and event_id=$1"
    if etype == "payment.succeeded":
        # authoritative verification: re-fetch the payment from Dodo, never trust the webhook body alone
        res = await client.get(f"{cfg.dodo_base_url}/payments/{payment_id}",
                               headers={"authorization": f"Bearer {cfg.dodo_payments_api_key}"})
        if res.status_code != 200:
            await db.execute("delete from paisa.payment_events where provider='dodo' and event_id=$1", event_id)
            return JSONResponse({"ok": False, "retry": True}, status_code=503)  # Dodo will retry
        p = res.json()
        pmeta = p.get("metadata") or {}
        async with db.acquire() as conn, conn.transaction():
            o = await conn.fetchrow(f"select * from {table} where id=$1::uuid{provider_filter} for update", order_id)
            ok = (o is not None and p.get("status") == "succeeded" and str(pmeta.get("order_id")) == order_id
                  and int(p.get("total_amount") or 0) >= o["amount_paise"] and str(p.get("currency", "INR")).upper() == o["currency"])
            if not ok:
                log.warning("dodo payment verification mismatch kind=%s order=%s", kind, order_id)
            elif o["status"] != "succeeded":
                await conn.execute(f"update {table} set status='succeeded', provider_payment_id=$2 where id=$1", o["id"], payment_id)
                if kind == "premium":
                    await conn.execute("update paisa.registries set plan='premium', premium_since=now() where id=$1", o["registry_id"])
                    await audit(conn, str(o["owner_id"]), "billing.premium_activated", "registry", str(o["registry_id"]), {"order_id": order_id})
                else:
                    await audit(conn, None, "billing.shagun_card_paid", "contribution", str(o["contribution_id"]), {"order_id": order_id})
            await conn.execute(done, event_id)
    elif etype in ("payment.failed", "payment.cancelled"):
        await db.execute(f"update {table} set status=$2 where id=$1::uuid and status='created'{provider_filter}", order_id,
                         "failed" if etype == "payment.failed" else "cancelled")
        await db.execute(done, event_id)
    elif etype == "refund.succeeded":
        async with db.acquire() as conn, conn.transaction():
            o = await conn.fetchrow(f"update {table} set status='refunded' where id=$1::uuid{provider_filter} returning *", order_id)
            if o and kind == "premium":
                await conn.execute("update paisa.registries set plan='free' where id=$1", o["registry_id"])
                await audit(conn, None, "billing.refunded", "registry", str(o["registry_id"]), {"order_id": order_id})
            await conn.execute(done, event_id)
    return {"ok": True}
