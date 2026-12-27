"""Who is calling, and how often."""

import time
from collections import deque
from threading import Lock
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import db_session
from app.errors import AppError
from app.models import User
from app.services import users

COOKIE = "twiggy_session"
# A request keeps its connection between two uses of the thread pool. Without a limit below the pool
# size (20), a burst of requests holds every connection and every thread, and nothing can finish.
Db = Annotated[Session, Depends(db_session, scope="function", max_concurrency=15)]


def session_user(request: Request, db: Db) -> User:
    """Web login only. Used for account pages, so an MCP token cannot manage the account."""
    row = users.find_token(db, request.cookies.get(COOKIE, ""), "web")
    if row is None:
        raise AppError("NOT_SIGNED_IN", "Please sign in.", 401)
    return db.get_one(User, row.user_id)


def any_user(request: Request, db: Db) -> User:
    """Web login or an MCP bearer token. Used for the commerce endpoints."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer":
        row = users.find_token(db, token.strip(), "mcp")
        if row is None:
            raise AppError("BAD_TOKEN", "This token is not valid or has expired.", 401)
        return db.get_one(User, row.user_id)
    return session_user(request, db)


SessionUser = Annotated[User, Depends(session_user)]
AnyUser = Annotated[User, Depends(any_user)]


class RateLimit:
    """Simple limit for each caller. It is held in memory, which suits our single instance."""

    def __init__(
        self,
        calls: int,
        seconds: float,
        message: str = "Too many requests. Please wait a few minutes.",
    ) -> None:
        self.calls = calls
        self.seconds = seconds
        self.message = message
        self.seen: dict[str, deque[float]] = {}
        self.lock = Lock()

    def hit(self, caller: str) -> None:
        now = time.monotonic()
        with self.lock:
            if len(self.seen) > 10_000:  # forget only those whose time is over
                recent_only = ((k, v) for k, v in self.seen.items() if v)
                self.seen = {k: v for k, v in recent_only if now - v[-1] <= self.seconds}
            recent = self.seen.setdefault(caller, deque())
            while recent and now - recent[0] > self.seconds:
                recent.popleft()
            if len(recent) >= self.calls:
                raise AppError("TOO_MANY_REQUESTS", self.message, 429)
            recent.append(now)

    def __call__(self, request: Request) -> None:
        """Count by address, as a FastAPI dependency."""
        header = get_settings().client_ip_header
        address = request.headers.get(header) if header else None
        self.hit(address or (request.client.host if request.client else "unknown"))
