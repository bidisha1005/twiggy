# Twiggy Genie

**Starter document.** Replace all pending fields with observed results before submission. See [PRD](docs/PRD.md) and [architecture](ARCHITECTURE.md).

| Submission item | Value |
|---|---|
| Live app / MCP | Pending / pending |
| Public repo / creation UTC / official unlock UTC | Pending |
| Tested SHA / model / date | Pending |

## Local setup target

Install Git, Docker Compose, Make, Python, Node and Gitleaks. Record exact tested versions and lockfiles during phase 00. Clone this repo, copy .env.example to .env, populate values privately and put the three JSON inputs under data/ from the [source ZIP](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). Never commit real values.

~~~bash
cp .env.example .env
# Configure .env privately before continuing
make setup
make migrate
make seed
make dev
~~~

Target local URL http://localhost:8000. make setup must start the local database, install pinned packages and provide Playwright setup. make dev must serve the built frontend and backend together. See [deployment and verification](docs/PRD.md) sections 8–10.

## Test logins and client access

No shared passwords. Select Ananya (veg, peanut), Rahul (nonveg, shellfish) or Priya (Jain, gluten) for a new isolated demo session. Alternatively choose Guest and set preferences. To test login create your own disposable account, log out and sign in again. Replace this section if implementation differs.

~~~bash
BASE=http://localhost:8000
TOKEN=$(curl -fsS "$BASE/api/eval/token" -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' \
  | python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
~~~

Use the actual deployed base for remote tests. In a private terminal only, retrieve the token for Inspector, set Authorization to Bearer followed by the token and connect to $BASE/mcp via Streamable HTTP. Clear token after use. Do not share logs. Test search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order and cancel_order. Follow the high-value continuation in the PRD.

## Feature status

| Scope | Status | Evidence |
|---|---|---|
| M1 identity and profiles | Planned | — |
| M2 commerce | Planned | — |
| M3 MCP | Planned | — |
| M4 Genie and G1 streaming | Planned | — |
| M5 safeguards | Planned | — |
| M6 evaluations | Planned | — |

## Tests and results

Run make verify, make groq-smoke and make eval-live. Report model, date, attempted, passed, success %, constraint violations by type, mean calls, mean/p95 latency, estimated mean and total USD, pricing source and failure analysis here. [Evaluation record](docs/EVAL_RESULTS.md). No runs yet.

## AI usage log

ChatGPT assisted with requirements, test planning, documentation scaffolding and a smoke-test script. Record Antigravity contributions per PR, changes made by the developer and independent verification here. [Detailed log](docs/AI_USAGE.md).

## Known limitations

Simulated delivery, estimated travel, allergen labels only, one restaurant per cart. Add actual unresolved issues and hosting limits before submission.
