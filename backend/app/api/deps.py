"""Who is calling, and how often."""

import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import db_session
from app.errors import AppError
from app.models import User
from app.services import users

COOKIE = "twiggy_session"
Db = Annotated[Session, Depends(db_session)]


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
    """Simple per-address limit. It is held in memory, which suits our single instance."""

    def __init__(self, calls: int, seconds: float) -> None:
        self.calls = calls
        self.seconds = seconds
        self.seen: dict[str, deque[float]] = defaultdict(deque)

    def __call__(self, request: Request) -> None:
        now = time.monotonic()
        if len(self.seen) > 10_000:
            self.seen.clear()
        recent = self.seen[request.client.host if request.client else "unknown"]
        while recent and now - recent[0] > self.seconds:
            recent.popleft()
        if len(recent) >= self.calls:
            raise AppError("TOO_MANY_REQUESTS", "Too many requests. Please wait a minute.", 429)
        recent.append(now)
