"""Who may start work: we check every caller, and most callers need no stored password.

- The Google Sheet script signs its call with SHEET_SCRIPT_SECRET.
- GitHub Actions shows a short-lived token that GitHub itself signed for our repository.
- The app calls itself with a token made from SHEET_SCRIPT_SECRET.
- A person can use SYNC_TOKEN.
"""

import functools
import hashlib
import hmac
import json
import os
import time
from typing import Annotated

import jwt
from fastapi import Header, HTTPException

from app.report import app_url

GITHUB = "https://token.actions.githubusercontent.com"
TRUSTED_REPOSITORY = "Arjuncodx/lh2-data-scout"
MAX_AGE_SECONDS = 300


def sign(payload: str) -> dict:
    timestamp = int(time.time())
    return {
        "timestamp": timestamp,
        "payload": payload,
        "signature": make_signature(f"{timestamp}.{payload}"),
    }


def read_signed(body: dict) -> dict:
    """Returns the content of a signed call, or refuses it if it is changed or too old."""
    timestamp, payload = body.get("timestamp"), str(body.get("payload"))
    if not isinstance(timestamp, int):
        raise HTTPException(401, "Wrong or missing signature")
    expected = make_signature(f"{timestamp}.{payload}")
    if not hmac.compare_digest(expected.encode(), str(body.get("signature")).encode()):
        raise HTTPException(401, "Wrong or missing signature")
    if abs(time.time() - timestamp) > MAX_AGE_SECONDS:
        raise HTTPException(401, "This call is too old")
    return json.loads(payload)


def make_signature(text: str) -> str:
    secret = os.environ["SHEET_SCRIPT_SECRET"].encode()
    return hmac.new(secret, text.encode(), hashlib.sha256).hexdigest()


def worker_token() -> str:
    return make_signature("worker")


def caller(authorization: Annotated[str, Header()] = "") -> str:
    """Says who is calling, as Run_History shows it. Anybody else is refused."""
    token = authorization.removeprefix("Bearer ")
    for name, expected in (("manual", os.environ.get("SYNC_TOKEN")), ("worker", worker_token())):
        if expected and hmac.compare_digest(token.encode(), expected.encode()):
            return name
    if claims := read_github_token(token):
        # Only a run that GitHub started by itself may be called scheduled.
        return "schedule" if claims.get("event_name") == "schedule" else "by hand on GitHub"
    raise HTTPException(401, "Wrong or missing token")


def read_github_token(token: str) -> dict:
    """What GitHub says about the run that calls us. Empty if it is not our own workflow."""
    if token.count(".") != 2:
        return {}
    try:
        claims = jwt.decode(
            token,
            github_keys().get_signing_key_from_jwt(token).key,
            algorithms=["RS256"],
            audience=app_url(),
            issuer=GITHUB,
        )
    except jwt.PyJWTError:
        return {}
    ours = (claims.get("repository"), claims.get("ref")) == (TRUSTED_REPOSITORY, "refs/heads/main")
    return claims if ours else {}


@functools.cache
def github_keys() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{GITHUB}/.well-known/jwks")
