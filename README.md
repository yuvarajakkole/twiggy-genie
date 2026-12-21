# Twiggy Genie

Order food from any AI assistant, over MCP. Built for the AccioJob India AI Open Round 2, AI Engineer Build track.

Three pieces, one service:

| Piece | Where | What it does |
|---|---|---|
| Twiggy commerce API | `/api/*` | restaurants, menus, carts, orders, order-status simulator, seeded from the supplied dataset |
| Twiggy MCP server | `/mcp` | Streamable HTTP, one bearer token per user, the eight tools from the brief |
| Genie web agent | `/` | streaming chat, visible tool calls, live cart panel, same tools as MCP |

Setup, the exact tool contracts and the eval numbers are in the sections below. Full docs land with the final commit.

## Quick start

```bash
cp .env.example .env        # fill LLM_API_KEY
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000, sign up, and ask for something like
"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian".

## Status

Under construction, day 1 of 5. API, auth, guardrails, MCP server and tests are in place (27 passing).
