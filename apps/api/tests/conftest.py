"""Integration fixtures: a real Postgres with a stub `auth` schema + the production migrations.

The API connects as the least-privileged `paisa_api` role, so grants and RLS are exercised for real.
Set TEST_DATABASE_URL to a superuser DSN of a throwaway database (CI uses a postgres:16 service).
"""
from __future__ import annotations

import base64
import json
import os
import pathlib
import time
import uuid

import asyncpg
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.admob import KEYS_URL
from app.core.security import user_uuid
from app.core.settings import Settings
from app.main import create_app

ROOT = pathlib.Path(__file__).resolve().parents[3]
MIGRATIONS = sorted((ROOT / "supabase" / "migrations").glob("*.sql"))
ADMIN_DSN = os.environ.get("TEST_DATABASE_URL")
FIREBASE_PROJECT = "paisa-test"
_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
WEBHOOK_KEY = "whsec_" + base64.b64encode(b"super-secret-webhook-key-32bytes!").decode()
REWARD_UNIT_ID = "ca-app-pub-1234567890123456/1234567890"

pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="TEST_DATABASE_URL not set")

BOOTSTRAP = """
do $$ begin
  if not exists (select 1 from pg_roles where rolname='anon') then create role anon nologin; end if;
  if not exists (select 1 from pg_roles where rolname='authenticated') then create role authenticated nologin; end if;
end $$;
create schema if not exists auth;
create table if not exists auth.users (id uuid primary key, email text);
"""


@pytest.fixture(scope="session")
async def api_dsn():
    if not ADMIN_DSN:
        pytest.skip("TEST_DATABASE_URL not set")
    conn = await asyncpg.connect(ADMIN_DSN)
    await conn.execute("drop schema if exists paisa cascade")
    await conn.execute(BOOTSTRAP)
    for m in MIGRATIONS:
        await conn.execute(m.read_text())
    await conn.execute("alter role paisa_api with login password 'paisa_test'")
    await conn.close()
    u = httpx.URL(ADMIN_DSN)
    return f"postgresql://paisa_api:paisa_test@{u.host}:{u.port or 5432}{u.path}"


class FakeUpstream:
    """Stands in for the Dodo and AdMob APIs."""

    def __init__(self):
        self.payments: dict[str, dict] = {}
        self.checkouts: list[dict] = []
        self.admob_keys: list[dict] = []
        self.admob_key_requests = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == KEYS_URL:
            self.admob_key_requests += 1
            return httpx.Response(200, json={"keys": self.admob_keys})
        if url.endswith("/checkouts"):
            body = json.loads(request.content)
            self.checkouts.append(body)
            return httpx.Response(200, json={"session_id": f"cks_{len(self.checkouts)}", "checkout_url": "https://test.checkout/x"})
        if "/payments/" in url:
            pid = url.rsplit("/", 1)[1]
            return httpx.Response(200, json=self.payments[pid]) if pid in self.payments else httpx.Response(404)
        return httpx.Response(404)


@pytest.fixture(scope="session")
def upstream():
    return FakeUpstream()


@pytest.fixture(scope="session")
def settings(api_dsn):
    return Settings(environment="test", firebase_project_id=FIREBASE_PROJECT, database_url=api_dsn, pledge_token_secret="p" * 40,
                    ip_hash_salt="s" * 20, payments_enabled=True, play_billing_enabled=True, dodo_payments_api_key="dodo_test",
                    dodo_payments_webhook_key=WEBHOOK_KEY, dodo_premium_product_id="pdt_premium",
                    dodo_shagun_card_product_id="pdt_card",
                    admob_rewarded_ad_unit_id=REWARD_UNIT_ID,
                    cors_origins="http://localhost:8081")


@pytest.fixture(scope="session")
async def client(settings, api_dsn, upstream):
    async def pool_factory():
        return await asyncpg.create_pool(api_dsn, min_size=1, max_size=4,
                                         init=lambda c: c.execute("set search_path = paisa, public"))
    app = create_app(settings, pool_factory=pool_factory,
                     http_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(upstream.handler)))
    async def local_key(_token):
        return _RSA.public_key()
    app.state.jwt.key_provider = local_key
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            c.app = app  # type: ignore[attr-defined]
            yield c


@pytest.fixture
async def admin_conn():
    conn = await asyncpg.connect(ADMIN_DSN)
    yield conn
    await conn.close()


@pytest.fixture
async def make_user(admin_conn):
    async def _make(name="Riya Sharma", email=None):
        fb_uid = uuid.uuid4().hex[:28]  # Firebase uids are opaque strings, not uuids
        uid = user_uuid(fb_uid)
        email = email or f"{uid[:8]}@example.com"
        await admin_conn.execute("insert into auth.users(id, email) values ($1::uuid, $2)", uid, email)
        token = firebase_token(fb_uid, email=email, name=name)
        return {"id": uid, "email": email, "h": {"authorization": f"Bearer {token}"}}
    return _make


def firebase_token(fb_uid, *, email=None, name=None, provider="password", project=FIREBASE_PROJECT, **over):
    now = int(time.time())
    claims = {"sub": fb_uid, "email": email, "name": name, "aud": project, "iss": f"https://securetoken.google.com/{project}",
              "iat": now, "exp": now + 3600, "auth_time": now, "firebase": {"sign_in_provider": provider}}
    claims.update(over)
    return jwt.encode(claims, _RSA, algorithm="RS256")


class FakePlay:
    """Stands in for PlayClient: purchases keyed by token."""

    def __init__(self):
        self.purchases: dict[str, dict] = {}
        self.acked: list[str] = []
        self.fail = False

    async def get_product(self, _client, _package, _product_id, token):
        from app.core.play import PlayError
        if self.fail:
            raise PlayError("down")
        return self.purchases.get(token)

    async def acknowledge(self, _client, _package, _product_id, token):
        self.acked.append(token)


@pytest.fixture
def play(client):
    fake = FakePlay()
    old = client.app.state.play
    client.app.state.play = fake
    yield fake
    client.app.state.play = old
