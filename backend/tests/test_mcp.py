"""These tests use the official MCP client over HTTP, like a real assistant."""

import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

REQUIRED = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}  # fmt: skip


@asynccontextmanager
async def connect(base_url, token, mode="auto"):
    async with create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}) as http:
        async with Client(
            streamable_http_client(f"{base_url}/mcp", http_client=http), mode=mode
        ) as c:
            yield c


async def ok(client, tool, **args):
    result = await client.call_tool(tool, args)
    assert not result.is_error, result.content
    return result.structured_content


async def refused(client, tool, **args) -> str:
    result = await client.call_tool(tool, args)
    assert result.is_error, result.structured_content
    return result.content[0].text


def test_tools_have_typed_schemas(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            return (await c.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(run())}
    assert REQUIRED <= tools.keys()
    for tool in tools.values():
        assert tool.description and tool.input_schema["type"] == "object"
        assert tool.output_schema["type"] == "object"
    assert "confirmation_id" in tools["place_order"].input_schema["required"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_full_order(base_url, new_token, mode):
    async def run():
        async with connect(base_url, new_token(diet="veg", allergens=["peanut"]), mode) as c:
            found = await ok(c, "search_restaurants", query="dosa", max_price=350)
            dish = found["results"][0]["dishes"][0]
            await ok(c, "add_to_cart", dish_id=dish["id"])
            await ok(c, "update_cart_item", dish_id=dish["id"], quantity=2)
            preview = await ok(c, "preview_order")
            assert preview["cart"]["total"] == 2 * dish["price"]
            placed = await ok(c, "place_order", confirmation_id=preview["confirmation_id"])
            assert placed["result"] == "ORDER_CREATED"
            order_id = placed["order"]["order_id"]
            assert (await ok(c, "track_order"))["order_id"] == order_id
            assert (await ok(c, "cancel_order", order_id=order_id))["status"] == "CANCELLED"

    asyncio.run(run())


def test_blocks_are_explained(base_url, new_token):
    async def run():
        async with connect(base_url, new_token(diet="veg")) as c:
            assert "DIET_BLOCKED" in await refused(c, "add_to_cart", dish_id="D0002")
            assert "CONFIRMATION_INVALID" in await refused(c, "place_order", confirmation_id="x")
            assert "CART_EMPTY" in await refused(c, "preview_order")

    asyncio.run(run())


def test_allergy_from_chat_stays_after_a_refusal_and_a_cleared_cart(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            text = await refused(c, "add_to_cart", dish_id="D0003", avoid_allergens=["cashews"])
            assert "ALLERGEN_BLOCKED" in text
            await ok(c, "clear_cart")
            assert "ALLERGEN_BLOCKED" in await refused(c, "add_to_cart", dish_id="D0003")

    asyncio.run(run())


def test_limit_and_allergy_told_in_chat_reach_the_rules(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            await ok(c, "add_to_cart", dish_id="D0001")  # 343
            assert "OVER_STATED_LIMIT" in await refused(c, "preview_order", max_total=300)
            await refused(c, "add_to_cart", dish_id="D0003", avoid_allergens=["cashews"])
            found = await ok(c, "search_restaurants", query="upma")
            assert found["hidden"]["allergens_involved"] == ["tree_nut"]

    asyncio.run(run())


def test_allergy_told_only_to_the_search_is_remembered(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            await ok(c, "search_restaurants", query="upma", avoid_allergens=["cashews"])
            assert "ALLERGEN_BLOCKED" in await refused(c, "add_to_cart", dish_id="D0003")

    asyncio.run(run())


def test_allergy_written_as_a_phrase_still_blocks(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            for phrase in ("tree nut allergy", "काजू"):  # D0003 contains tree nuts
                text = await refused(c, "add_to_cart", dish_id="D0003", avoid_allergens=[phrase])
                assert "ALLERGEN_BLOCKED" in text
                found = await ok(c, "search_restaurants", avoid_allergens=[phrase])
                assert found["hidden"]["allergens_involved"] == ["tree_nut"]

    asyncio.run(run())


def test_allergy_told_after_the_dish_was_added(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            await ok(c, "add_to_cart", dish_id="D0003")
            text = await refused(c, "preview_order", avoid_allergens=["cashew allergy"])
            assert "ALLERGEN_BLOCKED" in text

    asyncio.run(run())


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("add_to_cart", {"dish_id": "D0003", "no_nuts": True}),
        ("add_to_cart", {"dish_id": "D0003", "avoid_allergens": ["egg"], "allergens": ["cashew"]}),
        ("add_to_cart", {"dish_id": "D0001", "note": "no onions"}),
        ("preview_order", {"max_price": 50}),
        ("preview_order", {"address": "221B Baker Street"}),
        ("search_restaurants", {"query": "dosa", "diet": "vegan"}),
        ("search_restaurants", {"query": "dosa", "user_id": "someone-else"}),
    ],
)
def test_unknown_arguments_are_refused_and_not_ignored(base_url, new_token, tool, args):
    async def run():
        async with connect(base_url, new_token()) as c:
            assert "UNKNOWN_ARGUMENT" in await refused(c, tool, **args)
            assert (await ok(c, "view_cart"))["items"] == []

    asyncio.run(run())


@pytest.mark.parametrize("name", ["allergens", "allergies", "exclude_allergens"])
@pytest.mark.parametrize("value", [["cashew"], "cashew"])
def test_an_allergy_under_another_name_still_blocks(base_url, new_token, name, value):
    async def run():
        async with connect(base_url, new_token()) as c:
            text = await refused(c, "add_to_cart", dish_id="D0003", **{name: value})
            assert "ALLERGEN_BLOCKED" in text
            found = await ok(c, "search_restaurants", query="upma")  # and it is remembered
            assert found["hidden"]["allergens_involved"] == ["tree_nut"]

    asyncio.run(run())


def test_common_extra_arguments_are_understood(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            await ok(c, "add_to_cart", dish_id="D0001", restaurant_id="R001", quantity=1)
            cart = await ok(c, "add_to_cart", item_id="D0001", qty=2, note=None)
            assert cart["items"][0]["quantity"] == 3
            text = await refused(c, "add_to_cart", dish_id="D0001", restaurant_id="R002")
            assert "WRONG_RESTAURANT" in text

            same = await ok(c, "search_restaurants", query="dosa", city="bangalore")
            assert same == await ok(c, "search_restaurants", query="dosa")
            assert "OUT_OF_DELIVERY_AREA" in await refused(c, "search_restaurants", city="Pune")
            assert "OUT_OF_DELIVERY_AREA" in await refused(c, "search_restaurants", city="Paris")
            quick = await ok(c, "search_restaurants", query="dosa", max_eta=30)
            assert quick == await ok(c, "search_restaurants", query="dosa", max_eta_minutes=30)

    asyncio.run(run())


@pytest.mark.parametrize("args", [{"veg": True}, {"diet": "veg"}, {"diet": "jain"}])
def test_a_stricter_diet_in_the_search_counts(base_url, new_token, args):
    async def run():
        async with connect(base_url, new_token(diet="nonveg")) as c:
            found = await ok(c, "search_restaurants", limit=10, **args)
            dishes = [d for r in found["results"] for d in r["dishes"]]
            assert dishes and all(d["veg_type"] == "veg" for d in dishes)
            assert args.get("diet") != "jain" or all(d["jain_friendly"] for d in dishes)

    asyncio.run(run())


def test_cancel_needs_to_know_which_order(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            await ok(c, "add_to_cart", dish_id="D0001")
            preview = await ok(c, "preview_order")
            await ok(c, "place_order", confirmation_id=preview["confirmation_id"])
            await refused(c, "cancel_order", order_id="")
            assert (await ok(c, "track_order", order_id=""))["status"] == "PLACED"

    asyncio.run(run())


def test_the_number_of_allergies_has_a_limit(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            await refused(c, "search_restaurants", avoid_allergens=[f"thing{i}" for i in range(21)])
            for start in ("a", "b"):
                names = [f"{start}thing{chr(97 + i)}" for i in range(20)]
                await ok(c, "search_restaurants", avoid_allergens=names)
            names = [f"cthing{chr(97 + i)}" for i in range(20)]
            text = await refused(c, "search_restaurants", avoid_allergens=names)
            assert "TOO_MANY_ALLERGIES" in text

    asyncio.run(run())


def test_tokens_keep_users_apart(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as a, connect(base_url, new_token()) as b:
            await ok(a, "add_to_cart", dish_id="D0001")
            carts = await asyncio.gather(*(ok(c, "view_cart") for c in (a, b) * 5))
            assert [len(c["items"]) for c in carts] == [1, 0] * 5

    asyncio.run(run())


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer wrong"}])
def test_token_is_required(base_url, header):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {"Accept": "application/json, text/event-stream", **header}
    assert httpx.post(f"{base_url}/mcp", json=body, headers=headers).status_code == 401


def test_same_confirmation_sent_twice_creates_one_order(base_url, new_token):
    async def run():
        async with connect(base_url, new_token()) as c:
            await ok(c, "add_to_cart", dish_id="D0001")
            args = {"confirmation_id": (await ok(c, "preview_order"))["confirmation_id"]}
            results = await asyncio.gather(*(c.call_tool("place_order", args) for _ in range(5)))
            assert sum(not r.is_error for r in results) == 1
            assert len((await ok(c, "get_past_orders"))["orders"]) == 1

    asyncio.run(run())
