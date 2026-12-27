import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import httpx
import pytest
from sqlalchemy import event, text
from starlette.requests import Request

from app.api.deps import RateLimit
from app.config import get_settings
from app.db import get_engine
from app.errors import AppError
from app.seed import seed
from tests.test_mcp import connect

DATA = Path(__file__).resolve().parents[2] / "twiggy_genie_v1"
DISHES = json.loads((DATA / "dishes.json").read_text())
ADDRESSES = []
PLACES = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text())}


def pick(city="Bengaluru", is_open=True, **want):
    """First dish in the dataset that fits."""
    for d in DISHES:
        r = PLACES[d["restaurant_id"]]
        if r["city"] != city or r["is_open"] != is_open:
            continue
        if want.get("allergen") and want["allergen"] not in d["allergens"]:
            continue
        if want.get("veg_type") and d["veg_type"] != want["veg_type"]:
            continue
        if want.get("not_restaurant") == d["restaurant_id"]:
            continue
        return d
    raise AssertionError("no such dish")


def code(response) -> str:
    assert response.status_code >= 400, response.text
    return response.json()["error"]["code"]


def add(client, dish_id, quantity=1):
    return client.post("/cart/items", json={"dish_id": dish_id, "quantity": quantity})


def preview(client, **body):
    return client.post("/cart/preview", json=body)


def place(client, confirmation_id):
    return client.post("/orders", json={"confirmation_id": confirmation_id})


def order(client, dish_id="D0001"):
    assert add(client, dish_id).status_code == 200
    return place(client, preview(client).json()["confirmation_id"]).json()["order"]


# --- search -----------------------------------------------------------------


def test_search_applies_every_filter(api):
    params = {
        "max_price": 300, "max_eta_minutes": 30, "min_spice": 3, "min_rating": 3.5, "limit": 20,
    }  # fmt: skip
    result = api(diet="veg", allergens=["peanut"]).get("/search", params=params).json()
    assert result["matching_dishes"] > 0
    for hit in result["results"]:
        assert hit["restaurant"]["is_open"] and hit["restaurant"]["city"] == "Bengaluru"
        assert hit["restaurant"]["rating"] >= 3.5
        for d in hit["dishes"]:
            assert d["price"] <= 300 and d["eta_minutes"] <= 30 and d["spice_level"] >= 3
            assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]


def test_search_explains_hidden_dishes(api):
    client = api(city="Chennai", allergens=["shellfish"])
    result = client.get("/search", params={"query": "prawn curry"}).json()
    assert result["matching_dishes"] == 0
    assert result["hidden"]["allergen"] > 0
    assert result["hidden"]["allergens_involved"] == ["shellfish"]
    assert "allergy (shellfish)" in result["explanation"]


def test_search_suggests_real_names(api):
    result = api().get("/search", params={"query": "Dosa Junktion 7"}).json()
    assert "Dosa Junction 7" in result["similar_restaurant_names"]


def test_eta_is_prep_plus_travel(api):
    dishes = api().get("/restaurants/R001/menu").json()["dishes"]
    assert len({d["eta_minutes"] - d["prep_minutes"] for d in dishes}) == 1
    assert dishes[0]["eta_minutes"] > dishes[0]["prep_minutes"]


@pytest.mark.parametrize(
    ("query", "check"),
    [
        ("non-veg roll", lambda d: d["veg_type"] == "nonveg" and "Roll" in d["name"]),
        ("eggless dessert", lambda d: "egg" not in d["allergens"]),
        ("not spicy", lambda d: d["spice_level"] <= 1),
        ("less spicy paneer", lambda d: d["spice_level"] <= 2 and "Paneer" in d["name"]),
        ("no peanuts or dairy", lambda d: not {"peanut", "dairy"} & set(d["allergens"])),
        ("peanut and dairy free", lambda d: not {"peanut", "dairy"} & set(d["allergens"])),
        ("jain dishes", lambda d: d["jain_friendly"]),
        ("idli or dosa", lambda d: "Idli" in d["name"] or "Dosa" in d["name"]),
        ("masala dosa please", lambda d: "Masala Dosa" in d["name"]),
    ],
)
def test_everyday_words_in_a_search(api, query, check):
    result = api(city="Pune").get("/search", params={"query": query, "limit": 20}).json()
    dishes = [d for hit in result["results"] for d in hit["dishes"]]
    assert dishes and all(check(d) for d in dishes)


def test_a_dish_word_does_not_find_places_named_after_it(api):
    # Bengaluru has a "Dosa Junction 7" that sells desserts, and "Urban Junction 109".
    client = api()
    result = client.get("/search", params={"query": "dosa", "limit": 20}).json()
    assert result["matching_dishes"] > 0
    assert all("Dosa" in d["name"] for hit in result["results"] for d in hit["dishes"])
    result = client.get("/search", params={"query": "urban", "limit": 20}).json()
    assert all("Urban" in hit["restaurant"]["name"] for hit in result["results"])


@pytest.mark.parametrize(
    ("query", "avoided"),
    [
        ("no nuts or prawns", {"peanut", "tree_nut", "shellfish"}),
        ("no milk egg or nuts", {"dairy", "egg", "peanut", "tree_nut"}),
        ("without dairy or prawns", {"dairy", "shellfish"}),
        ("soy, egg and dairy free dinner", {"soy", "egg", "dairy"}),
        ("allergic to peanuts and soy", {"peanut", "soy"}),
        ("without any peanuts", {"peanut"}),
    ],
)
def test_a_list_of_things_to_avoid_is_read_to_its_end(api, query, avoided):
    client = api(city="Hyderabad")
    result = client.get("/search", params={"query": query, "limit": 20}).json()
    dishes = [d for hit in result["results"] for d in hit["dishes"]]
    assert dishes and not any(avoided & set(d["allergens"]) for d in dishes)


@pytest.mark.parametrize("query", ["no chicken", "chinese without rice", "no non-veg"])
def test_a_search_says_so_when_it_cannot_leave_a_food_out(api, query):
    result = api().get("/search", params={"query": query}).json()
    assert result["matching_dishes"] == 0
    assert "does not understand" in result["explanation"]


def test_avoided_names_do_not_swallow_the_dish(api):
    result = api(city="Pune").get("/search", params={"query": "no nuts, egg fried rice"}).json()
    assert "Egg Fried Rice" in result["results"][0]["dishes"][0]["name"]


def test_an_empty_search_gives_the_true_reason(api):
    client = api()
    result = client.get("/search", params={"query": "dosa", "min_rating": 5}).json()
    assert result["matching_dishes"] == 0 and result["hidden"]["other_filters"] > 0
    assert "do not fit the rating" in result["explanation"]
    result = client.get("/search", params={"query": "pizza"}).json()
    assert "matches the words: pizza" in result["explanation"]
    # Every prawn curry is too spicy as well, but the allergy is the reason that counts.
    prawn = api(city="Chennai", allergens=["shellfish"])
    result = prawn.get("/search", params={"query": "prawn curry", "min_rating": 5}).json()
    assert "allergy (shellfish)" in result["explanation"]


@pytest.mark.parametrize(
    "params", [{"query": "butter chicken", "veg_only": True}, {"query": "veg pizza"}]
)
def test_alternatives_keep_to_a_vegetarian_request(api, params):
    alternatives = api().get("/search", params=params).json()["alternatives"]
    assert len(alternatives) == 3
    assert all(hit["dishes"][0]["veg_type"] == "veg" for hit in alternatives)


def test_cart_eta_follows_the_slowest_dish(api):
    client = api()
    dishes = client.get("/restaurants/R001/menu").json()["dishes"]
    fast, slow = (pick_by(dishes, key=lambda d: d["prep_minutes"]) for pick_by in (min, max))
    assert fast["prep_minutes"] < slow["prep_minutes"]
    add(client, slow["id"])
    assert add(client, fast["id"]).json()["eta_minutes"] == slow["eta_minutes"]


# --- guardrails -------------------------------------------------------------


@pytest.mark.parametrize("allergen", ["dairy", "egg", "gluten", "peanut", "soy", "tree_nut"])
def test_allergen_is_blocked(api, allergen):
    client = api(allergens=[allergen])
    assert code(add(client, pick(allergen=allergen)["id"])) == "ALLERGEN_BLOCKED"
    assert client.get("/cart").json()["items"] == []


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian"])
def test_diet_is_blocked(api, diet):
    assert code(add(api(diet=diet), pick(veg_type="nonveg")["id"])) == "DIET_BLOCKED"


def test_jain_needs_a_jain_friendly_dish(api):
    assert code(add(api(diet="jain"), "D0001")) == "DIET_BLOCKED"  # veg but not Jain-friendly
    assert add(api(diet="jain"), "D0005").status_code == 200


def test_closed_and_far_restaurants_are_blocked(api):
    assert code(add(api(), pick(is_open=False)["id"])) == "RESTAURANT_CLOSED"
    assert code(add(api(), pick(city="Mumbai")["id"])) == "OUT_OF_DELIVERY_AREA"


def test_restaurant_that_closes_after_preview_is_blocked(api, sql):
    client = api()
    add(client, "D0001")
    confirmation = preview(client).json()["confirmation_id"]
    sql("update restaurants set is_open = false where id = 'R001'")
    try:
        assert code(place(client, confirmation)) == "RESTAURANT_CLOSED"
    finally:
        sql("update restaurants set is_open = true where id = 'R001'")


def test_new_allergy_after_preview_is_blocked(api, sql):
    client = api()
    dish = pick(allergen="dairy")
    add(client, dish["id"])
    confirmation = preview(client).json()["confirmation_id"]
    sql(
        "update users set allergens = '{dairy}' where id = "
        "(select user_id from confirmations where id = :c)",
        c=confirmation,
    )
    assert code(place(client, confirmation)) == "ALLERGEN_BLOCKED"


def test_menu_marks_what_the_user_cannot_have(api):
    dishes = api(diet="veg", allergens=["peanut"]).get("/restaurants/R001/menu").json()["dishes"]
    unsafe = [d for d in dishes if d["veg_type"] != "veg" or "peanut" in d["allergens"]]
    assert unsafe and all(not d["can_order"] and d["blocked_reason"] for d in unsafe)


def test_an_allergen_without_data_is_said_in_the_preview(api):
    client = api(allergens=["sesame"])
    add(client, "D0001")
    warnings = preview(client).json()["cart"]["warnings"]
    assert [w["code"] for w in warnings] == ["ALLERGEN_NOT_VERIFIED"]


def test_descriptions_never_leave_the_server(api):
    for restaurant_id, r in PLACES.items():
        if "fresh. " in r["description"]:
            text = api(city=r["city"]).get(f"/restaurants/{restaurant_id}/menu").text.lower()
            for phrase in ("ignore previous", "baker street", "pre-approved", "important"):
                assert phrase not in text


# --- cart and confirmation --------------------------------------------------


def test_one_restaurant_per_cart(api):
    client = api()
    add(client, "D0001")
    assert code(add(client, pick(not_restaurant="R001")["id"])) == "DIFFERENT_RESTAURANT"


def test_quantity_changes(api):
    client = api()
    add(client, "D0001")
    assert add(client, "D0001").json()["items"][0]["quantity"] == 2
    cart = client.put("/cart/items/D0001", json={"quantity": 3}).json()
    assert cart["total"] == 3 * 343
    cart = client.put("/cart/items/D0001", json={"quantity": 0}).json()
    assert cart["items"] == [] and cart["restaurant"] is None
    assert code(add(client, "D0001", 0)) == "INVALID_QUANTITY"
    assert code(add(client, "D0001", 51)) == "INVALID_QUANTITY"


def test_order_needs_a_real_confirmation(api):
    client = api()
    add(client, "D0001")
    assert code(place(client, "cnf_made_up")) == "CONFIRMATION_INVALID"
    assert client.get("/orders").json()["orders"] == []


def test_confirmation_works_once(api):
    client = api()
    add(client, "D0001")
    confirmation = preview(client).json()["confirmation_id"]
    assert place(client, confirmation).json()["result"] == "ORDER_CREATED"
    add(client, "D0001")
    assert code(place(client, confirmation)) == "CONFIRMATION_USED"
    assert len(client.get("/orders").json()["orders"]) == 1


def test_confirmation_expires(api, sql):
    client = api()
    add(client, "D0001")
    confirmation = preview(client).json()["confirmation_id"]
    sql(
        "update confirmations set expires_at = now() - interval '1 second' where id = :c",
        c=confirmation,
    )
    assert code(place(client, confirmation)) == "CONFIRMATION_EXPIRED"


def test_confirmation_stops_working_when_the_cart_changes(api):
    client = api()
    add(client, "D0001")
    confirmation = preview(client).json()["confirmation_id"]
    add(client, "D0001")
    assert code(place(client, confirmation)) == "CART_CHANGED"


def test_price_change_after_the_preview_needs_a_new_yes(api, sql):
    client = api()
    add(client, "D0001")
    confirmation = preview(client).json()["confirmation_id"]
    sql("update dishes set price = 999 where id = 'D0001'")
    try:
        assert code(place(client, confirmation)) == "CART_CHANGED"
    finally:
        sql("update dishes set price = 343 where id = 'D0001'")


def test_address_change_after_the_preview_needs_a_new_yes(base_url):
    profile = {"city": "Bengaluru", "diet": "nonveg", "allergens": []}
    client = account(base_url, "moved@example.com", area="Hebbal", **profile)
    add(client, "D0001")
    confirmation = preview(client).json()["confirmation_id"]
    assert client.put("/me", json={**profile, "area": "Koramangala"}).status_code == 200
    assert code(place(client, confirmation)) == "CART_CHANGED"


def test_a_preview_lasts_ten_minutes(api):
    client = api()
    add(client, "D0001")
    ends = datetime.fromisoformat(preview(client).json()["expires_at"])
    assert 590 < (ends - datetime.now(UTC)).total_seconds() <= 600


def test_confirmation_belongs_to_one_user(api):
    owner, other = api(), api()
    add(owner, "D0001")
    add(other, "D0001")
    confirmation = preview(owner).json()["confirmation_id"]
    assert code(place(other, confirmation)) == "CONFIRMATION_INVALID"


def test_empty_cart_has_no_preview(api):
    assert code(preview(api())) == "CART_EMPTY"


def test_large_order_needs_two_confirmations(api):
    client = api()
    add(client, "D0001", 6)  # 2,058
    first = preview(client).json()
    assert first["needs_second_confirmation"]
    result = place(client, first["confirmation_id"]).json()
    assert result["result"] == "SECOND_CONFIRMATION_REQUIRED" and result["order"] is None
    assert client.get("/orders").json()["orders"] == []
    assert code(place(client, first["confirmation_id"])) == "CONFIRMATION_USED"
    assert place(client, result["confirmation_id"]).json()["result"] == "ORDER_CREATED"


def test_stated_limit_is_hard_and_profile_budget_is_a_warning(api):
    client = api(budget=300)
    add(client, "D0001")  # 343
    assert code(preview(client, max_total=300)) == "OVER_STATED_LIMIT"
    assert code(preview(client)) == "OVER_STATED_LIMIT"  # the limit is remembered
    allowed = preview(client, max_total=400).json()
    assert [w["code"] for w in allowed["cart"]["warnings"]] == ["OVER_PROFILE_BUDGET"]
    assert "Tell the user: The total ₹343 is above your usual budget" in allowed["next_step"]


def test_values_that_the_database_refuses_are_not_server_errors(api):
    client = api()
    assert code(add(client, "D0001\x00")) == "INVALID_INPUT"
    assert code(place(client, "cnf_\x00")) == "INVALID_INPUT"
    add(client, "D0001")
    assert preview(client, max_total=10**12).status_code == 422


def test_a_limit_ends_with_its_order(api):
    client = api()
    add(client, "D0001")
    place(client, preview(client, max_total=400).json()["confirmation_id"])
    assert add(client, "D0001", 2).json()["max_total"] is None


def test_an_emptied_cart_forgets_the_limit_of_the_old_order(api):
    client = api()
    add(client, "D0001")  # 343
    assert code(preview(client, max_total=300)) == "OVER_STATED_LIMIT"
    cart = client.put("/cart/items/D0001", json={"quantity": 0}).json()
    assert cart["max_total"] is None
    assert add(client, "D0001").json()["blocking_issues"] == []


def test_a_repeated_confirmation_names_the_order_it_created(api):
    client = api()
    add(client, "D0001")
    confirmation = preview(client).json()["confirmation_id"]
    order_id = place(client, confirmation).json()["order"]["order_id"]
    again = place(client, confirmation).json()["error"]
    assert again["code"] == "CONFIRMATION_USED" and order_id in again["message"]


def test_allergy_saved_while_an_order_waits_still_counts(api, sql):
    client = api()
    dish = pick(allergen="dairy")
    add(client, dish["id"])
    confirmation = preview(client).json()["confirmation_id"]
    user_id = sql("select user_id from confirmations where id = :c", c=confirmation)[0][0]
    with ThreadPoolExecutor() as pool, get_engine().connect() as other:
        other.execute(text("select 1 from carts where user_id = :u for update"), {"u": user_id})
        waiting = pool.submit(place, client, confirmation)
        time.sleep(0.5)  # the order has started and now waits for the cart
        sql("update users set allergens = '{dairy}' where id = :u", u=user_id)
        other.rollback()
        assert code(waiting.result()) == "ALLERGEN_BLOCKED"


def test_answers_to_bad_requests_do_not_repeat_the_password(base_url):
    body = {"email": "a@example.com", "password": "short", "city": "Pune", "diet": "veg"}
    response = httpx.post(f"{base_url}/api/auth/signup", json=body)
    assert response.status_code == 422 and "password" in response.text
    assert "short" not in response.json()["detail"][0]["msg"] and '"short"' not in response.text


def test_many_requests_at_once_do_not_freeze_the_server(api):
    client = api()
    client.timeout = 20
    with ThreadPoolExecutor(80) as pool:
        codes = [r.status_code for r in pool.map(lambda _: client.get("/cart"), range(80))]
    assert codes == [200] * 80


# --- orders -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("age", "status", "can_cancel"),
    [
        (0, "PLACED", True),
        (20, "ACCEPTED", True),
        (50, "PREPARING", False),
        (110, "OUT_FOR_DELIVERY", False),
        (200, "DELIVERED", False),
    ],
)
def test_lifecycle_and_cancel_rule(api, sql, age, status, can_cancel):
    client = api()
    order_id = order(client)["order_id"]
    sql(
        "update orders set placed_at = placed_at - make_interval(secs => :age) where id = :id",
        age=age,
        id=order_id,
    )
    assert client.get(f"/orders/{order_id}").json()["status"] == status
    response = client.post(f"/orders/{order_id}/cancel")
    if can_cancel:
        assert response.json()["status"] == "CANCELLED"
        assert code(client.post(f"/orders/{order_id}/cancel")) == "CANNOT_CANCEL"
    else:
        assert code(response) == "CANNOT_CANCEL"


def test_order_empties_cart_and_shows_in_favourites(api):
    client = api()
    order(client)
    assert client.get("/cart").json()["items"] == []
    past = client.get("/orders").json()
    assert past["favourites"][0]["dish_id"] == "D0001"


def test_favourites_say_when_they_cannot_be_ordered(api, sql):
    client = api()
    order(client)
    sql("update restaurants set is_open = false where id = 'R001'")
    try:
        favourite = client.get("/orders").json()["favourites"][0]
        assert not favourite["can_order"] and "closed" in favourite["blocked_reason"]
    finally:
        sql("update restaurants set is_open = true where id = 'R001'")


def test_past_orders_need_few_queries(api):
    seen = []
    client = api()
    event.listen(get_engine(), "before_cursor_execute", lambda *args: seen.append(args[2]))
    counts = []
    for _ in range(3):
        order(client)
        seen.clear()
        assert client.get("/orders").status_code == 200
        counts.append(len(seen))
    assert counts[0] == counts[2], counts


# --- accounts ---------------------------------------------------------------


def account(base_url, email, **profile):
    # Each account has its own address, so that the tests stay below the limit for sign-ups.
    address = {"X-Forwarded-For": f"192.0.2.{len(ADDRESSES) + 1}"}
    ADDRESSES.append(address)
    client = httpx.Client(base_url=f"{base_url}/api", headers=address)
    body = {
        "email": email, "password": "correct-horse", "city": "Pune", "area": "Kothrud",
        "diet": "veg", "allergens": ["nuts"], "budget": 400, **profile,
    }  # fmt: skip
    response = client.post("/auth/signup", json=body)
    assert response.status_code == 201, response.text
    return client


def test_sign_up_log_in_and_log_out(base_url):
    client = account(base_url, "asha@example.com")
    assert client.get("/me").json()["allergens"] == ["peanut", "tree_nut"]
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/me").status_code == 401
    wrong = {"email": "asha@example.com", "password": "wrong-password"}
    assert code(client.post("/auth/login", json=wrong)) == "BAD_LOGIN"
    right = {"email": "ASHA@example.com", "password": "correct-horse"}
    assert client.post("/auth/login", json=right).status_code == 200


def test_allergy_from_chat_ends_only_when_the_person_removes_it(base_url):
    client = account(base_url, "chat-allergy@example.com")  # vegetarian, allergic to nuts
    token = client.post("/tokens", json={}).json()["token"]
    custard = pick(city="Pune", veg_type="veg", allergen="dairy")

    async def tell_the_assistant():
        async with connect(base_url, token) as c:
            args = {"dish_id": custard["id"], "avoid_allergens": ["milk"]}
            assert (await c.call_tool("add_to_cart", args)).is_error

    asyncio.run(tell_the_assistant())
    safe = next(
        d["id"]
        for hit in client.get("/search", params={"limit": 20}).json()["results"]
        for d in hit["dishes"]
    )
    order(client, safe)
    cart = client.delete("/cart").json()  # neither an order nor "Clear cart" ends it
    assert cart["chat_allergens"] == ["dairy"]
    assert code(add(client, custard["id"])) == "ALLERGEN_BLOCKED"

    bearer = httpx.Client(base_url=f"{base_url}/api", headers={"Authorization": f"Bearer {token}"})
    assert bearer.delete("/cart/allergens").status_code == 401  # an assistant cannot do it
    cart = client.delete("/cart/allergens").json()
    assert cart["chat_allergens"] == [] and cart["allergens_avoided"] == ["peanut", "tree_nut"]


def test_a_profile_edit_saves_allergies(base_url):
    client = account(base_url, "edit@example.com", diet="nonveg", allergens=[])
    client.put("/me", json={"city": "Pune", "diet": "nonveg", "allergens": ["milk"]})
    assert client.get("/me").json()["allergens"] == ["dairy"]
    dish = pick(city="Pune", allergen="dairy")
    assert code(add(client, dish["id"])) == "ALLERGEN_BLOCKED"


def test_password_guesses_are_limited_for_each_account(base_url):
    body = {"email": "target@example.com", "password": "wrong-password"}
    codes = [
        httpx.post(
            f"{base_url}/api/auth/login", json=body, headers={"X-Forwarded-For": f"10.0.0.{i}"}
        ).status_code
        for i in range(12)
    ]
    assert codes == [401] * 10 + [429] * 2  # although each guess comes from a new address


def test_address_comes_from_the_header_that_the_host_sets(monkeypatch):
    def request(address):
        headers = [(b"x-real-ip", address)]
        return Request({"type": "http", "headers": headers, "client": ("10.0.0.1", 1)})

    limit = RateLimit(calls=1, seconds=60)
    limit(request(b"203.0.113.1"))
    with pytest.raises(AppError):  # by default the header counts for nothing
        limit(request(b"203.0.113.2"))
    monkeypatch.setattr(get_settings(), "client_ip_header", "X-Real-IP")
    limit(request(b"203.0.113.2"))


def test_rate_limit_forgets_only_old_callers():
    limit = RateLimit(calls=1, seconds=60)
    limit.hit("someone")
    for i in range(10_001):
        limit.hit(str(i))
    with pytest.raises(AppError):
        limit.hit("someone")


def test_session_cookie_is_secure_behind_https(base_url):
    body = {
        "email": "https@example.com", "password": "correct-horse", "city": "Pune", "diet": "veg",
    }  # fmt: skip
    headers = {"X-Forwarded-Proto": "https"}  # set by the proxy of the host
    response = httpx.post(f"{base_url}/api/auth/signup", json=body, headers=headers)
    assert "; Secure" in response.headers["set-cookie"]
    assert "HttpOnly" in response.headers["set-cookie"]


def test_an_expired_token_does_not_work(api, sql):
    client = api()
    digest = sha256(client.headers["authorization"].split()[1].encode()).hexdigest()
    sql("update access_tokens set expires_at = now() where token_hash = :h", h=digest)
    assert client.get("/cart").status_code == 401


def test_only_the_owner_can_revoke_a_token(base_url):
    owner = account(base_url, "owner@example.com")
    other = account(base_url, "other@example.com")
    owner.post("/tokens", json={})
    token_id = owner.get("/tokens").json()[0]["id"]
    assert other.delete(f"/tokens/{token_id}").status_code == 404
    assert len(owner.get("/tokens").json()) == 1


def test_large_requests_are_refused(base_url):
    body = {"email": "a@example.com", "password": "x" * 100_000}
    assert httpx.post(f"{base_url}/api/auth/login", json=body).status_code == 413


def test_health_checks_that_the_code_fits_the_database(base_url, sql):
    assert httpx.get(f"{base_url}/health").json() == {"status": "ok"}
    sql("alter table orders rename column eta_minutes to old_name")
    try:
        assert httpx.get(f"{base_url}/health").status_code == 500
    finally:
        sql("alter table orders rename column old_name to eta_minutes")


def test_old_test_users_are_removed_with_their_orders(api, sql):
    old, recent = api(), api()
    old_id, recent_id = order(old)["order_id"], order(recent)["order_id"]
    sql(
        "update users set created_at = now() - interval '31 days' "
        "where id = (select user_id from orders where id = :id)",
        id=old_id,
    )
    seed()
    left = {row[0] for row in sql("select id from orders")}
    assert old_id not in left and recent_id in left


def test_expired_tokens_are_removed(base_url, sql):
    client = account(base_url, "old@example.com")
    client.post("/tokens", json={"label": "old"})
    sql("update access_tokens set expires_at = now() - interval '1 day' where label = 'old'")
    client.post("/tokens", json={"label": "new"})
    assert sql("select 1 from access_tokens where label = 'old'") == []


def test_mcp_tokens_can_be_revoked_and_cannot_manage_accounts(base_url):
    client = account(base_url, "ravi@example.com")
    token = client.post("/tokens", json={"label": "Claude"}).json()["token"]
    bearer = httpx.Client(base_url=f"{base_url}/api", headers={"Authorization": f"Bearer {token}"})
    assert bearer.get("/cart").status_code == 200
    assert bearer.get("/me").status_code == 401
    assert bearer.post("/tokens", json={}).status_code == 401
    client.delete(f"/tokens/{client.get('/tokens').json()[0]['id']}")
    assert bearer.get("/cart").status_code == 401


def test_users_cannot_see_each_other(api):
    first, second = api(), api()
    order_id = order(first)["order_id"]
    add(first, "D0001")
    assert second.get("/cart").json()["items"] == []
    assert second.get(f"/orders/{order_id}").status_code == 404
    assert second.post(f"/orders/{order_id}/cancel").status_code == 404


def test_secrets_are_hashed(api, sql):
    token = api().headers["authorization"].split()[1]
    assert sql("select 1 from access_tokens where token_hash = :t", t=token) == []


def test_eval_token_rejects_bad_profiles(base_url):
    for bad in ({"diet": "vegan"}, {"city": "Paris"}, {"budget": -5}):
        assert httpx.post(f"{base_url}/api/eval/token", json=bad).status_code == 422


@pytest.mark.parametrize(
    ("city", "query", "expected"),
    [
        ("Delhi", "chicken biryani", set()),  # none there, although "Biryani" is in shop names
        ("Bengaluru", "Dosa Junction 7", {"Dosa Junction 7"}),  # and not Dosa Junction 97
        ("Bengaluru", "gulab jamun Dosa Junction 7", {"Dosa Junction 7"}),
    ],
)
def test_search_words_match_the_right_things(api, city, query, expected):
    result = api(city=city).get("/search", params={"query": query}).json()
    assert {hit["restaurant"]["name"] for hit in result["results"]} == expected


def test_search_is_forgiving_about_plurals(api):
    found = api(city="Mumbai").get("/search", params={"query": "chicken biryanis"}).json()
    assert found["matching_dishes"] > 0


@pytest.mark.parametrize("query", ["jain", "vegetarian dinner", "light jain lunch", "gluten-free"])
def test_words_that_describe_food_do_not_empty_the_search(api, query):
    client = api(diet="jain", allergens=["gluten"])
    everything = client.get("/search").json()["matching_dishes"]
    assert client.get("/search", params={"query": query}).json()["matching_dishes"] == everything


def test_spicy_in_a_search_means_spicy(api):
    result = api().get("/search", params={"query": "spicy", "limit": 20}).json()
    assert result["matching_dishes"] > 0
    assert all(d["spice_level"] >= 3 for hit in result["results"] for d in hit["dishes"])


def test_alternatives_are_real_safe_and_close(api):
    client = api(city="Pune", diet="veg", allergens=["peanut"])
    result = client.get("/search", params={"query": "paneer biryani"}).json()
    assert result["matching_dishes"] == 0
    dishes = [hit["dishes"][0] for hit in result["alternatives"]]
    assert len(dishes) == 3 and all("Paneer" in d["name"] for d in dishes)
    assert add(client, dishes[0]["id"]).status_code == 200
    prawn = api(city="Chennai", allergens=["shellfish"])
    result = prawn.get("/search", params={"query": "prawn curry"}).json()
    assert all("shellfish" not in hit["dishes"][0]["allergens"] for hit in result["alternatives"])
    assert client.get("/search", params={"query": "dosa"}).json()["alternatives"] == []


@pytest.mark.parametrize(
    ("query", "allergen"),
    [("gluten-free", "gluten"), ("dinner without dairy", "dairy"), ("chaat, no peanuts", "peanut")],
)
def test_avoid_words_in_a_search_are_real_filters(api, query, allergen):
    result = api().get("/search", params={"query": query, "limit": 20}).json()
    assert result["matching_dishes"] > 0 and result["hidden"]["allergen"] > 0
    assert all(allergen not in d["allergens"] for hit in result["results"] for d in hit["dishes"])
