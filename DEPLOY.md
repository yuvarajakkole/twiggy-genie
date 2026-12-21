# Deploying the live link

The brief asks for a link that works without me and stays up until 31 January. One free Render web
service does that. About ten minutes, all clicking.

## What you need first

1. The repo pushed to GitHub, public. Render deploys from the repo, and the repo has to exist before
   the live link does.
2. An LLM API key. Gemini's free tier is enough (Google AI Studio → Get API key). The key goes into
   Render's environment, never into the repo.

## Render, step by step

1. Go to https://render.com and sign up with GitHub (no card needed for the free plan).
2. **New → Web Service**, and pick the `twiggy-genie` repo. Render reads `render.yaml` and fills in
   the build and start commands.
3. Check these values on the form:
   - Runtime: **Python**
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health check path: `/api/health`
   - Plan: **Free**
4. **Environment variables** (Render creates `SECRET_KEY` and `DATABASE_URL` from `render.yaml`):
   - `LLM_API_KEY` = your key (this one you type in by hand; it is never in the repo)
   - `LLM_MODEL` = `gemini-2.0-flash` for Gemini, or whatever model matches your provider
   - `LLM_BASE_URL` = `https://generativelanguage.googleapis.com/v1beta/openai` for Gemini
     (`https://api.openai.com/v1` for OpenAI, `https://api.groq.com/openai/v1` for Groq,
     `https://openrouter.ai/api/v1` for OpenRouter)
5. **Create Web Service**. First build takes three or four minutes.
6. When it is live, open `https://<service-name>.onrender.com/api/health`. It should say
   `"ok": true, "llm_ready": true`. If `llm_ready` is false, the key did not reach the environment.
7. Open the root URL, click **Start with a demo profile**, and ask for
   "order something spicy under 300 that arrives in 30 minutes, no peanuts".

## Two things to know about the free plan

- The service sleeps after 15 minutes idle. The first request after that takes about 30 seconds to
  wake. That is normal for a free host and worth saying in the walkthrough rather than being surprised by.
- The filesystem is ephemeral: a deploy or restart recreates `twiggy.db` and reseeds the dataset. Orders
  placed before the restart are gone. That is fine for a demo, and the reason the seed step runs on boot.

## Checking it the way they will

```bash
# health
curl -s https://<host>/api/health

# get a token the way their automated tests do
curl -s -X POST https://<host>/api/eval/token -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":400}'

# then point MCP Inspector at https://<host>/mcp with that token as a Bearer header
npx @modelcontextprotocol/inspector
```

## Alternative hosts

Fly.io, Railway and Koyeb all run the same `Dockerfile`. The only requirements are a `PORT`
environment variable, a writable filesystem for SQLite, and the same environment variables.
