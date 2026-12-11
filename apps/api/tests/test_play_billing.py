from __future__ import annotations

import uuid

from .test_api import _registry

TOKEN = "t" * 40


def _purchase(user_id: str, registry_id: str, **over):
    p = {"purchaseState": 0, "acknowledgementState": 0, "orderId": f"GPA.{uuid.uuid4().hex[:16]}",
         "obfuscatedExternalAccountId": user_id, "obfuscatedExternalProfileId": registry_id}
    p.update(over)
    return p


async def _verify(client, u, reg, token=TOKEN):
    return await client.post("/v1/billing/play/verify", json={"registry_id": reg["id"], "purchase_token": token}, headers=u["h"])


async def test_play_purchase_activates_premium_and_acknowledges(client, make_user, play):
    u = await make_user()
    reg = await _registry(client, u)
    play.purchases[TOKEN] = _purchase(u["id"], reg["id"])
    r = await _verify(client, u, reg)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "premium" and play.acked == [TOKEN]
    again = await _verify(client, u, reg)  # app retry is idempotent
    assert again.status_code == 200


async def test_play_purchase_bound_to_account_and_registry(client, make_user, play):
    a, b = await make_user(), await make_user()
    reg_a, reg_b = await _registry(client, a), await _registry(client, b)
    play.purchases[TOKEN] = _purchase(a["id"], reg_a["id"])
    assert (await _verify(client, b, reg_b)).status_code == 403  # someone else's token
    play.purchases["u" * 40] = _purchase(b["id"], reg_a["id"])  # right user, wrong registry binding
    assert (await _verify(client, b, reg_b, "u" * 40)).status_code == 403


async def test_play_purchase_rejects_unknown_pending_and_reuse(client, make_user, play):
    u, v = await make_user(), await make_user()
    reg, reg2 = await _registry(client, u), await _registry(client, v)
    assert (await _verify(client, u, reg, "x" * 40)).status_code == 400
    play.purchases["p" * 40] = _purchase(u["id"], reg["id"], purchaseState=2)
    r = await _verify(client, u, reg, "p" * 40)
    assert r.status_code == 202 and r.json()["status"] == "pending"
    shared = _purchase(u["id"], reg["id"])
    play.purchases["a" * 40] = shared
    assert (await _verify(client, u, reg, "a" * 40)).status_code == 200
    play.purchases["b" * 40] = {**shared, "obfuscatedExternalAccountId": v["id"], "obfuscatedExternalProfileId": reg2["id"]}
    assert (await _verify(client, v, reg2, "b" * 40)).status_code == 409  # same Play orderId can't unlock a second registry


async def test_play_upstream_failure_is_502(client, make_user, play):
    u = await make_user()
    reg = await _registry(client, u)
    play.fail = True
    assert (await _verify(client, u, reg)).status_code == 502
