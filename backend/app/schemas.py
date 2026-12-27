"""Typed outputs shared by the REST API and the MCP tools."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

OrderStatus = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]


class RestaurantInfo(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int = Field(description="1 (low cost) to 4 (premium)")
    open_hours: str = Field(description="Information only; is_open decides if it takes orders")
    is_open: bool
    summary: str = Field(description="Built by Twiggy from verified fields")


class DishInfo(BaseModel):
    id: str
    name: str
    price: int = Field(description="Rupees")
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    allergens: list[str]
    rating: float
    prep_minutes: int
    eta_minutes: int | None = Field(description="Prep plus travel time; null if not deliverable")


class MenuDish(DishInfo):
    can_order: bool
    blocked_reason: str | None = None


class RestaurantHit(BaseModel):
    restaurant: RestaurantInfo
    dishes: list[DishInfo]


class HiddenMatches(BaseModel):
    """Dishes that matched the request but were left out, so the assistant can explain why."""

    allergen: int = 0
    allergens_involved: list[str] = []
    diet: int = 0
    closed_restaurant: int = 0
    over_price: int = 0
    too_slow: int = 0
    other_filters: int = Field(default=0, description="Left out by min_rating, spice or veg_only")


class SearchResult(BaseModel):
    results: list[RestaurantHit]
    matching_dishes: int
    hidden: HiddenMatches
    alternatives: list[RestaurantHit] = Field(
        default=[],
        description="Safe dishes closest to the request, only if nothing matched. They are "
        "substitutes: offer them, but do not add one until the user agrees",
    )
    explanation: str | None = Field(
        default=None, description="Why nothing was found, in plain words, when that is the case"
    )
    similar_restaurant_names: list[str] = Field(
        default=[], description="Open restaurants with a similar name, only if nothing matched"
    )


class Menu(BaseModel):
    restaurant: RestaurantInfo
    delivers_to_user: bool
    dishes: list[MenuDish]


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    veg_type: str
    spice_level: int
    allergens: list[str]


class Issue(BaseModel):
    code: str
    message: str


class CartView(BaseModel):
    restaurant: RestaurantInfo | None
    items: list[CartLine]
    total: int = Field(description="Rupees; there are no extra fees")
    eta_minutes: int | None
    allergens_avoided: list[str] = Field(description="Profile allergens plus any added in chat")
    chat_allergens: list[str] = Field(
        default=[],
        description="Those that came from the chat only. They also apply to later orders",
    )
    max_total: int | None = Field(description="Spending limit the user stated for this order")
    blocking_issues: list[Issue] = Field(description="Must be fixed before the order can go ahead")
    warnings: list[Issue] = Field(description="Tell the user about each of these")


class Preview(BaseModel):
    confirmation_id: str = Field(description="Pass to place_order only after the user says yes")
    expires_at: datetime
    cart: CartView
    deliver_to: str
    needs_second_confirmation: bool
    next_step: str


class OrderLine(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int


class StatusStep(BaseModel):
    status: OrderStatus
    at: datetime


class OrderView(BaseModel):
    order_id: str
    status: OrderStatus
    restaurant: str
    items: list[OrderLine]
    total: int
    eta_minutes: int = Field(description="Estimate given when the order was placed")
    deliver_to: str
    placed_at: datetime
    history: list[StatusStep]
    can_cancel: bool


class PlaceResult(BaseModel):
    result: Literal["ORDER_CREATED", "SECOND_CONFIRMATION_REQUIRED"]
    order: OrderView | None = None
    confirmation_id: str | None = Field(
        default=None, description="New id, given only when a second confirmation is required"
    )
    message: str


class Favourite(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    restaurant: str
    times_ordered: int
    can_order: bool
    blocked_reason: str | None = None


class PastOrders(BaseModel):
    orders: list[OrderView]
    favourites: list[Favourite]
