# Twiggy Genie

AI-powered, dietary-safe food ordering built with **FastAPI**, **PostgreSQL (Supabase)**, the **official MCP Python SDK (Streamable HTTP)**, **Groq** tool calling, and a **React + Vite + TypeScript + Tailwind CSS** two-screen web app.

See [PRD](docs/PRD.md), [architecture](ARCHITECTURE.md), [evaluation record](docs/EVAL_RESULTS.md), [AI usage log](docs/AI_USAGE.md), and [release checklist](docs/RELEASE.md).

| Submission item | Value |
|---|---|
| Public repo | https://github.com/bidisha1005/twiggy |
| Live app / MCP | https://twiggy-ymlb.onrender.com / `https://twiggy-ymlb.onrender.com/mcp` |
| Creation UTC / official unlock UTC | Pending verification |
| Tested model / eval date | `openai/gpt-oss-120b` / `2026-12-27` (`39/40` combined live; `0` safety violations — see [EVAL_RESULTS.md](docs/EVAL_RESULTS.md)) |

## What's implemented

- **M1 · Auth & profiles:** Argon2id password signup/login (explicit register-first message on unknown email), HttpOnly `SameSite=Lax` cookie + CSRF/origin checks, logout revocation via `token_version`, isolated Guest & three one-click personas (`Ananya`, `Rahul`, `Priya`), exact `POST /api/eval/token` contract, and profile editor with city/address/coordinates, diet (`veg`, `jain`, `eggetarian`, `nonveg`), 7 standard allergens + custom allergy entry (matched by dish name with caveat), and whole-rupee budget.
- **M2 · Commerce API:** Idempotent dataset seed (`120` restaurants, `3,000` dishes, `111` open, `9` closed; `spice_level` validated `0..5`), single-dish simultaneous filters, Haversine ETA (`max(prep_minutes) + ceil(60 × distance_km / 20)`), versioned single-restaurant cart with atomic `swap` and `request_id` idempotence, and restart-safe timestamp order simulator (`PLACED` 0s → `ACCEPTED` 10s → `PREPARING` 20s → `OUT_FOR_DELIVERY` 40s → `DELIVERED` 60s; cancellable `< 20s`).
- **M3 · MCP Server (`/mcp`):** Official MCP Python SDK Streamable HTTP mounted at exact `/mcp` (no trailing-slash redirect) before the SPA fallback. Strict `Authorization: Bearer <token>` on every request (`401` on missing/invalid/expired/revoked). Exposes exactly **8 typed tools** (`extra="forbid"`): `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- **M4 / G1 · Genie Agent & Two-Screen UI:** Groq Python SDK loop calling `/mcp` via the official Streamable HTTP client with the user's scoped bearer token, persistent PostgreSQL conversation state, SSE streaming (`text_delta`, `tool_start`, `tool_end`, `recommendations`, `cart`, `preview`, `order`, `error`, `done`), collapsible sanitized tool traces, full XSS-safe GFM Markdown rendering (tables, bold/italic, code, lists), desktop cart sidebar, and `390px` mobile sticky cart drawer.
- **M5 · Guardrails in code:** Hard diet, allergen, closed-restaurant, and sticky whole-cart budget enforcement in `backend/app/services/policy.py`; raw restaurant `description` stripped from LLM-bound payloads across all 8 prompt-injected restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`); deterministic user-turn approval gate in `backend/app/agent/approval.py`; two-stage transactional approval above `₹2,000` (`unique orders.final_confirmation_id`).
- **M6 · Evaluations:** Independent state-based scorer (`evals/assertions.py`, no LLM judge), exact PRD §8 metrics (`evals/metrics.py`), and end-to-end SSE runner (`evals/run.py`) across `data/intents.json` with token redaction and strict `unavailable` pricing disclosure when rates are unset.

## Local setup

### Prerequisites
- Python `3.11+`, Node `22+` (`npm`), Git, Make
- A **Supabase PostgreSQL** project (local Docker Compose not required; `Dockerfile` is kept for Render deployment)
- A **Groq API key** and tool-calling model ID

### 1. Configure `.env` privately
Never commit real secrets. Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

Set:
- `DATABASE_URL` — Supabase **Session pooler** URI (port `5432`, URL-encoded password, `?sslmode=require`). `postgresql://` is auto-normalized to `postgresql+psycopg://`. Disable the Supabase **Data API** on `public` so tables are accessible only through FastAPI.
- `TEST_DATABASE_URL` — Leave blank (uses isolated temp SQLite locally) or point to a **separate** test Postgres database.
- `JWT_SECRET` — Strong random secret (required in production).
- `GROQ_API_KEY`, `GROQ_MODEL`, and optional `GROQ_INPUT_USD_PER_MILLION` / `GROQ_OUTPUT_USD_PER_MILLION`.

### 2. Place dataset files locally
Copy `restaurants.json`, `dishes.json`, and `intents.json` from the [supplied dataset](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) into `data/` (gitignored).

### 3. Install, migrate, seed, and run
```bash
make setup
make migrate
make seed
make seed          # idempotency check (counts unchanged)
make check-data    # verifies 120 restaurants, 3,000 dishes, 111 open, 9 closed
make dev           # builds frontend/dist and runs uvicorn on http://localhost:8000
```

Subsequent backend-only starts (skip frontend rebuild):
```bash
backend/.venv/bin/uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

## Test logins & MCP client access

No shared passwords. On the Welcome screen, pick a one-click demo persona (**Ananya** — Bengaluru veg/peanut/₹300, **Rahul** — Chennai nonveg/shellfish/₹500, **Priya** — Mumbai jain/gluten/₹400), continue as a **Guest**, or **Sign up** with your own disposable account.

To obtain a fresh isolated bearer token for automated tests or **MCP Inspector**:

```bash
BASE=https://twiggy-ymlb.onrender.com
TOKEN=$(curl -fsS "$BASE/api/eval/token" -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')

npx -y @modelcontextprotocol/inspector
```

In Inspector, select **Streamable HTTP**, URL `$BASE/mcp`, and header `Authorization: Bearer <TOKEN>`. Clear the token after use and never include it in screenshots or logs.

Smoke check (root HTML, `/healthz`, distinct tokens, `/mcp` `401` with no redirect):

```bash
backend/.venv/bin/python scripts/smoke.py http://localhost:8000
```

## Verification status

| Area | Status | Evidence |
|---|---|---|
| M1 identity & profiles | Implemented & tested | `test_auth.py` **11 passed** (incl. register-first login, loopback CSRF, custom allergens) |
| M2 commerce & Supabase DB | Implemented & seeded | Live Supabase `0001_initial_schema` + double `make seed` + `check-data` **PASS** (120 / 3,000 / 111 / 9) |
| M3 MCP (`/mcp`, 8 tools) | Deployed & verified live | `test_mcp.py` **4 passed**; live `scripts/smoke.py` **PASS**; authenticated Streamable HTTP check on `https://twiggy-ymlb.onrender.com/mcp` **10/10 PASS** (exact 8 tools, `D0010` rejected `ALLERGEN_CONFLICT`, `D0001` add → preview → place → replay rejected `INVALID_CONFIRMATION` → track → cancel `CANCELLED`) |
| M4 Genie and G1 streaming | Implemented & tested | `test_agent.py` **58 passed** (incl. `tool_use_failed` read-only retry); live chat verified on localhost; `vitest` **19/19**; Playwright **10/10** (mocked SSE) |
| M5 guardrails | Implemented & tested | `test_policy_eta.py` **45 passed**, `test_commerce.py` **25 passed** (incl. `₹2,000`/`₹2,001` boundary & parallel `place_order`), 8/8 injected descriptions stripped |
| M6 evaluations | Complete (live 40 intents) | Baseline **30/40 (75.0%)** → Rerun #1 **6/9** → Rerun #2 **3/3** → **Combined latest 39/40 (97.5%)**, **0 safety violations**, `0.80` mean calls, `16.3s / 28.9s` mean/p95 ms, `185,953` total tokens, USD `unavailable` ([EVAL_RESULTS.md](docs/EVAL_RESULTS.md)) |

Run local suites:

```bash
backend/.venv/bin/python -m pytest -q backend/tests/ evals/test_evals.py
cd frontend && npm run typecheck && npm run build && npm run test
```

## AI usage log

ChatGPT assisted with requirements, test planning, documentation scaffolding, and the smoke-test scaffold. Antigravity (parallel swarm) implemented the foundation, commerce/MCP, Groq agent/SSE, React UI, and eval harness, plus live debugging fixes (Supabase config, register-first login, custom allergens, dev CSRF origin, prompt guardrails, GFM Markdown rendering, and Groq error logging). See [docs/AI_USAGE.md](docs/AI_USAGE.md).

## Known limitations

- **Simulated delivery & estimated travel:** Straight-line Haversine ETA at 20 km/h and elapsed-time order statuses; no real payments or couriers.
- **Allergen metadata scope:** The dataset tags 7 standard allergens (`peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`). Custom user-entered allergies match dish names only where listed and cannot establish medical safety — verify with the restaurant.
- **Dataset notes:** `spice_level` in `dishes.json` is `0..5` (430 dishes have `0`), not `1..5` as stated in the dataset README; Bengaluru dairy-free `Desserts` contains only `Peanut Chikki` variants (`23/125` dishes); Intent 5 (`paneer biryani`, Pune) and Intent 6 (`Spice House 7`, Bengaluru) have absent exact matches.
- **Login error trade-off:** Returning a distinct message for unregistered emails aids demo UX (`"Please register first"`) at the cost of email enumeration.
- **Live deployment:** Deployed as a single Render Docker Web Service at https://twiggy-ymlb.onrender.com (Supabase PostgreSQL; Data API disabled). See [docs/PRODUCTION_ISSUES.md](docs/PRODUCTION_ISSUES.md) for deployment issues resolved (`PUBLIC_BASE_URL` CSRF origin, one-click explicit budget-raise UX).
- **Cost metadata:** Live eval USD cost is reported as `unavailable` because Groq list pricing rates were unset in `.env` during the run.
- **Single-restaurant cart & no OAuth/password reset.**
