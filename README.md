# Twiggy Genie

Order food from any AI assistant, over MCP. Built for the AccioJob India AI Open, Round 2, AI Engineer · Build track.

> A user says "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"
> in Claude, Cursor, or in Twiggy's own chat. The agent gets it right, safely, every time.

Live link: **_(added after deploy)_**
MCP endpoint: `https://<host>/mcp` · Web app: `https://<host>/`

## What is in here

| Piece | Where | What it does |
|---|---|---|
| Twiggy commerce API | `app/api.py`, `app/catalog.py`, `app/cart.py`, `app/orders.py` | restaurants, menus, carts, orders, order-status simulator, seeded from the supplied dataset |
| Twiggy MCP server | `app/mcp_server.py` | Streamable HTTP at `/mcp`, one bearer token per user, the eight tools from the brief |
| Genie web agent | `app/agent/`, `app/chat.py`, `app/static/` | streaming chat, visible tool calls, live cart panel, order tracking, same tools as MCP |
| Guardrails | `app/guardrails.py` | diet, allergens, budget caps, injected-text stripping, all in code |
| Evals | `evals/run_evals.py` | the sample intents end to end, with success, violations, tool calls, latency and cost |

## Setup

```bash
git clone <this repo> && cd twiggy-genie
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then set LLM_API_KEY
uvicorn app.main:app --reload
```

Open http://localhost:8000. The dataset (120 restaurants, 3,000 dishes) is loaded into SQLite on
first boot; delete `twiggy.db` to start clean.

The pinned `requirements.txt` was verified in a clean virtualenv: fresh install, then `pytest` - 41
passed. That is the same install the host runs.

Docker:

```bash
docker compose up --build
```

The live demo runs on Render's free plan, which spins a service down when it sits idle. The first
request after a quiet spell can take about fifty seconds while the host wakes up; every request
after that is fast. A slow first load is the host waking, not a crash.

### Environment

Everything lives in `.env.example`. The only required secret is the model key:

| Variable | Default | Meaning |
|---|---|---|
| `SECRET_KEY` | dev value | signs the bearer tokens, set a long random string in production |
| `DATABASE_URL` | `sqlite:///./twiggy.db` | Postgres also works if you prefer |
| `LLM_BASE_URL` | Gemini's OpenAI-compatible endpoint | any OpenAI-compatible chat-completions URL |
| `LLM_MODEL` | `gemini-3.5-flash` | model name for that endpoint |
| `LLM_API_KEY` | empty | the provider key |
| `SECOND_CONFIRMATION_THRESHOLD` | 2000 | orders above this need a second confirmation |
| `CONFIRMATION_TTL_MINUTES` | 10 | how long a preview stays valid |
| `DELIVERY_FEE` / `FREE_DELIVERY_ABOVE` | 29 / 499 | delivery pricing |
| `TRAVEL_MINUTES_PER_KM` | 3 | the distance half of the ETA |
| `OPEN_HOURS_ENFORCED` | false | `true` refuses orders outside a kitchen's stated hours; off, `is_open` means orderable and `outside_stated_hours` carries the clock fact |

### Test logins

- **Demo profile** button on the sign-in screen creates a throwaway user (veg, peanut allergy,
  Bengaluru, ₹500 budget) through `POST /api/eval/token` and signs in. Fastest way to try the live link.
- Or sign up with any email; the form is prefilled with `yuvaraj@example.com` / `twiggy1234`.
- For automated tests, `POST /api/eval/token` with `{"diet","allergens","city","budget"}` returns
  `{"token"}`; that token is the MCP bearer token.

```bash
curl -s -X POST https://<host>/api/eval/token -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":400}'
```

## The MCP contract

Endpoint `POST /mcp` (Streamable HTTP), header `Authorization: Bearer <token>`. A request with no token
or a bad one is refused with 401 before it reaches the MCP app (`app/mcp_auth.py`), and every tool call
then resolves the user from that token.

| Tool | Arguments | Returns |
|---|---|---|
| `search_restaurants` | `query? cuisine? max_price? min_rating? max_eta_minutes? city? open_only? limit?` | restaurants with ETA, distance, cheapest allowed dish |
| `get_menu` | `restaurant_id, max_price?, only_allowed?` | dishes with `allowed_for_you` and `blocked_reason` |
| `add_to_cart` | `dish_id, quantity?` | cart with totals |
| `view_cart` | – | cart with totals |
| `preview_order` | `max_total?` | `confirmation_id`, total, ETA, warnings |
| `place_order` | `confirmation_id, confirm_above_2000?` | the order |
| `track_order` | `order_id` | status, minutes remaining, timeline |
| `cancel_order` | `order_id` | the cancelled order |

Every tool publishes a typed JSON input schema and a typed output schema (`app/tool_schemas.py`), so a
client knows the shape before it calls.

Business refusals come back as `{"ok": false, "error": {"code", "message", "hint?"}}` rather than
protocol errors, so an assistant can read the reason and offer an alternative. Codes include
`ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `CONFIRMATION_REQUIRED`,
`CONFIRMATION_INVALID`, `CONFIRMATION_USED`, `CONFIRMATION_EXPIRED`, `CART_CHANGED`,
`NEED_SECOND_CONFIRMATION`, `CANNOT_CANCEL`.

Try it in MCP Inspector:

```bash
npx @modelcontextprotocol/inspector
# transport: Streamable HTTP, URL: http://localhost:8000/mcp, header: Authorization: Bearer <token>
```

## Feature status

| Requirement | Status | Where |
|---|---|---|
| M1 auth, profile, per-user carts and orders | done | `app/auth.py`, `app/api.py`, `app/db.py` |
| M2 commerce API, filters, ETA, lifecycle, closed restaurants | done | `app/catalog.py`, `app/orders.py` |
| M3 MCP server, typed schemas, per-user auth, confirmation flow | done | `app/mcp_server.py`, `app/orders.py` |
| M4 Genie agent, multi-turn, clarifying question, preview then confirm | done | `app/agent/loop.py`, `app/agent/prompts.py` |
| M5 guardrails in code (allergen, diet, ₹2,000, injected text) | done | `app/guardrails.py`, `app/cart.py`, `app/orders.py` |
| M6 eval script over 25+ intents with the five numbers | done | `evals/run_evals.py` |
| G1 streaming replies with a readable tool trace | done | `app/chat.py`, `app/static/app.js` |
| G2 preference memory from past orders | done | `app/agent/prompts.py` (`recent_orders`) |
| G3 live order tracking in the chat | done | `app/static/app.js` (10s polling of `track_order`) |
| Bonus: voice, Hinglish, group orders, suggestions | not built | – |

Known limits, stated plainly: the order simulator runs on a fixed clock (placed → accepted 20s →
preparing 60s → out for delivery 120s → delivered 300s) rather than real restaurant events; delivery
is priced flat; the free host sleeps after 15 minutes idle, so the first request after a quiet spell
takes about 30 seconds to wake. The dataset's kitchens keep hours (most 10:00-23:00, a few
18:00-02:00) and the dataset's own `is_open` flag is always honoured, but the clock window only
refuses orders when `OPEN_HOURS_ENFORCED=true`: otherwise an order placed at 06:00 is accepted and
the preview says the kitchen starts when it opens, so a demo or an eval run at any hour behaves.

## Evals

`evals/run_evals.py` runs the supplied intents end to end: it creates a fresh user per intent, holds
the conversation with a scripted user (answers the clarifying question, says yes at the confirmation),
then checks the intent's own expectations against what was actually ordered.

```bash
python3 evals/run_evals.py --base-url https://<host> --limit 40
```

Results are written to `evals/results/latest.json` and `latest.md`.

### What actually ran

Ten of the forty intents ran to completion, and all ten passed:

| Metric | Value |
| --- | --- |
| Intents scored | **10 of 40** |
| Passed | **10 (100%)** |
| Constraint violations | 0 |
| Average tool calls per intent | 4.9 |
| Median intent latency | 57.5 s |
| Slowest intent | 89.1 s |
| Model cost | $0.027 total |

Intents 1-4 ran against the live deployment on `openai/gpt-oss-120b`; intents 21, 22, 23, 24, 26
and 27 ran against the same code on `openai/gpt-oss-20b`, because the free tier counts its token
budget per model and one model's budget does not stretch to forty four-turn conversations.

The other thirty intents are not scored, and nothing here claims they pass. The free tier allows 100
requests and 200,000 tokens per day per model at 8,000 tokens per minute, so one four-turn intent
takes 60-90 seconds and the day's allowance ran out mid-run. Eight further attempts hit the same
limit while the app was waiting out a 429 and were dropped rather than counted as failures; the
table is what finished, not what was attempted. On a paid key the same command runs all forty with
no change.

### Live deployment check

`verify-live.py` drives the deployed link the way a grader would, and passes:

- `/api/health` reports `llm_ready: true`
- the MCP endpoint refuses a request with no token (401) and accepts one issued by `/api/eval/token`
- all eight tools are listed over the real MCP transport
- search returns restaurants, a menu returns dishes, and the allergen guardrail refuses a dish that
  contains the user's allergen (`ALLERGEN_CONFLICT`)
- cart and preview agree on the total, a bogus confirmation is refused (`CONFIRMATION_INVALID`)
- the order is placed (`PLACED`) and `track_order` reports the minutes left

## AI usage log

Built with Claude (via Instinct) as the pair programmer, under my direction, and I can explain every
line. What that looked like:

- **Scaffolding and the boring parts:** the SQLAlchemy models, the FastAPI routers, the SSE plumbing,
  the Docker and Render config, and the CSS were drafted by the assistant from my specification, then
  reviewed and corrected by me.
- **Where I made the calls:** the confirmation-id design (single-use, hashed, bound to a cart
  fingerprint, 10-minute expiry), the decision to enforce allergens and diet in the tool layer rather
  than the prompt, the "one restaurant per cart" rule with an explicit reset message, and the choice to
  make the order status a pure function of time instead of a background worker.
- **Where I checked the AI:** every guardrail has a test that fails if the guardrail is removed; the
  six injected restaurant descriptions are asserted in `tests/test_guardrails.py`; the confirmation
  flow is tested against a bogus id, a reused id and a changed cart.
- **Where I did not use it:** the dataset decisions (which restaurants are closed, which dishes carry
  which allergens) come from the supplied files, not from a model.

## Layout

```
app/
  main.py          FastAPI app, lifespan, MCP mount
  api.py           REST endpoints incl. POST /api/eval/token
  chat.py          SSE chat endpoint
  db.py            SQLAlchemy models and session handling
  seed.py          loads the dataset once
  catalog.py       search, menus, ETA
  cart.py          cart rules
  orders.py        preview, place, track, cancel, simulator
  guardrails.py    diet, allergens, injected text
  tools.py         the eight tools, defined once
  mcp_server.py    MCP server exposing them over Streamable HTTP
  agent/           Genie's loop, prompt and model client
  static/          the web app
data/              the supplied dataset
evals/             the eval script and its results
tests/             41 tests: guardrails, API, MCP over the real transport, agent loop, open hours
```
