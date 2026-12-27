"""Sign up, log in, profile, MCP tokens and the test-token endpoint."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AfterValidator, BaseModel, EmailStr, Field, model_validator

from app.api.deps import COOKIE, Db, RateLimit, SessionUser
from app.config import get_settings
from app.domain.food import KNOWN_ALLERGENS, normalise_allergens, normalise_diet
from app.domain.geo import AREAS, CENTRE, locate, normalise_city
from app.models import User
from app.services import users

router = APIRouter(prefix="/api")

City = Annotated[str, AfterValidator(normalise_city)]
DietName = Annotated[str, AfterValidator(normalise_diet)]
Allergens = Annotated[list[str], Field(max_length=20), AfterValidator(normalise_allergens)]
Budget = Annotated[int, Field(gt=0, le=100_000)]


class ProfileIn(BaseModel):
    city: City
    area: str = CENTRE
    address_line: str = Field(default="", max_length=200)
    diet: DietName
    allergens: Allergens = []
    budget: Budget | None = None

    @model_validator(mode="after")
    def area_is_in_city(self) -> "ProfileIn":
        locate(self.city, self.area)
        return self


class SignUpIn(ProfileIn):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="", max_length=80)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class Me(BaseModel):
    email: str | None
    name: str
    city: str
    area: str
    address_line: str
    diet: str
    allergens: list[str]
    budget: int | None


class EvalProfileIn(BaseModel):
    diet: DietName = "nonveg"
    allergens: Allergens = []
    city: City = "Bengaluru"
    budget: Budget | None = None


class TokenOut(BaseModel):
    token: str


class TokenLabel(BaseModel):
    label: str = Field(default="My assistant", max_length=60)


class TokenInfo(BaseModel):
    id: str
    label: str
    created_at: datetime
    expires_at: datetime


def _me(user: User) -> Me:
    return Me.model_validate(user, from_attributes=True)


def _start_session(db: Db, user: User, request: Request, response: Response) -> Me:
    settings = get_settings()
    response.set_cookie(
        COOKIE,
        users.issue_token(db, user, "web"),
        max_age=settings.session_days * 86400,
        httponly=True,
        secure=settings.cookie_secure or request.url.scheme == "https",
        samesite="lax",
    )
    return _me(user)


login_limit = RateLimit(calls=20, seconds=60)
# Also for each account: behind some hosts a caller can pretend to have many addresses.
account_limit = RateLimit(calls=10, seconds=300)
eval_limit = RateLimit(calls=300, seconds=60)


@router.post("/auth/signup", status_code=201, dependencies=[Depends(login_limit)])
def sign_up(body: SignUpIn, request: Request, response: Response, db: Db) -> Me:
    return _start_session(db, users.create_user(db, **body.model_dump()), request, response)


@router.post("/auth/login", dependencies=[Depends(login_limit)])
def log_in(body: LoginIn, request: Request, response: Response, db: Db) -> Me:
    account_limit.hit(body.email.lower())
    user = users.check_password(db, body.email, body.password)
    return _start_session(db, user, request, response)


@router.post("/auth/logout", status_code=204)
def log_out(request: Request, response: Response, db: Db, user: SessionUser) -> None:
    row = users.find_token(db, request.cookies[COOKIE], "web")
    if row:
        users.revoke_token(db, user, row.id)
    response.delete_cookie(COOKIE)


@router.get("/me")
def me(user: SessionUser) -> Me:
    return _me(user)


@router.put("/me")
def update_profile(body: ProfileIn, db: Db, user: SessionUser) -> Me:
    for key, value in body.model_dump().items():
        setattr(user, key, value)
    user.lat, user.lng = locate(user.city, user.area)
    db.commit()
    return _me(user)


@router.get("/tokens")
def list_tokens(db: Db, user: SessionUser) -> list[TokenInfo]:
    return [
        TokenInfo.model_validate(t, from_attributes=True) for t in users.list_mcp_tokens(db, user)
    ]


@router.post("/tokens", status_code=201)
def create_token(body: TokenLabel, db: Db, user: SessionUser) -> TokenOut:
    return TokenOut(token=users.issue_token(db, user, "mcp", body.label))


@router.delete("/tokens/{token_id}", status_code=204)
def delete_token(token_id: str, db: Db, user: SessionUser) -> None:
    users.revoke_token(db, user, token_id)


@router.get("/options")
def options() -> dict:
    """Choices for the sign-up form."""
    return {
        "areas": {city: list(areas) for city, areas in AREAS.items()},
        "allergens": KNOWN_ALLERGENS,
        "diets": ["veg", "jain", "eggetarian", "nonveg"],
    }


@router.post("/eval/token", dependencies=[Depends(eval_limit)])
def eval_token(body: EvalProfileIn, db: Db) -> TokenOut:
    """Create a fresh, empty test user and return an MCP token for it."""
    user = users.create_user(db, **body.model_dump(), is_eval=True)
    return TokenOut(token=users.issue_token(db, user, "mcp", "eval"))
