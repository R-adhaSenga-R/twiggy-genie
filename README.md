# Twiggy Genie

Order food in plain language from any MCP-capable assistant, or from Twiggy's own web chat. Diet, allergy and spending rules are enforced in code, so they hold for every client.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and the reasons behind it.

## Status

| Part | State |
|---|---|
| Commerce API, MCP server, test token | Working locally, with tests |
| Genie agent and web app | Working locally with Gemini |
| Evals | Not built yet |
| Deployment | Not done yet |

## Run it locally

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/), Node.js 22.12 or later, and Postgres.

```bash
createdb twiggy_dev
cp .env.example .env   # add a Gemini or Claude key for Genie
(cd web && npm ci && npm run build)
cd backend
uv sync
uv run python -m app.seed
uv run uvicorn app.main:app --port 8000
```

Open `http://localhost:8000` for the web app. The REST API reference is at `http://localhost:8000/docs`, and the MCP endpoint is `http://localhost:8000/mcp`.

## Get a test token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a fresh user with that profile and returns `{"token": "..."}`. Send it as `Authorization: Bearer <token>`. It lasts 30 days. Registered users can create and revoke tokens with `/api/tokens`.

## Connect an assistant

**MCP Inspector** (needs a recent Node.js version)

```bash
npx @modelcontextprotocol/inspector@latest --cli http://localhost:8000/mcp \
  --transport http --method tools/list --header "Authorization: Bearer <token>"
```

**Claude Desktop**, through the `mcp-remote` bridge. Add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": [
        "-y", "mcp-remote", "http://localhost:8000/mcp",
        "--transport", "http-only", "--allow-http",
        "--header", "Authorization:${TWIGGY_AUTH}"
      ],
      "env": { "TWIGGY_AUTH": "Bearer <token>" }
    }
  }
}
```

## How ordering works

1. `search_restaurants`, then `add_to_cart`.
2. `preview_order` checks everything and returns a confirmation id. It lasts 10 minutes, works once, and stops working if the cart changes.
3. `place_order` needs that id. Above ₹2,000 it creates no order the first time. It returns a second id, which needs a second yes from the user.

Refused calls return a tool error that contains a fixed code, such as `ALLERGEN_BLOCKED`, `DIET_BLOCKED`, `RESTAURANT_CLOSED` or `CONFIRMATION_EXPIRED`.

## Genie

Genie is Twiggy's own agent. It is an ordinary MCP client of `/mcp`. Set `LLM_PROVIDER` and the matching key in `.env`.

- `POST /api/chat` with `{"message": "...", "conversation_id": "..."}` streams text, tool steps and results as server-sent events. It needs a web login.
- `GET /api/orders/{id}/events` streams order status changes.

For work on the web app, run `npm run dev` in `web/` next to the backend. It reloads on every change.

## Tests

```bash
createdb twiggy_test
cd backend
uv run pytest
```

The tests use a real Postgres database. The MCP tests connect over HTTP with the official client.
