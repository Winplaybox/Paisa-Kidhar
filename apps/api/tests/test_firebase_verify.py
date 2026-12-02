"""Firebase ID-token verification: the right project/issuer/signature is accepted, everything else rejected."""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.errors import Unauthorized
from app.core.security import JwtVerifier, user_uuid
from app.core.settings import Settings

PROJECT = "paisa-test"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


async def _key(_token):
    return KEY.public_key()


def _verifier():
    s = Settings(environment="test", firebase_project_id=PROJECT, database_url="postgresql://x",
                 pledge_token_secret="p" * 40, ip_hash_salt="s" * 20)
    return JwtVerifier(s, key_provider=_key)


def _token(key=KEY, **over):
    now = int(time.time())
    claims = {"sub": "abc123", "email": "a@b.co", "name": "A B", "aud": PROJECT, "iss": f"https://securetoken.google.com/{PROJECT}",
              "iat": now, "exp": now + 600, "firebase": {"sign_in_provider": "google.com"}}
    claims.update(over)
    return jwt.encode(claims, key, algorithm="RS256")


async def test_valid_token_maps_uid_to_stable_uuid():
    ident = await _verifier().verify(_token())
    assert ident.user_id == user_uuid("abc123") and ident.email == "a@b.co" and ident.name == "A B"
    assert user_uuid("abc123") != user_uuid("abc124")


@pytest.mark.parametrize("over", [{"aud": "other-project"}, {"iss": "https://securetoken.google.com/other"},
                                  {"exp": int(time.time()) - 600}, {"sub": ""},
                                  {"firebase": {"sign_in_provider": "anonymous"}}])
async def test_bad_claims_rejected(over):
    with pytest.raises(Unauthorized):
        await _verifier().verify(_token(**over))


async def test_wrong_signature_and_algorithm_rejected():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(Unauthorized):
        await _verifier().verify(_token(key=other))
    with pytest.raises(Unauthorized):
        await _verifier().verify(jwt.encode({"sub": "x", "aud": PROJECT}, "k" * 40, algorithm="HS256"))
