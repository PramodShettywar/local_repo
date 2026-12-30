"""Workspace tokens, rate limiting and response headers."""
import logging
import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path

from fastapi import HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.config import get_settings

log = logging.getLogger(__name__)


def _secret() -> str:
    """SECRET_KEY from the environment, or a random one kept in var/ with owner-only permissions."""
    s = get_settings()
    if s.secret_key:
        return s.secret_key
    path: Path = s.var_dir / "secret.key"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(48))
        log.warning("SECRET_KEY is not set; created %s", path)
    except FileExistsError:
        pass
    return path.read_text()


class Tokens:
    """Signed tokens that carry a random workspace id. They separate users; they do not identify a person."""

    def __init__(self):
        self.signer = URLSafeTimedSerializer(_secret(), salt="workspace")
        self.max_age = get_settings().session_max_age_days * 86400

    def issue(self) -> tuple[str, str]:
        uid = secrets.token_hex(16)
        return self.signer.dumps(uid), uid

    def read(self, token: str) -> str:
        return self.signer.loads(token, max_age=self.max_age)


class RateLimiter:
    """Sliding one-minute window per key, in memory. Suits a single API process."""

    def __init__(self):
        self.hits: dict[str, deque[float]] = {}
        self.lock = threading.Lock()

    def check(self, key: str, limit: int) -> None:
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > 10_000:  # drop idle keys so memory stays bounded
                self.hits = {k: q for k, q in self.hits.items() if q and q[-1] > now - 60}
            q = self.hits.setdefault(key, deque())
            while q and q[0] < now - 60:
                q.popleft()
            if len(q) >= limit:
                raise HTTPException(429, "Too many requests. Please wait a minute and try again.", headers={"Retry-After": str(int(61 - (now - q[0])))})
            q.append(now)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def current_user(request: Request) -> str:
    """FastAPI dependency: the workspace id from the bearer token, after rate limiting."""
    app = request.app.state
    app.limiter.check(f"ip:{client_ip(request)}", get_settings().rate_limit_per_minute)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Start a session first.")
    try:
        return app.tokens.read(token)
    except BadSignature:
        raise HTTPException(401, "The session has expired. Reload the page to start a new one.") from None


def chat_limit(request: Request, user: str) -> None:
    request.app.state.limiter.check(f"chat:{user}", get_settings().chat_rate_limit_per_minute)
