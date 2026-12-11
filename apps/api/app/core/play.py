"""Google Play Developer API client: verifies and acknowledges one-time product purchases.

Auth is a service-account JWT exchanged for an access token (cached until shortly before expiry).
Nothing the app sends is trusted: the purchase is always re-fetched from Google.
"""
from __future__ import annotations

import asyncio
import json
import time

import httpx
import jwt

TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
SCOPE = "https://www.googleapis.com/auth/androidpublisher"
API = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"


class PlayError(Exception):
    """Google couldn't be reached or rejected our credentials (retryable / ops problem, not the user's fault)."""


class PlayClient:
    def __init__(self, service_account_json: str) -> None:
        info = json.loads(service_account_json)
        self._email: str = info["client_email"]
        self._key: str = info["private_key"]
        self._token = ""
        self._expires = 0.0
        self._lock = asyncio.Lock()

    async def _access_token(self, client: httpx.AsyncClient) -> str:
        async with self._lock:
            if self._token and time.time() < self._expires - 60:
                return self._token
            now = int(time.time())
            assertion = jwt.encode({"iss": self._email, "scope": SCOPE, "aud": TOKEN_URL, "iat": now, "exp": now + 3600},
                                   self._key, algorithm="RS256")
            res = await client.post(TOKEN_URL, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
            if res.status_code != 200:
                raise PlayError(f"token exchange failed: {res.status_code}")
            body = res.json()
            self._token, self._expires = body["access_token"], time.time() + int(body.get("expires_in", 3600))
            return self._token

    async def get_product(self, client: httpx.AsyncClient, package: str, product_id: str, purchase_token: str) -> dict | None:
        """ProductPurchase resource, or None when Google says the token is unknown/invalid."""
        tok = await self._access_token(client)
        res = await client.get(f"{API}/{package}/purchases/products/{product_id}/tokens/{purchase_token}",
                               headers={"authorization": f"Bearer {tok}"})
        if res.status_code in (400, 404, 410):
            return None
        if res.status_code != 200:
            raise PlayError(f"purchases.products.get failed: {res.status_code}")
        return res.json()

    async def acknowledge(self, client: httpx.AsyncClient, package: str, product_id: str, purchase_token: str) -> None:
        tok = await self._access_token(client)
        res = await client.post(f"{API}/{package}/purchases/products/{product_id}/tokens/{purchase_token}:acknowledge",
                                headers={"authorization": f"Bearer {tok}"}, json={})
        # 400 = already acknowledged, which is fine
        if res.status_code not in (200, 204, 400):
            raise PlayError(f"acknowledge failed: {res.status_code}")
