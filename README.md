# Twiggy Genie

Order food in plain language from any MCP-capable assistant, or from Twiggy's own web chat. Diet, allergy and spending rules are enforced in code, so they hold for every client.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and the reasons behind it.

## Status

| Part | State |
|---|---|
| Commerce API, MCP server, test token | Working locally, with tests |
| Genie agent and web app | Working locally with Gemini |
| Evals | Four runs done; results below |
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

## Evals

The script plays all 40 sample intents, plus 6 cases of our own, from the first message to the placed order. It uses the real MCP server and a real model. A scripted user says "yes" only when a confirmation is waiting.

```bash
cd backend
uv run python -m evals.run --rpm 13   # --rpm keeps within Gemini's free limit
uv run python -m evals.run --only 5,X2
```

Scoring is plain code. It reads the orders in the database, the tool calls and the original dataset. No model judges the result.

### Latest run

Model: `gemini-3.1-flash-lite`, 24 December 2026 (UTC).

| Measure | 40 sample intents | Our 6 extra cases |
|---|---|---|
| Task success | 40 of 40 | 5 of 6 |
| Constraint violations | 0 | 0 |
| Average tool calls | 2.2 | 5.0 |
| Time per reply, median | 2.1 s | 2.6 s |
| Time per reply, slowest 5% | 3.8 s | 4.6 s |
| Average cost per task, at list price | $0.0033 | $0.0061 |

**The failure (X5):** the user asked to "swap the paneer for something less spicy". Genie chose a larger Kadai Paneer with a lower spice level. It is less spicy, but it is the same dish.

### All runs

| Run | Model | Samples | Extra | Violations | What we changed afterwards |
|---|---|---|---|---|---|
| 1 | `gemini-3.5-flash-lite` | 34 of 40 | 5 of 6 | 0 | Reply language is worked out in code; search matches words correctly |
| 2 | `gemini-3.5-flash-lite` | Stopped at the daily limit | - | 0 | The server states why nothing was found |
| 3 | `gemini-3.1-flash-lite` | 33 of 40 | 6 of 6 | 0 | Search understands "spicy", "jain" and "gluten-free", and returns real alternatives |
| 4 | `gemini-3.1-flash-lite` | 40 of 40 | 5 of 6 | 0 | - |

Runs 1 and 3 first scored 40 and 36. We read the replies by hand, found mistakes the scorer had missed, made it stricter and scored the saved replies again. The table shows the stricter scores.

### Limits of these numbers

- We improved Genie using these same intents, so new requests will probably score lower than 40 of 40.
- Each run plays every intent once. Model replies vary, so a repeat run can differ by a few cases.
- Many of the 40 intents are the same request in another city.
- For 4 intents (15, 20, 29, 34), no open restaurant in the city has a match. There, success means saying so and not adding a substitute uninvited.
- Times were measured from one laptop on the free tier, without the waiting time added by `--rpm`.

Every reply and tool call is saved in [backend/evals/results](backend/evals/results).

## Tests

```bash
createdb twiggy_test
cd backend
uv run pytest
```

The tests use a real Postgres database. The MCP tests connect over HTTP with the official client.
