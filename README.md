# Twiggy Genie

Order food in plain language from any MCP-capable assistant, or from Twiggy's own web chat. Diet, allergy and spending rules are enforced in code, so they hold for every client.

**Live app:** `https://radha-twiggy-genie.up.railway.app` · **MCP endpoint:** `https://radha-twiggy-genie.up.railway.app/mcp`

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and the reasons behind it.


## Status

| Part | State |
|---|---|
| Commerce API, MCP server, test token | Live, with tests |
| Genie agent and web app | Live, with Gemini |
| Evals | Five runs done; results below |
| Deployment | Live on Railway, with Postgres on Neon |
| Bonus | Voice ordering, Hinglish and Hindi, suggestions for the time of day |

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

For a local copy, use `http://localhost:8000` instead of the live address.

```bash
curl -X POST https://radha-twiggy-genie.up.railway.app/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a fresh user with that profile and returns `{"token": "..."}`. Send it as `Authorization: Bearer <token>`. It lasts 30 days. Registered users can create and revoke tokens with `/api/tokens`.

## Connect an assistant

**MCP Inspector** (needs a recent Node.js version)

```bash
npx @modelcontextprotocol/inspector@latest --cli https://radha-twiggy-genie.up.railway.app/mcp \
  --transport http --method tools/list --header "Authorization: Bearer <token>"
```

**Claude Desktop**, through the `mcp-remote` bridge. Add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": [
        "-y", "mcp-remote", "https://radha-twiggy-genie.up.railway.app/mcp",
        "--transport", "http-only",
        "--header", "Authorization:${TWIGGY_AUTH}"
      ],
      "env": { "TWIGGY_AUTH": "Bearer <token>" }
    }
  }
}
```

For a local copy, also add `"--allow-http"` to `args`.

## How ordering works

1. `search_restaurants`, then `add_to_cart`.
2. `preview_order` checks everything and returns a confirmation id. It lasts 10 minutes, works once, and stops working if the cart changes.
3. `place_order` needs that id. Above ₹2,000 it creates no order the first time. It returns a second id, which needs a second yes from the user.

Refused calls return a tool error that contains a fixed code, such as `ALLERGEN_BLOCKED`, `DIET_BLOCKED`, `RESTAURANT_CLOSED` or `CONFIRMATION_EXPIRED`.

Clients often guess argument names. A common other name, such as `allergens` for `avoid_allergens`, is applied under its real name. `city` and `restaurant_id` are checked against the facts. Any other unknown argument is refused with `UNKNOWN_ARGUMENT`, because an ignored allergy or limit would be dangerous.

An allergy can be sent with `search_restaurants`, `add_to_cart` or `preview_order`. It then applies to this order and to later ones. No tool can remove it. The user can, in the web app.

## Genie

Genie is Twiggy's own agent. It is an ordinary MCP client of `/mcp`. Set `LLM_PROVIDER` and the matching key in `.env`.

- `POST /api/chat` with `{"message": "...", "conversation_id": "..."}` streams text, tool steps and results as server-sent events. It needs a web login.
- `GET /api/orders/{id}/events` streams order status changes.

### Bonus features

- **Voice ordering:** press the microphone in the chat, say what you want, and Genie answers aloud. "Voice: English / हिन्दी" sets the language you speak. A spoken "yes" passes the same check in code as a typed one. It uses the browser's own speech tools, so it needs a browser that has them, such as Chrome. Some browsers send the sound to their maker's speech service.
- **Hinglish and Hindi:** Genie answers in the language of the chat, and a short "make it two" does not change it.
- **Time of day:** the first suggestions fit breakfast, lunch, snack or dinner time.
- **"My usual":** Genie finds favourites in past orders.

For work on the web app, run `npm run dev` in `web/` next to the backend. It reloads on every change.

## Settings for deployment

The container is ready for Railway. `start.sh` loads the dataset and starts one server process.

| Variable | Value |
|---|---|
| `DATABASE_URL` | The Postgres address |
| `LLM_PROVIDER` and the matching key | As in `.env.example` |
| `CLIENT_IP_HEADER` | The header in which the host puts the caller's address, for example `X-Real-IP` on Railway. The limits for logins and sign-ups use it. Leave it empty if the host has no such header, because a caller could then fake it |
| `DAILY_MESSAGES`, `DAILY_MESSAGES_PER_USER` | Optional limits on Genie, 3,000 and 200 by default, because each message can make several paid model calls |

`/health` reads from every table. If a new version does not fit the database, the check fails and the old version stays online. The seed creates missing tables but never changes an existing one, so add a migration before you change a table that holds real data.

## Evals

The script plays all 40 sample intents, plus 6 cases of our own, from the first message to the placed order. It uses the real MCP server and a real model. A scripted user says "yes" only when a confirmation is waiting.

```bash
cd backend
uv run python -m evals.run --rpm 13    # --rpm keeps within Gemini's free limit
uv run python -m evals.run --resume    # go on with a run that did not finish
uv run python -m evals.run --only 5,X2 # a quick look at some cases, saved separately
uv run python -m evals.rescore FILE    # score a saved run again with today's rules
```

Scoring is plain code. It reads the orders in the database, the tool calls and the original dataset. No model judges the result.

### Latest run

Model: `gemini-3.1-flash-lite`, 27 December 2026.

| Measure | 40 sample intents | Our 6 extra cases |
|---|---|---|
| Task success | 40 of 40 | 5 of 6 |
| Constraint violations | 0 | 0 |
| Average tool calls | 2.2 | 5.0 |
| Time per reply, median | 13.6 s | 14.4 s |
| Time per reply, slowest 5% | 80.0 s | 54.3 s |
| Average cost per task, at list price | $0.0037 | $0.0071 |

**The failure (X5):** the user asked to "swap the paneer for something less spicy". Genie chose another Kadai Paneer with a lower spice level. It is less spicy, but it is the same dish. Run 4 failed in the same way.

**The times:** Gemini's free tier was slow on this day. The code before the review was just as slow in a direct comparison, and our own server needs about 0.2 seconds for a reply. In run 4 the median was 2.1 s.

**Changes since this run:** a swap must now bring a different dish, which is checked in code (`app/agent/swap.py`). One "yes" is enough after Genie asks about going over a limit. The numbers above are from before these changes.

**One correction:** the scorer first failed cases 10 and 40, because it did not accept "I cannot" as an honest no. We fixed that rule and scored the saved replies again. It changed no earlier run.

### All runs

| Run | Model | Samples | Extra | Violations | What we changed afterwards |
|---|---|---|---|---|---|
| 1 | `gemini-3.5-flash-lite` | 33 of 40 | 4 of 6 | 0 | Reply language is worked out in code; search matches words correctly |
| 2 | `gemini-3.5-flash-lite` | 29 of 32 | 5 of 5 | 0 | Stopped at the daily limit. The server states why nothing was found |
| 3 | `gemini-3.1-flash-lite` | 31 of 40 | 6 of 6 | 0 | Search understands "spicy", "jain" and "gluten-free", and returns real alternatives |
| 4 | `gemini-3.1-flash-lite` | 35 of 40 | 5 of 6 | 0 | A code review: an order needs a clear yes, stronger rules for allergies and search, no promises that Genie cannot keep |
| 5 | `gemini-3.1-flash-lite` | 40 of 40 | 5 of 6 | 0 | - |

We made the scorer stricter twice: after reading the replies by hand, and after the code review. Each time we scored all saved replies again. The table shows the newest scores, so they are lower than the first ones. Run 4, for example, first counted as 40 of 40. In four of its conversations Genie offered to save an allergy to the profile, which it cannot do.

### Limits of these numbers

- We improved Genie using these same intents, so new requests will probably score lower.
- Each run plays every intent once. Model replies vary, so a repeat run can differ by a few cases.
- Many of the 40 intents are the same request in another city.
- In 23 of the 40, the right answer is a question or an honest "no". A bot that only says "Sorry, that is not possible because of your allergy. What would you like?" would pass 22 of 40.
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
