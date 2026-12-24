import json
from pathlib import Path

import httpx
import pytest

DATA = Path(__file__).resolve().parents[2] / "twiggy_genie_v1"
DISHES = json.loads((DATA / "dishes.json").read_text())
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


# --- accounts ---------------------------------------------------------------


def account(base_url, email):
    client = httpx.Client(base_url=f"{base_url}/api")
    body = {
        "email": email, "password": "correct-horse", "city": "Pune", "area": "Kothrud",
        "diet": "veg", "allergens": ["nuts"], "budget": 400,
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
