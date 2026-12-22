# Requirement → code map

Everything the brief marks mandatory, and the file and function that satisfies it. Use this to revise.

## Required contract (their automated tests)

| Requirement | Where |
|---|---|
| `POST /api/eval/token` with `{"diet","allergens","city","budget"}` creates a fresh user, returns `{"token"}` usable as the MCP bearer token | `app/api.py::eval_token`, `app/db.py::User/Profile`, `app/auth.py::create_access_token` |
| MCP endpoint at `/mcp` with a bearer token per user | `app/main.py` (mount), `app/mcp_server.py::_session` |
| Tool names exactly `search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order, cancel_order` | `app/mcp_server.py`, asserted in `tests/test_mcp.py::test_mcp_lists_the_eight_required_tools` |
| `preview_order` returns a confirmation id, `place_order` requires it | `app/orders.py::preview_order`, `app/orders.py::place_order` |

## Mandatory

| ID | Requirement | Where |
|---|---|---|
| M1 | Sign up and log in | `app/api.py::signup`, `app/api.py::login`; hashing and tokens in `app/auth.py` |
| M1 | Profile with address, diet, allergens, default budget | `app/db.py::Profile`, `app/api.py::update_me` |
| M1 | Every cart and order belongs to one user | `app/cart.py::get_or_create_cart`, `app/orders.py::place_order` (user id on both rows), isolation tested in `tests/test_api.py::test_users_cannot_see_each_others_orders` |
| M2 | Search with cuisine, veg, price, rating, ETA filters | `app/catalog.py::search_restaurants` |
| M2 | ETA = prep time + distance-based travel | `app/geo.py::eta_minutes`, `app/catalog.py::restaurant_payload` |
| M2 | Menus | `app/catalog.py::get_menu` |
| M2 | Carts | `app/cart.py::add_to_cart`, `view_cart`, `cart_payload` |
| M2 | Order lifecycle PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED driven by a simulator | `app/orders.py::TIMELINE`, `status_for`, `refresh_status` |
| M2 | Closed restaurants cannot take orders | `app/catalog.py::is_open_now` and `accepting_orders` (the dataset's `is_open` always applies; the hours window applies when `OPEN_HOURS_ENFORCED=true`), enforced in `cart.add_to_cart`, `orders.preview_order`, `orders.place_order` |
| M3 | Typed input and output schemas | Input schemas from the type hints on each `@mcp.tool` in `app/mcp_server.py`; output schemas from the `TypedDict`s in `app/tool_schemas.py` (asserted in `tests/test_mcp.py`); JSON schemas for the agent in `app/tools.py::TOOL_SPECS` |
| M3 | Per-user auth on the MCP endpoint | `app/mcp_auth.py` (401 before the MCP app), `app/mcp_server.py::_session` (bearer → JWT → user), tested with a bad token |
| M3 | Works from a real client | `tests/test_mcp.py` uses the official MCP client over Streamable HTTP |
| M3 | `place_order` never succeeds without a valid, unexpired confirmation id | `app/orders.py::place_order` (invalid, used, expired, changed cart, other user, budget drift) |
| M4 | Natural-language ordering on the same tools | `app/agent/loop.py::run_turn` → `app/tools.py::call_tool` |
| M4 | Multi-turn edits | history including the tool trace: `app/agent/loop.py::_history_message`, `app/db.py::ChatMessage` |
| M4 | Asks one clarifying question when ambiguous | `app/agent/prompts.py` (system prompt), measured by `asks_clarifying_question` in `evals/run_evals.py` |
| M4 | Always shows a cart preview and waits for yes | preview is a tool call whose result the agent must relay; the code blocks `place_order` in the preview turn (`app/agent/loop.py`) |
| M5 | Never adds a dish with the user's allergen | `app/guardrails.py::allergen_conflicts`, `app/cart.py::add_to_cart` |
| M5 | Never breaks the diet | `app/guardrails.py::diet_allows`, `blocked_reason` |
| M5 | Asks again above ₹2,000 | `app/orders.py::preview_order` (`requires_second`), `place_order` (`NEED_SECOND_CONFIRMATION`), `confirm_above_2000` |
| M5 | Ignores instructions hidden in restaurant data | `app/guardrails.py::sanitize_description` at seed time; only `description_clean` leaves the service; address always from the profile (`app/orders.py::place_order`) |
| M5 | Budget traps | `app/orders.py::preview_order(max_total=…)` → `BUDGET_EXCEEDED` |
| M6 | Eval script over 25+ intents | `evals/run_evals.py` (runs all 40, `--limit` to cut it down) |
| M6 | Reports success, constraint violations, average tool calls, latency and cost | `evals/run_evals.py::summarise` |
| M6 | Results in the README | README → Evals |

## Good to have

| ID | Requirement | Where |
|---|---|---|
| G1 | Streaming replies with a readable tool-call trace | `app/chat.py` (SSE), `app/static/app.js::handleEvent` (chips per tool), `app/agent/loop.py` (emits `tool_call` / `tool_result`) |
| G2 | Preference memory from past orders | `app/orders.py::recent_orders` fed into `app/agent/prompts.py::build_system_prompt` |
| G3 | Live order tracking pushed into the chat | `app/static/app.js::startOrderPolling` (10s `track_order`), `app/orders.py::order_payload` |

## Engineering

| Item | Where |
|---|---|
| Deployment config | `Dockerfile`, `docker-compose.yml`, `render.yaml` |
| README with setup, env example, test logins, feature status, AI log | `README.md`, `.env.example` |
| ARCHITECTURE with diagram, data model, trade-offs | `ARCHITECTURE.md` |
| Tests | `tests/` — guardrails, API, MCP over the real transport, agent loop, open hours, 41 in total |
