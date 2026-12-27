"""Accounts, profiles and tokens."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.domain.geo import CENTRE, locate
from app.errors import AppError
from app.models import AccessToken, User

TokenKind = Literal["web", "mcp", "agent"]
AGENT_TOKEN_MINUTES = 10
_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))
# One password check needs 64 MB on purpose. A few at a time keep a small server alive.
_hashing = BoundedSemaphore(4)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(
    db: Session,
    *,
    city: str,
    diet: str,
    allergens: list[str],
    budget: int | None = None,
    area: str = CENTRE,
    address_line: str = "",
    email: str | None = None,
    password: str | None = None,
    name: str = "",
    is_eval: bool = False,
) -> User:
    lat, lng = locate(city, area)
    password_hash = None
    if password:
        with _hashing:
            password_hash = _hasher.hash(password)
    user = User(
        email=email.lower() if email else None,
        password_hash=password_hash,
        name=name,
        is_eval=is_eval,
        city=city,
        area=area,
        address_line=address_line,
        lat=lat,
        lng=lng,
        diet=diet,
        allergens=allergens,
        budget=budget,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("EMAIL_TAKEN", "An account with this email already exists.") from exc
    return user


def check_password(db: Session, email: str, password: str) -> User:
    user = db.scalars(select(User).where(User.email == email.lower())).one_or_none()
    db.commit()  # give the database connection back while this login waits for its turn
    # Always run one hash check, so response time does not reveal which emails exist.
    stored = user.password_hash if user and user.password_hash else _DUMMY_HASH
    try:
        with _hashing:
            _hasher.verify(stored, password)
    except VerificationError:
        user = None
    if user is None:
        raise AppError("BAD_LOGIN", "The email or password is not correct.", 401)
    return user


def issue_token(db: Session, user: User, kind: TokenKind, label: str = "") -> str:
    """Return a new token. The plain value is shown once and never stored."""
    settings = get_settings()
    lifetime = {
        "web": timedelta(days=settings.session_days),
        "mcp": timedelta(days=settings.mcp_token_days),
        "agent": timedelta(minutes=AGENT_TOKEN_MINUTES),
    }[kind]
    token = f"twg_{kind}_{secrets.token_urlsafe(32)}"
    now = datetime.now(UTC)
    # Old tokens of this user are of no use, so do not let them pile up.
    db.execute(
        delete(AccessToken).where(AccessToken.user_id == user.id, AccessToken.expires_at < now)
    )
    db.add(
        AccessToken(
            user_id=user.id,
            kind=kind,
            label=label,
            token_hash=_digest(token),
            expires_at=now + lifetime,
        )
    )
    db.commit()
    return token


def find_token(db: Session, token: str, *kinds: TokenKind) -> AccessToken | None:
    return db.scalars(
        select(AccessToken).where(
            AccessToken.token_hash == _digest(token),
            AccessToken.kind.in_(kinds),
            AccessToken.revoked_at.is_(None),
            AccessToken.expires_at > datetime.now(UTC),
        )
    ).one_or_none()


def list_mcp_tokens(db: Session, user: User) -> list[AccessToken]:
    return list(
        db.scalars(
            select(AccessToken)
            .where(
                AccessToken.user_id == user.id,
                AccessToken.kind == "mcp",
                AccessToken.revoked_at.is_(None),
                AccessToken.expires_at > datetime.now(UTC),
            )
            .order_by(AccessToken.created_at.desc())
        )
    )


def revoke_token(db: Session, user: User, token_id: str) -> None:
    row = db.get(AccessToken, token_id)
    if row is None or row.user_id != user.id:
        raise AppError("TOKEN_NOT_FOUND", "No such token was found.", 404)
    row.revoked_at = datetime.now(UTC)
    db.commit()


def delete_token(db: Session, token: str) -> None:
    db.execute(delete(AccessToken).where(AccessToken.token_hash == _digest(token)))
    db.commit()
