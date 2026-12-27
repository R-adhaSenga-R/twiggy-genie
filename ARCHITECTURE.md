# Twiggy Genie: architecture

> Status: built, tested and live at https://twiggy-genie-prod.up.railway.app

Twiggy Genie lets a user order food in plain language, from Twiggy's own chat or from any MCP-capable assistant. The main idea is simple: **the model suggests, the code decides.** Every safety rule lives in the commerce layer, so it holds for every client.

## 1. System overview

```
 React web app                Claude Desktop / Cursor / Inspector
 (storefront, fixed chat,                  |
  live cart panel)                         |  bearer token
      |  session cookie                    |
      v                                    v
+---------------------- FastAPI, one container ----------------------+
|  /api/*  REST        /api/chat  Genie agent        /mcp  MCP server|
|     |                     |                            |           |
|     |                     +---- MCP over HTTP -------->|           |
|     v                                                  v           |
|  +------------------ Commerce service layer --------------------+  |
|  |  search | cart | preview | orders | guardrails | ETA         |  |
|  +--------------------------------------------------------------+  |
+-------------------------------|------------------------------------+
                                v
                         Postgres (Neon)
```

- Genie is a normal MCP client. It calls the same `/mcp` endpoint as an outside assistant and has no private shortcut.
- REST and MCP are thin layers over one commerce service, so a rule is written once.

| Part | Choice |
|---|---|
| Web app | React, TypeScript, Vite |
| Backend | Python, FastAPI, official MCP Python SDK (Streamable HTTP, stateless) |
| Database | Postgres on Neon |
| Agent | Our own small tool-calling loop; model provider set in config |
| Models | Gemini free tier for development; Claude for the live app and final evals |
| Hosting | One Docker container on Railway, which does not sleep during its trial; Render as backup |

## 2. Data model

| Table | Main fields |
|---|---|
| `users` | email, password hash, city, area, lat, lng, diet, allergens, default budget (optional) |
| `access_tokens` | user, kind (web session, MCP or Genie), token hash, expiry, revoked at |
| `restaurants`, `dishes` | dataset fields, with the original ids kept |
| `carts` | user, restaurant, extra allergens, stated limit, version |
| `cart_items` | cart, dish, quantity |
| `confirmations` | id, user, cart fingerprint, total, stage (1 or 2), expiry, used at |
| `orders`, `order_items` | user, restaurant, price at order time, address, placed at, cancelled at |
| `conversations` | user, model provider, turn count, model history, confirmation ids with the turn they were issued in |
| `chat_messages` | conversation, role, text, tool trace |

Every cart, order, confirmation and chat query is filtered by the signed-in user. The user id always comes from the token or cookie, never from a tool argument.

## 3. MCP tools

| Tool | Purpose |
|---|---|
| `search_restaurants` | Search by cuisine, dish, price, rating, spice and ETA; returns only dishes that are safe for the user. If nothing matches, it gives the reason and up to three safe alternatives. Allergies sent with a search are remembered |
| `get_menu` | Menu for one restaurant, with unsafe dishes marked as blocked and the reason |
| `add_to_cart` | Add a dish; can carry extra allergens mentioned in chat |
| `view_cart` | Current cart, total and warnings |
| `preview_order` | Final check; returns the confirmation id. Accepts an optional `max_total` and allergies mentioned in chat |
| `place_order` | Needs a valid confirmation id |
| `track_order` | Order status and ETA |
| `cancel_order` | Allowed only before PREPARING |
| `update_cart_item` | Extra: change quantity; 0 removes the item |
| `clear_cart` | Extra: start again. Allergies mentioned in chat stay in force |
| `get_past_orders` | Extra: supports "my usual" |

All tools have typed input and output schemas. Errors use fixed codes such as `ALLERGEN_BLOCKED`, `DIET_BLOCKED`, `RESTAURANT_CLOSED` and `CONFIRMATION_EXPIRED`, so any model can explain them.

A tool never ignores an argument that it does not have. Without this, an assistant that sends `no_nuts` would tell the user that the allergy counts. Common other names are applied under their real name (`allergens` becomes `avoid_allergens`), and `city` and `restaurant_id` are checked against the facts. Everything else is refused.

## 4. Confirmation flow

1. `preview_order` checks the cart again and creates a confirmation id. The id lasts 10 minutes, works once, and is tied to the user and the exact cart version.
2. Any cart change makes the id invalid.
3. `place_order` repeats every check (price, diet, allergens, open status) in one database transaction, then creates the order.
   A used id names the order it created, in case the first answer was lost.
4. **Above Rs 2,000:** the first `place_order` call creates no order. It returns `SECOND_CONFIRMATION_REQUIRED` with a new id. Only a call with that second id places the order.
5. In Genie, code also requires a new user message between the preview and each `place_order` call (section 7).

**Known limit:** an MCP server cannot prove that a person said "yes" in an outside client. It can only make sure that no step is skipped. Genie closes this gap because we control its loop.

## 5. Guardrails in code

| Risk | Control |
|---|---|
| Allergen | Blocked at search, add, preview and place. No override. |
| Diet | veg: veg only. jain: veg and Jain-friendly. eggetarian: veg and egg. nonveg: all. |
| Allergen names | Every word counts, so "peanut allergy", "no milk products", "kaju" and "मूंगफली" all work. "Nuts" means peanut and tree nut. Names missing from the dataset are kept, and the preview says they cannot be verified. |
| Allergy mentioned in chat | Saved on the cart, and it also applies to later orders. It can add to the profile rules but never remove one. Only the person can end it, with "Stop checking" in the web app. |
| Limit stated in chat | No confirmation id if the total is above `max_total`. The person can raise it in the cart panel. It ends with the order. |
| Profile budget | Clear warning in the preview, not a block. |
| Large order | Second confirmation above Rs 2,000. |
| Injected text | Raw restaurant descriptions never reach the model or the web app. A summary is built from trusted fields: cuisine, city and rating. |
| Address change | No tool accepts an address. It comes only from the user's profile. |
| Another city | A restaurant can deliver only within its own city. |
| Closed restaurant | `is_open` decides. `open_hours` is shown as information only. |
| Password guessing | 10 logins in 5 minutes for each account and 20 a minute for each address. |
| Cost of the model | 20 messages a minute and 200 a day for each user, 3,000 a day for everyone, and 150 seconds for one reply. The daily numbers are settings. |
| Overload | Request size, database connections and password checks at the same time are limited. |

## 6. ETA and order status

- **ETA** = longest prep time in the cart + travel time. Travel is straight-line distance x 1.3 at 25 km/h. Users with only a city start at the city centre.
- **Status** is calculated from the time the order was placed, so no background worker is needed and a restart loses nothing. The full journey takes about 3 minutes, and the speed is a setting.
- The web app receives status changes through server-sent events.

## 7. Genie agent

- **Act** when the user gives a dish, a cuisine or a clear limit. Genie picks the best match, shows a preview and offers two alternatives.
- **Ask one question** when there is nothing to search on ("something nice") or nothing to change ("make it two" with an empty cart).
- **Never ask** for something already in the profile.
- **No exact match:** say so and offer the closest safe options.

These choices are made by the model, guided by the prompt. One edit is checked in code: a swap must bring a different dish (`app/agent/swap.py`). The menu has the same dish in several forms, and the model kept swapping "Kadai Paneer" for "Kadai Paneer (Large)", even when told not to.

Ordering is different: **code decides whether `place_order` may run** (`app/agent/consent.py`). Both rules must hold:

1. The confirmation id was issued in an earlier turn, so the user has seen the preview and replied.
2. The reply is a clear yes and nothing else, in English, Hinglish or Hindi. Every word must be a known word of agreement, so "yes tomorrow", "yes, I am allergic to nuts" and "ji nahi" do not count. This rule only refuses. If it is wrong, Genie asks again.

Other points:

- Each turn uses its own MCP token, which lasts 10 minutes and is deleted when the turn ends.
- Current facts (time, area, diet, allergies, cart, latest order) are sent with each user message. Earlier history is never changed, because both model providers return signed reasoning that must be sent back as it was.
- If a request fails, a waiting confirmation is dropped, unless the message was a plain yes. In a live test, "swap the paneer" failed because the model was busy, and the next "yes" ordered the old dish.
- A failed turn is not saved, so the history stays valid. There is one exception. If the model fails or time runs out after an order was placed or cancelled, code finishes the reply ("Your order TW... is placed.") and the turn is saved. Otherwise the user would hear "please try again" and could order twice.

**A real example.** A user set a ₹300 limit and then asked for two portions (₹544). Genie asked whether to order anyway, and the user replied "haan kar do". At first the code refused, because the new preview was made after that yes, and Genie had to ask the same question again. Now code remembers exactly which cart the question was about: dishes, prices, delivery time, allergies and warnings. If the very next message is a clear yes and nothing has changed, the order may go through. Any difference means a new question, and an order above ₹2,000 still needs its second yes.

## 8. Web app

- The storefront is in the centre, with a fixed chat window on the left and a full-size live panel on the right.
- The right panel moves from cart to preview to order tracking. The chat shows only a one-line cart bar.
- On mobile, the chat opens full screen and the cart becomes a bottom sheet.
- Tool calls appear as short lines that expand for detail.
- After a lost connection, the app reads the cart and the orders again, because the server may have finished the work.
- The "Yes, place order" button in the chat works only for the current confirmation. Any change to the cart removes it.
- Voice uses the browser's speech recognition and speech output. The words go through `/api/chat` like typed ones, so no rule is different for speech.
- Colours: off-white background, saffron for actions, deep green for safety badges.

## 9. Evals

The script runs all 40 sample intents from start to finish against the real MCP server. A scripted user replies "yes" where needed. Scoring reads the database and the tool calls; no AI judge is used. It reports task success, constraint violations, average tool calls, latency and cost. All failures are published.

The results and their limits are in the [README](README.md#evals).

**One failure and what we changed.** For "jain food, gluten free", Genie searched for the word "jain", found nothing and told the user that no restaurant could help. There were 133 suitable dishes. The search only compared words with names, and no dish is called "jain". We could have told Genie not to search that way, but any other assistant would make the same mistake. So we changed the server: words such as "jain", "spicy" and "vegetarian" now work as filters, "gluten-free" and "no peanuts" are applied as allergies, and an empty result explains why and lists safe alternatives.

**What reading the replies taught us.** The first automatic score was 46 of 46, which was wrong. The scorer checked carts and orders but not what Genie said. We added checks for the wrong language, invented dishes, missing questions, uninvited substitutes and false claims that places were closed.

**What a code review taught us.** A reviewer switched off the consent check, and the scorer still reported no violations. It looked only at the first turn. It now checks every turn: an order needs the scripted yes just before it, and one yes cannot confirm twice. It also finds unsafe suggestions, false claims about orders, budget warnings that were not passed on, and offers to save an allergy to the profile, which no tool can do. All saved runs were scored again with these rules.

Known data gaps that the agent must handle honestly:

- There is no open match for paneer biryani in Pune, or for chicken biryani in Delhi and Pune.
- Mumbai and Hyderabad have no dessert restaurant, and Hyderabad has no Chinese restaurant.
- All veg dishes in open Chinese restaurants contain soy.
- "Spice House 7" does not exist.

## 10. Decision log

| Decision | Reason | Option not chosen |
|---|---|---|
| Rules in the commerce layer | They hold for every client, even if a model is tricked | Prompt-only rules |
| Confirmation id stored in the database | It can expire, be used once and be tied to one cart | Trusting the model to ask |
| Genie uses `/mcp` over HTTP | One path to test and secure | Direct function calls |
| Own agent loop | Small, easy to explain, and code can control ordering | Agent framework |
| Distance formula for ETA | Repeatable evals, no storage limits | Google Maps live traffic |
| Personal bearer tokens | Meets the brief and works through `mcp-remote` | Full OAuth |
| One restaurant per cart | One ETA, one delivery, simple rules | Multi-restaurant carts |
| Railway for hosting | No payment card needed, no cold start during the trial | Google Cloud Run (needs a card), Render free plan (sleeps) |
| Order status from timestamps | No worker, survives restarts | Background job |
| An order needs a clear yes | The unsafe mistake is an order that nobody wanted. The safe one is a second question | Refuse only on a clear "no" |
| Chat allergies outlive the order | People stay allergic after dinner | Forget them with the cart |

## 11. Build order

1. **Day 1:** database, commerce API, MCP server, test token, safety tests, first deployment.
2. **Day 2:** Genie, web app, live tracking, first eval run.
3. **Day 3:** eval fixes, Hinglish, time-of-day suggestions, voice, deployment, documents.
