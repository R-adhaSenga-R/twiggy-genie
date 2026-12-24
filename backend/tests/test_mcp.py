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
