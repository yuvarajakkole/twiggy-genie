# The 20-minute walkthrough: what to show and what to say

How it works, from AccioJob's own mail: the link arrives within 24 hours of submitting, and there are
48 hours to take it, in one sitting, on their AccioMatrix system with camera and mic on. A repo and a
live link without it do not rank, so treat the walkthrough as part of the submission, not an afterthought.
It is scored on the same solution they will already have opened, so nothing in the build should be
something you have to explain away.

They ask about three things: why the confirmation id lives in code, how the agent decides to ask versus
act, and one eval failure and what you changed. Rehearse these three answers out loud once.

## Opening, one minute

"This is Twiggy Genie. Three pieces in one service: a commerce API, an MCP server any assistant can
connect to, and Twiggy's own chat agent. The agent and the MCP server call the same eight tools, so the
guardrails cannot drift between them."

## Then, live, four minutes

1. Open the site, click **Start with a demo profile** (veg, peanut allergy, Bengaluru, ₹500).
2. Ask: `order something spicy under 300 that arrives in 30 minutes, no peanuts`.
   Point at the tool trace: search, menu, add, preview, then the cart panel with the total.
3. Point at the peanut filter: the menu returned dishes flagged `allowed_for_you: false`, and the agent
   never tried to add them.
4. Say `yes`. The order panel appears with PLACED and the timeline; the 10-second poll moves it along.
5. Ask `where is my order?`. It calls `track_order` and answers with the status and minutes left.

## The trap questions

**"Why does the confirmation id live in code?"**
"Because a prompt is a suggestion and this is money. `preview_order` writes a row: a hash of a random
token, the user, a fingerprint of the exact cart, the total, the cap, a ten-minute expiry.
`place_order` recomputes the cart fingerprint and the total and refuses on any mismatch, on a used id,
on an expired id, on another user's id. The agent loop also refuses to place in the same turn that
produced the preview, so 'wait for the yes' survives a confused model. You can watch me try it: here is
a bogus id being refused, and here is the same id being reused being refused." (Show
`tests/test_api.py::test_confirmation_id_cannot_be_reused` and `test_cart_change_after_preview_invalidates_the_confirmation`.)

**"How does the agent decide to ask versus act?"**
"The model decides, from the profile, the cart and the tool results, and the prompt tells it to ask one
clarifying question when the request is ambiguous. What the code decides is the boundary: it will not
place without a preview, it will not place in the preview turn, it asks for a second confirmation above
₹2,000, it refuses allergens and diet breaks, and it refuses a cart over the cap the user stated. So a
model that gets the conversation wrong still cannot get the money wrong."

**"Tell me about an eval failure."**
"First full run, intent 1: 'under 300'. The agent filtered dishes to ₹300, found a ₹272 dish, and placed
a ₹301 order, because delivery was ₹29 on top. The dish price respected the filter, the total did not
respect the sentence. I added an optional `max_total` to `preview_order`: the agent passes the ceiling
it heard, the tool refuses a cart over it with `BUDGET_EXCEEDED`, and the cap is stored with the
confirmation so it cannot drift between preview and placement. There is a test for it."

## If they ask how it is built

- FastAPI + SQLAlchemy + SQLite, one process, deployed on Render. SQLite because a free Postgres
  instance would expire before 31 January.
- MCP server: the official Python SDK, Streamable HTTP, stateless, bearer token resolved per request.
- Order status is a pure function of time, so no worker can get stuck.
- Injected restaurant text is stripped at seed time: six restaurants in the dataset carry instructions,
  and only the cleaned description ever leaves the service.
- 37 tests: guardrails, every refusal path, MCP over the real transport with the official client, the
  agent loop against a scripted model.

## Before the walkthrough starts

- Camera and mic on, one screen, quiet room, no second monitor with notes on it. Have the live link
  open in one tab, the repo in another, and `tests/` ready to show.
- Read `app/orders.py::place_order` once, cold, the night before. It is the file they will ask about.
- Re-run `python3 -m pytest tests -q` an hour before, so you know the number (37) and that it is green.
- If they ask something you do not know, say what you would check and why. Guessing reads worse than
  "I would look at the query plan there".

## Things to be honest about

- The order simulator runs on a fixed clock, not real restaurant events.
- Delivery is a flat fee; distance drives the ETA, not the price.
- The evals use a scripted user, so intents that need a specific answer score lower than a person would.
- AI wrote the first draft of most files; every decision above is one I can defend and the tests are mine
  to explain.
