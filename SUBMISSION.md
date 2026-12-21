# Submission form: what goes in each field

The portal locks the links once submitted, so fill this in carefully and check it in an incognito
window before pressing the button.

## Fields

1. **GitHub repository link** — `https://github.com/<username>/twiggy-genie`, public, created after
   21 Dec 12 AM.
2. **Live link to your working solution** — `https://twiggy-genie.onrender.com` (whatever Render gives
   you). Must work without you, so check it in an incognito window with no session, and check
   `/api/health` reports `llm_ready: true`.
3. **What you built, in 3 lines** (600 characters). Draft, edit to sound like you:

> Twiggy Genie lets you order food from any AI assistant over MCP. A FastAPI commerce backend with
> restaurants, carts and a live order simulator; an MCP server at /mcp with the eight required tools,
> per-user bearer auth and a single-use confirmation id that makes an unconfirmed order impossible;
> and Genie, a chat agent on the same tools that previews the cart and waits for your yes. Diet,
> allergens, budget caps and injected restaurant text are blocked in code, not in the prompt, and the
> eval script scores all 40 supplied intents.

(That draft is 588 characters.)

4. **The checkbox** — "My repo is public and has a README.md and ARCHITECTURE.md. I built this myself
   and understand every line." Only tick it once you have read `WALKTHROUGH.md` and can answer the
   three questions without notes.

## Before submitting

- [ ] Repo is public and opens in a private window
- [ ] `README.md` and `ARCHITECTURE.md` both render on GitHub
- [ ] Commits are spread across the window, not one dump at the end
- [ ] No `.env`, no key, no `twiggy.db` in the repo or its history
- [ ] Live link works in an incognito window
- [ ] Live link's `/api/health` says `llm_ready: true`
- [ ] MCP Inspector connects to `<live>/mcp` with a token from `/api/eval/token`
- [ ] The demo login works and an order can be placed end to end
- [ ] `evals/results/latest.md` holds a real run, and the README quotes those numbers
- [ ] The three walkthrough answers are rehearsed out loud

## After submitting

Keep the link up until 31 January. Do not rename the Render service, do not delete the repo, and do not
rotate `SECRET_KEY` casually (it would invalidate tokens mid-grading; a fresh one is harmless, only
sessions drop).
