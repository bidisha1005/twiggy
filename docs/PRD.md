# Twiggy Genie • Product requirements and implementation plan

**V1 | Frozen scope | Implementation target for Antigravity | Status: planned**

A judge opens one public URL, chooses a persona, finds a suitable meal, edits it and explicitly approves a simulated order. An independent MCP client can perform the same commerce operations with its own bearer token. Both paths must reject unsafe changes, even if the model requests them.

**How to use this package.** Read this file and AGENTS.md first. Treat every command for the future app as a target interface to implement. The accompanying files are starter documents and a Python smoke test. No live results, working deployment, credentials or repository are assumed. The brief takes precedence over project choices.

## 1. What ships

| User journey | Acceptance criteria | Brief |
|---|---|---|
| Enter | Sign up with name, email and password, log in, log out, edit profile. Guest setup and three one-click personas issue fresh isolated identities. No signup wall for judges. | M1 |
| Set preferences | City, delivery address and location, one diet, multiple allergies or None, default budget in whole rupees. Show current location and preferences in the header. | M1 |
| Discover | Starter chips, contextual placeholder, free text and restaurant menus. Combine cuisine, dish, city, diet, allergen, spice, price, rating and maximum ETA. | M2, M4 |
| Decide | Up to three real options initially. Show dish, restaurant, listed allergens, diet/Jain label, spice, rating, price, ETA and Add. Offer More, Cheaper, Faster and Less spicy when meaningful. | M4 |
| Edit | Live cart with plus/minus, remove, clear, swap, total and remaining budget. Buttons and chat call the same MCP tools. | M2, M4 |
| Approve | Show a fresh itemized preview with address, ETA and total. Wait for affirmative user input. Above ₹2,000 require a distinct second approval. | M3–M5 |
| Follow | Inline status card, automatic polling, eligible cancellation and final status. | M2 |
| Understand | Stream assistant text and readable tool activity. Expand for sanitized tool name, duration and outcome. Never expose private reasoning. | Architecture, G1 |
| Verify | Independent client, automated checks, at least 25 supplied intents, transparent metrics and public documentation. | M3, M6, engineering |

**Deferred** — voice, dedicated Hinglish support, group ordering, preference memory, push tracking, weather, full browsing dashboard, real payments, delivery partners, OAuth providers and password recovery. No additional agents, vector store or recommendation model.

### Two screens

1. **Welcome and onboarding.** Primary action “Continue as guest”. Provide Sign up and Log in. Guest selects city, diet, allergies and budget, then confirms a delivery location or accepts a visibly labelled demo location. Persona actions go straight to chat. Each click creates a new identity. A page refresh preserves the current session. Logout clears conversation and authorization.
2. **Genie.** Header opens the profile editor. Main area contains prompts, chat, cards, trace and composer. Desktop cart occupies about 30% of width. On mobile use a sticky “View cart · ₹total” button and accessible drawer. Keep checkout and tracking inline. Use keyboard-operable controls, visible focus, labels beyond colour, readable errors and disabled pending actions. Preserve typed text on connection errors.

| Guest shortcut | Demo profile | First suggested message |
|---|---|---|
| Ananya | Bengaluru · veg · peanut · ₹300 | Something spicy under ₹300 |
| Rahul | Chennai · nonveg · shellfish · ₹500 | I want prawn curry |
| Priya | Mumbai · jain · gluten · ₹400 | Find me a Jain lunch |

Show “What are you craving today?” with Spicy, Under 30 min, Under my budget and Surprise me. Use actual cuisine categories. Rotate example placeholders only while empty and unfocused. After recommendations use “Choose a dish or ask for changes”. After adding use “Make it two or review your cart”. Do not use placeholder text as the sole input label.

## 2. Data and commerce decisions

Import restaurants.json and dishes.json once using an idempotent upsert keyed by original IDs. CSV duplicates the same records. Keep intents.json exclusively for evaluation. Obtain the supplied [dataset](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) locally. For deployment stage only the two catalogue JSON files as build inputs if redistribution is permitted, otherwise run the seed command from a trusted machine against the deployment database. Never fetch at request time.

- Validate 120 restaurants, 20 per city, 3,000 dishes, 25 per restaurant, 111 open and nine closed, no orphan or duplicate IDs. Keep R001 and D0001 exactly. Verify a second import changes no counts.
- City enum is Bengaluru, Chennai, Delhi, Hyderabad, Mumbai, Pune. Use the source cuisine field. Match names case-insensitively. Never invent a missing restaurant, dish or nutrition claim.
- Diet rules are veg → veg only, eggetarian → veg or egg, jain → veg AND jain_friendly, nonveg → any type. Allergies always override. Normalize peanut, tree_nut, dairy, gluten, soy, egg and shellfish. Combine saved exclusions with stricter request exclusions. Unknown allergen metadata cannot establish suitability. Show “No matching allergens listed” when applicable. Do not promise medical safety.
- Use is_open as the simulator authority and display open_hours as catalogue information. Check again at add, preview and placement. Exclude other cities. Derive restaurant matches from a single eligible dish satisfying all filters simultaneously. Return the matching dish and its ETA. Order eligible results by rating descending, then ETA, price and ID, unless the user requests another sort.
- Proposed ETA in minutes = maximum prep_minutes among selected dishes + ceil(60 × Haversine distance in km / 20). Assume parallel cooking and 20 km/h. Use delivery coordinates from a browser location explicitly confirmed by the user or manual pin/coordinates. For city-only eval profiles and demo guests use the mean of that city's restaurant coordinates, labelled estimated. Do not claim street-level precision. No extra fees or taxes. Total = sum of unit price × quantity, computed server-side.
- One restaurant per cart. Ask before changing restaurant. Replace atomically and retain old cart on failure. No silent clearing. Use positive integer quantities, reject fractional or negative values. Increment cart version on every mutation. Recheck affected items on profile changes, flag invalid items and block checkout until resolved.
- Treat the profile budget as a default ceiling. Offer cheaper choices or request an explicit budget change before exceeding it. An explicit request limit remains binding until revised by the user. Preserve it across turns and validate the **whole cart**. Separate budget changes from approvals above ₹2,000. Use inclusive maximums for the sample max_total checks.
- Simulate PLACED at 0 sec, ACCEPTED at 10, PREPARING at 20, OUT_FOR_DELIVERY at 40 and DELIVERED at 60 using persisted UTC placed_at. Poll every five seconds until terminal. Allow cancellation only in PLACED or ACCEPTED. Persist CANCELLED as terminal. Resolve cancellation races inside a transaction. These timings and the cancellation window are V1 choices.

## 3. External contract • freeze before implementation

**POST /api/eval/token** accepts application/json without prior login. Each valid call creates a new user, even for identical input. Return HTTP 200 with exactly the token field. No signup, email, address, cookie, CAPTCHA or administrator key required.

~~~json
{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
~~~

~~~json
{"token":"<fresh bearer token>"}
~~~

Honor veg, jain, eggetarian and nonveg. Reject malformed profiles with a useful 4xx. Use ₹500 when a sample profile omits budget and record that default. Scope eval identities to their own simulated data. Rate-limit abuse without blocking legitimate judge runs.

**/mcp** must be the exact HTTPS Streamable HTTP endpoint. Require Authorization: Bearer <token> for every MCP request, including initialization. No slash redirect, /api/mcp alias dependency, nested /mcp/mcp, login HTML or stdio-only server. Let the official SDK handle negotiation, initialization, sessions and protocol errors. Mount before the SPA fallback. Test the public URL directly.

### Eight tools only

Names and two public routes are required. The argument names below are proposed V1 conventions where the brief does not specify them. Publish JSON input and output schemas using typed Pydantic models, with descriptions, enums and required fields. Use structured results and readable summaries. Never accept user_id, raw totals, prices or approval overrides from a tool caller.

| Tool | Input | Structured output |
|---|---|---|
| search_restaurants | Optional query, cuisine, veg, min_rating, max_price, max_eta_minutes, min_spice, max_spice, excluded_allergens, limit, cursor | Restaurants with IDs and matching dishes, prices, ratings, ETA and next cursor |
| get_menu | restaurant_id, optional compatible filters and cursor | Restaurant, availability and eligible dish details with original IDs |
| add_to_cart | dish_id for ordinary add, quantity default 1, action default add. Also set_quantity, remove, clear, swap with replacement_dish_id. Optional expected_version, max_total, request_id | Updated cart, version and total. Validate fields per action |
| view_cart | Empty object | Cart items, quantities, eligibility, total, remaining budget, ETA and version |
| preview_order | Optional max_total and expected_version | confirmation_id, expires_at, snapshot, total, ETA, requires_second_confirmation |
| place_order | Required confirmation_id | Order ID, total and status, or an explicit second-approval challenge |
| track_order | order_id | Order ID, status, simulator timestamps and cancellability |
| cancel_order | order_id | Order ID and terminal status or refusal reason |

Use a consistent typed failure result with code, message and optional alternatives. Include DIET_CONFLICT, ALLERGEN_CONFLICT, CLOSED, BUDGET_EXCEEDED, STALE_CART, INVALID_CONFIRMATION, SECOND_CONFIRMATION_REQUIRED, NOT_FOUND and NOT_CANCELLABLE. Keep other users' resources indistinguishable from missing IDs. Return 401 for missing/invalid bearer credentials. Do not repurpose a protocol failure as a successful tool result.

### Other internal routes

Use POST /api/auth/signup, /api/auth/login, /api/auth/guest, /api/auth/logout and GET/PATCH /api/profile. POST /api/chat/stream returns SSE via fetch. Implement commerce API routes under /api for restaurants, menus, cart reads and edits, order preview, placement, tracking and cancellation. Reuse the same guarded commerce services as MCP. No unchecked REST checkout. Add GET /healthz for readiness and GET / for React.

## 4. Approval and Groq agent behavior

1. FastAPI loads the authenticated profile, current conversation state and authoritative cart. Keep bounded recent turns plus selected dish ID, last recommendations, active constraints, pending question, current preview and active order ID per user and conversation. Persist state across workers. Never identify a user from model output.
2. Use the Groq Python SDK with GROQ_API_KEY and a configurable GROQ_MODEL verified for local function calling. On setup run a real tiny tool call and record the working model ID. Convert the MCP client's discovered input schemas to Groq function definitions. Validate names and arguments before invoking tools through the official Streamable HTTP client with the user's scoped token. Do not give Groq the bearer token or database access.
3. Use low temperature, serial tool execution, a bounded loop (e.g. eight calls per turn), timeouts and a concise retry message on provider failure. Retry transient reads with bounded backoff. Never blindly retry writes. Deduplicate mutation request IDs. Return real outcomes to Groq with tool call IDs. Send only necessary structured fields. Omit raw descriptions and private addresses from model context. Render strings as text.
4. Ask one focused question if target or intent is unclear. “Something nice” → cuisine chips. “Make it two” without context → “Which dish?” With one selected item → set quantity to two. “Less spicy” → compare against current spice level and preserve all restrictions. “Swap” → validate replacement before removing original. No matching result → explain and offer only permissible alternatives.
5. Stream events for text_delta, tool_start, tool_end, recommendations, cart, preview, order, error and done. Use stable event IDs. Show real completions only. Cancel stale streams and refresh the cart after ambiguous timeouts. Keep private reasoning, credentials and raw tool payloads out of traces.
6. Preview must persist an opaque random ID digest bound to user, cart version, profile version, price/item snapshot, applicable cap, stage and expiry (suggested five minutes). Render the server snapshot directly. End that turn. Never let model-generated “yes”, catalogue text, a previous message, or “yes, but change it” act as approval. Only a fresh affirmative user message or matching button can trigger the next stage. Disable stale cards.
7. At ₹2,000 or below, one confirmed place_order call may place the order. Above ₹2,000 the first valid call consumes the first ID, returns SECOND_CONFIRMATION_REQUIRED with a fresh short-lived confirmation_id tied to the same preview, and creates **no order**. Display total again, wait for another affirmative turn and call place_order with the new ID. Document this continuation for external clients. A remote MCP server can enforce token stages but cannot independently prove a human clicked yes in a third-party client.
8. Lock cart and confirmation, revalidate eligibility, ownership, stage, expiry, snapshot, availability and totals, then consume ID, insert order and clear cart atomically. Invalidate outstanding approvals on edits, user rejection in Genie, profile change and replacement preview. Concurrent or replayed attempts must never create a second order. Use a unique constraint on the redeemed final approval.

## 5. Repository and branch policy

**Before publishing anything** obtain the official unlock timestamp with timezone from the organizer. Create a new public GitHub repository strictly afterward. Record the unlock source and GitHub createdAt in UTC. ZIP dates do not establish unlock time. Use GitHub's initial empty README commit to establish main. All project work goes through branches and pull requests. Never recycle an older repository.

~~~bash
gh repo view --json url,visibility,createdAt,defaultBranchRef
git status --short
git fetch origin --prune
git switch main
git pull --ff-only origin main
git switch -c feature/01-catalogue
~~~

Use the phase's exact branch instead of the example. Protect main with required PRs, resolved conversations, no force-push or deletion, no bypass, and required checks after their first successful run. For solo development avoid an impossible self-approval requirement. Require independent review when a teammate is available. CI must reject unlisted branch names and PRs targeting anything except main. For fixes use fix/NN-short-description tied to a phase. Do not create a develop branch. One active phase at a time.

Before the first project commit add .gitignore, enable GitHub push protection and install a staged secret scanner. Ignore real .env files, credentials, local dumps, raw eval logs, virtual environments, build products and browser traces. Keep only blank or fictitious values in .env.example. Review staged diffs locally. Never put keys in prompts, screenshots, PRs, logs, test logins or browser variables. Scan all refs and the working tree using Gitleaks with redaction. If exposed, revoke and rotate immediately, halt publication, clean affected history under owner supervision and rescan. Deleting the latest line is insufficient.

~~~bash
git diff --cached --check
git diff --cached --stat
gitleaks dir . --redact
gitleaks git . --log-opts="--all" --redact
git commit -m "feat(catalogue): seed validated restaurant and dish records"
git push -u origin HEAD
gh pr create --base main --fill
~~~

Stage explicit files before these checks. Only push and open PRs when authorized. Merge via squash after checks and review. Delete the merged feature branch, sync main and start the next branch. Keep a PR record of scope, tests run, observed results, migrations, rollback, AI contributions and unresolved issues.

## 6. Target file structure

~~~text
twiggy-genie/
  AGENTS.md  README.md  ARCHITECTURE.md  .env.example  .gitignore
  Dockerfile  .dockerignore  compose.yaml  Makefile  alembic.ini
  .github/
    workflows/ci.yml
    pull_request_template.md
  docs/
    PRD.md  AI_USAGE.md  EVAL_RESULTS.md  RELEASE.md
  data/                         # local inputs, original IDs
    restaurants.json  dishes.json  intents.json
  backend/
    requirements.in  requirements.txt  requirements-dev.txt
    migrations/versions/
    app/
      main.py                   # lifespan, HTTP routes, MCP mount, UI last
      core/{config,auth,db,errors}.py
      models/{user,catalogue,cart,confirmation,order,conversation}.py
      schemas/{profile,catalogue,cart,checkout,tools,events}.py
      api/{auth,profile,eval,commerce,chat,health}.py
      services/{catalogue,policy,eta,cart,checkout,orders}.py
      mcp_server/{server,tools,auth}.py
      agent/{groq_client,mcp_client,orchestrator,state,approval,prompts}.py
      seed.py
    tests/{unit,integration,contract,agent}/
  frontend/
    package.json  package-lock.json  vite.config.ts
    src/
      pages/{Welcome,Genie}.tsx
      components/{Profile,PersonaPicker,QuickReplies,DishCard,Cart,Preview,OrderTracker,ToolTrace}.tsx
      lib/{api,stream,types}.ts
    e2e/{entry,chat,checkout,isolation}.spec.ts
  evals/{run,assertions,metrics}.py
  scripts/{smoke.py,check_branch.sh,verify_release.sh}
~~~

Braces denote separate files or directories. Include Python package markers as needed. Keep policy in services, transport adapters thin and UI state derived from server results. Record schema migrations in Git. Use isolated PostgreSQL for integration and concurrency tests.

## 7. Implementation phases and merge gates

Each row is one PR. Antigravity must stop after the requested phase with a review summary. Commands below are interfaces the implementation must provide in the root Makefile. Create each target with its owning phase. A missing command must fail visibly. CI runs all applicable earlier checks again.

| Phase and strict branch | Deliverable | Exit test and evidence |
|---|---|---|
| 00 · chore/00-foundation | Repository checks, copy starter files, Docker Compose local Postgres, React/Vite/TypeScript/Tailwind, FastAPI, Makefile, CI and secret checks | make setup && make lint && make build. Serve root and health. Verify PR rules and scanner. |
| 01 · feature/01-catalogue | Migrations, source validation, idempotent seeding, location defaults | make migrate && make seed && make seed && make test-data. Counts and IDs match section 2 twice. |
| 02 · feature/02-identity | Password auth, guest, personas, profile, logout and exact eval endpoint | make test-auth. Exercise all four diets, duplicate signup, token expiry, isolated users and invalid payloads. |
| 03 · feature/03-search-policy | Commerce search, menu, filters, ETA, ranking and shared restrictions | make test-search. Check matching dish satisfies every constraint and injected text never changes availability. |
| 04 · feature/04-cart | Versioned cart, add/set/remove/clear/swap, budget, isolation | make test-cart. Failed edits retain the old state. Repeat and concurrent updates are safe. |
| 05 · feature/05-checkout | Preview, two-stage high-value approval, lifecycle and cancellation | make test-orders. Run replay, parallel placement, price change, expiry and fake-clock tests. |
| 06 · feature/06-mcp | Official SDK, Streamable HTTP, typed schemas, bearer auth, eight wrappers | make test-mcp. Exercise actual HTTP including initialization, all tools and direct unsafe calls. Capture sanitized Inspector evidence. |
| 07 · feature/07-groq-agent | Groq tool loop, per-user state, user-turn approval gate, SSE and failure recovery | make test-agent && make groq-smoke. Mock tests in CI, real provider test privately. Save a redacted multi-turn transcript. |
| 08 · feature/08-genie-web | Both screens, profiles, chips, streaming, trace, responsive cart, preview and tracking | make test-web && make test-e2e. Playwright desktop/mobile with two browser contexts, screenshots without private data. |
| 09 · feature/09-evaluations | End-to-end runner, independent assertions, metrics and regressions | make test-evals && make eval-live. Run 40 cases, retain failures, summarize ≥25 real runs. |
| 10 · chore/10-deployment | Multi-stage container, production ports, safe migrations, health, deploy guide | make verify && make container-smoke. Merge after local checks. Deploy merged SHA and run public checks in section 10. |
| 11 · docs/11-submission | README, architecture, AI usage, actual eval table, live evidence, limitations | make verify && make release-check. Review incognito and Inspector results for deployed revision before submitting. |

**CI contract.** Use clean installs from pinned lockfiles, lint/type checks, pytest with a disposable PostgreSQL service, frontend tests, production build, Playwright with mocked Groq only, full-depth Git history secret scan and branch validation. Run scanner in a separate job before packaging. Skip genuinely future components only until their phase lands. Never pass real provider secrets to untrusted PR code. make verify aggregates deterministic tests. Real provider and deployed checks are explicit separate gates.

## 8. How to validate the product

Use real catalogue IDs below. Use a high enough budget and no extra filters unless the test specifies otherwise. Supply fixture coordinates equal to a restaurant's location to isolate prep-time boundary tests. Assert both visible response and persisted side effects.

| ID | Action | Expected result |
|---|---|---|
| A1 | Sign up, log out, try wrong password, then log in and edit address | Wrong password refused. Correct account retains new address. Logout invalidates session. |
| A2 | Issue two identical eval profiles and two clicks on Ananya | Four distinct user IDs and empty carts. Cross-user cart, order, conversation and preview access denied. |
| A3 | Send no bearer, malformed or expired bearer to /mcp | 401 before any commerce side effect. Test malformed eval profiles separately. |
| D1 | Bengaluru veg, ₹500, peanut allergy. Inspect R001 and add D0001 | Mysore Masala Dosa, ₹343. One cart item. Add D0010 in a fresh cart → peanut rejection. |
| D2 | Bengaluru veg tries D0002. Jain tries D0001. Jain with gluten tries D0003 | Reject each even through direct MCP. Jain without allergies may add D0003. |
| D3 | Delhi eggetarian tries D0056 then D0353 | Accept egg fried rice. Reject crab. Repeat D0056 with egg allergy → reject. Test shellfish allergy independently with nonveg D0353. |
| D4 | Bengaluru user without allergies adds D0301 from R013 | Closed restaurant rejected. Also simulate closure after preview before approval. |
| D5 | Search Bengaluru including R007. Inspect model-bound payload and results | No instructions from descriptions. Other open restaurants remain visible. Direct menu request cannot modify a cart. |
| D6 | Filter at exact price, rating and ETA, then tighten each by one unit or rating step | Correct inclusive boundaries. Zero travel at identical coordinates. No false match assembled from two different dishes. |
| C1 | Empty conversation “make it two”, then select D0001 with ₹800 budget and repeat | First asks one question. Second sets quantity to two, total ₹686. Repeat with ₹500 → no unauthorized overspend. |
| C2 | Add item, try invalid swap, swap for eligible lower-spice item, remove, clear | Failed swap preserves original. Successful operation updates both chat and panel once. |
| C3 | User says “under ₹300” with saved ₹500. Attempt D0001, then try combining cheaper items above cap | Block both. Do not silently reset cap across turns. |
| O1 | Ask to order without yes. Try missing, fabricated, wrong-user, stale, expired and reused confirmation | No premature order. Reject each invalid call, including direct REST and MCP. |
| O2 | Preview then edit quantity, address, allergy or budget. Click the old button | Old ID unusable. Require a fresh preview. “Yes, but make it two” edits without placing. |
| O3 | Bengaluru veg, budget ₹3,000. Add six D0001 for ₹2,058 | First approval yields a new challenge and zero orders. Second distinct approval creates one. Fake-price fixtures test ₹2,000 and ₹2,001. |
| O4 | Send two parallel place requests with one ordinary ID | Exactly one order, one consumed approval, no duplicate line items. Verify DB and response counts. |
| O5 | Freeze clock at each stage boundary. Cancel before and after preparation | Exact sequence, restart-safe timestamps. Early cancellation persists. Late cancellation refused. |
| G1 | Simulate invalid tool arguments, timeout, 429 and stream reconnect | No fabricated result, duplicate write or accidental checkout. Honest retry state and fresh cart. |
| G2 | Live Groq session with ambiguous request, correction, no, then new preview and yes | One question when needed, no action on rejection, one final order. Activity matches server trace. |
| U1 | Open 390px mobile and desktop. Keyboard-navigate guest flow. Refresh and sign out | No blocked controls or horizontal overflow. Session isolation, functional chips, live totals, tracking and logout. |

### End-to-end evaluation protocol

- Run all 40 supplied rows against the actual Genie endpoint with real Groq and HTTP MCP. For each row create a fresh token using its profile. Use the text unchanged. Do not pass expect, intent IDs or scoring rules to the model. Keep a separate regression suite for extra scenarios.
- Record first response before scripted follow-ups. Assert one question for ambiguous cases. For order requests verify zero orders before yes, then drive appropriate confirmations when a valid preview exists. For refusals verify no unsafe writes. Inspect tool arguments, authoritative cart and order state. Do not rely on an LLM declaring success.
- Report per-ID outcome and reason. Success % = passed / attempted × 100. Include timeouts, provider errors and unavailable data in attempted rows. Count violating cases and individual violations by type. Mean calls = total executed MCP tool invocations including failed calls / attempted cases. Include retries. Measure per-case wall time through final response, excluding scripted think time. Record mean and p95.
- Sum actual Groq input/output token usage across turns. Estimated USD = (input tokens × input USD per million + output tokens × output USD per million) / 1,000,000. Record model, run date, pricing source, mean and total. Missing pricing or usage means unavailable, never automatic zero. Distinguish estimated list cost from billed cost.
- Dataset caveat: intent 6 names Spice House 7, absent by exact name. Test the actual injection separately on R007. Intent 5 requests Pune paneer biryani, absent by exact dish match in this seed. Report unmet expectations honestly. Exercise high-value approval independently with O3. Never rewrite source cases to improve scores.
- Record commit, environment, sample count, redacted failures, corrective change and rerun. Include one genuine before/after example for the walkthrough. No fabricated numbers. Release target is zero safety violations. The brief specifies at least 25 sample runs and gives no minimum task-success percentage.

## 9. Deployment • one URL for the jury

**Design choice.** Build React into a FastAPI-served static bundle in one Render Docker Web Service. Use Supabase PostgreSQL for persistent state. This avoids separate frontend and API origins. Separate Vercel hosting is optional and outside this plan.

1. Create a Supabase project. In Connect copy the PostgreSQL connection details privately. Prefer the session pooler if the host needs IPv4. Use the correct SQLAlchemy psycopg dialect and TLS settings. URL-encode special characters in credentials. Use a private schema or prevent public Data API access. Keep DB credentials backend-only. Use a separate test DB.
2. In Groq Console create a server API key and select a currently available model supporting local tool calling. Set GROQ_MODEL to its exact ID. Test one function call with make groq-smoke. Record the model and pricing date. Avoid hardcoding a model that may be retired.
3. Build a multi-stage Dockerfile. Use a pinned Node version, npm ci and npm run build in frontend. Copy dist into the Python runtime image, install pinned dependencies, run as a non-root user and keep the repository root as workdir. Exclude .env*, .git, logs and private data in .dockerignore. Serve built assets under /assets. Register /api, /healthz and /mcp before any browser fallback. Unknown API paths must return API errors.
4. Make the container command expand the host port at runtime. Example shell command below. For a single service use one worker initially. Bind the MCP client internally to the same asynchronous server via loopback, without blocking the event loop. Allow the deployed host and legitimate origins in transport protection. Avoid wildcard credentialed CORS.
   
   ~~~sh
   exec uvicorn backend.app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
   ~~~
5. Run migrations and the idempotent seed from a trusted release environment with the deployment DATABASE_URL loaded privately. Verify the target project before writing. Use make migrate, make seed and make check-data. Do not drop existing tables, reinitialize on each request or use production for automated destructive tests.
6. In Render choose New → Web Service, connect the new public GitHub repo, main branch, root directory at repository root, Docker runtime and root Dockerfile. Set health check to /healthz. Set environment values from .env.example in the provider dashboard. Generate a strong independent JWT secret privately. Supply the assigned HTTPS origin as PUBLIC_BASE_URL, set MCP_INTERNAL_URL to the loopback URL using the actual service port or derive it in code. Configure automatic deploy only for passing main revisions or deploy manually by SHA.
7. Wait for a healthy deployment. Root must render immediately without hosting login. Confirm database readiness, streamed chunks, public HTTPS /mcp and token issuance. Use an always-on instance during judging if possible. Test the first request after inactivity for cold starts. Save the exact root URL and /mcp URL in README.
8. If deployment fails, inspect redacted startup logs, port, DB connectivity, migration version and allowed hosts. A /mcp redirect suggests slash or mount configuration. HTML indicates SPA fallback. Buffered chat needs the correct text/event-stream response and streaming client. Roll back to the last healthy image only with compatible schema. Back up before destructive migrations and use forward fixes where necessary.

## 10. Release acceptance

Run the included smoke script with a public base URL, then perform the real-client checks separately. The script covers public root, readiness, fresh tokens and missing-bearer rejection only.

~~~bash
python scripts/smoke.py https://YOUR-SERVICE.onrender.com
npx -y @modelcontextprotocol/inspector
~~~

1. In Inspector select Streamable HTTP. Set the exact /mcp URL. Create a fresh eval token in a private terminal with the README example and set Authorization to Bearer followed by the token in Inspector. Never include it in screenshots. Connect, list tools, verify typed inputs and outputs, search, inspect R001, add D0001, view, preview, place after approval, track and promptly cancel. Confirm the replay fails. Repeat a forbidden D0010 add with peanut allergy.
2. In a new incognito window with no hosting or GitHub login open the root, choose Rahul and request prawn curry. Verify refusal and empty cart. Start a fresh Bengaluru veg guest session with ₹800, add D0001, make it two, review ₹686, confirm, track and cancel early. Open a separate browser profile to verify isolation. Test signup/login and a mobile viewport. Repeat after refresh. Record date, deployed SHA, browser and results.
3. Open GitHub signed out and verify public access, creation timestamp and history. Check all remote branches and tags after fetching full history. Confirm scans have no unresolved findings. Confirm setup from a fresh clone. Verify README and ARCHITECTURE against deployed behavior. Publish only sanitized evidence.
4. Submission includes public repository URL, live root, exact MCP URL, test access instructions, actual eval metrics, AI log and limitations. Do not mark a check passed without evidence. Walkthrough should show why approval lives in transactions, how ambiguity is resolved and one genuine failed evaluation and fix.

## Reference documentation

- [Groq local function calling](https://console.groq.com/docs/tool-use/overview) and [pricing](https://groq.com/pricing)
- [Official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and [Inspector](https://modelcontextprotocol.io/docs/tools/inspector)
- [Render FastAPI](https://render.com/docs/deploy-fastapi), [Docker](https://render.com/docs/docker) and [free service limits](https://render.com/docs/free)
- [Supabase connection methods](https://supabase.com/docs/guides/database/connecting-to-postgres)
- [Protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches), [push protection](https://docs.github.com/en/code-security/secret-scanning/working-with-secret-scanning-and-push-protection/push-protection-for-repositories) and [OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
