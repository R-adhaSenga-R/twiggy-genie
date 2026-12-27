"""REST endpoints for the web app. The rules live in app/services."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import AnyUser, Db, SessionUser
from app.schemas import CartView, Menu, OrderView, PastOrders, PlaceResult, Preview, SearchResult
from app.services import carts, catalogue, orders

router = APIRouter(prefix="/api")


class SearchQuery(BaseModel):
    query: str | None = Field(default=None, max_length=100)
    cuisine: str | None = Field(default=None, max_length=40)
    max_price: int | None = Field(default=None, gt=0, le=1_000_000)
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_eta_minutes: int | None = Field(default=None, gt=0, le=1_000)
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    veg_only: bool = False
    sort_by: catalogue.SortBy = "rating"
    limit: int = Field(default=20, ge=1, le=20)


class AddItem(BaseModel):
    dish_id: str
    quantity: int = 1


class Quantity(BaseModel):
    quantity: int


class PreviewIn(BaseModel):
    max_total: int | None = Field(default=None, gt=0, le=carts.MAX_LIMIT)


class PlaceIn(BaseModel):
    confirmation_id: str


@router.get("/search")
def search(q: Annotated[SearchQuery, Query()], db: Db, user: AnyUser) -> SearchResult:
    return catalogue.search(db, user, catalogue.SearchFilters(**q.model_dump()))


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, db: Db, user: AnyUser) -> Menu:
    return catalogue.menu(db, user, restaurant_id)


@router.get("/cart")
def view_cart(db: Db, user: AnyUser) -> CartView:
    return carts.view(db, user)


@router.post("/cart/items")
def add_item(body: AddItem, db: Db, user: AnyUser) -> CartView:
    return carts.add(db, user, body.dish_id, body.quantity)


@router.put("/cart/items/{dish_id}")
def set_quantity(dish_id: str, body: Quantity, db: Db, user: AnyUser) -> CartView:
    return carts.set_quantity(db, user, dish_id, body.quantity, by_hand=True)


@router.delete("/cart")
def clear_cart(db: Db, user: AnyUser) -> CartView:
    return carts.clear(db, user)


@router.delete("/cart/allergens")
def forget_chat_allergens(db: Db, user: SessionUser) -> CartView:
    return carts.forget_chat_allergens(db, user)


@router.post("/cart/preview")
def preview(body: PreviewIn, db: Db, user: AnyUser) -> Preview:
    return orders.preview(db, user, body.max_total)


@router.post("/orders")
def place(body: PlaceIn, db: Db, user: AnyUser) -> PlaceResult:
    return orders.place(db, user, body.confirmation_id)


@router.get("/orders")
def past_orders(db: Db, user: AnyUser) -> PastOrders:
    return orders.past_orders(db, user, limit=20)


@router.get("/orders/{order_id}")
def track(order_id: str, db: Db, user: AnyUser) -> OrderView:
    return orders.track(db, user, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, db: Db, user: AnyUser) -> OrderView:
    return orders.cancel(db, user, order_id)
