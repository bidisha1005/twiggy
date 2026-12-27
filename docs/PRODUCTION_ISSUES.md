# Production Issues & Resolutions

Log of deployment and production issues encountered while deploying Twiggy Genie to Render + Supabase, including root causes, fixes, and verification status. No secrets, tokens, or credentials are recorded here.

---

## Issue #1 · `403 Request origin is not permitted.` on chat/mutations

- **Environment:** Deployed Render HTTPS service (`APP_ENV=production`)
- **Status:** Resolved (confirmed working on live Render URL)
- **Symptom:**
  - Welcome screen and Guest session creation succeed, but sending a chat message (e.g., clicking **Chinese**) returns `Request origin is not permitted.` (rendered in both the chat error bubble and the inline error banner).
- **How we had fixed it locally:**
  - In development (`APP_ENV != production`), [config.py](../backend/app/core/config.py) added `http://0.0.0.0:8000` and dynamic `self.port` loopback origins, and [auth.py](../backend/app/core/auth.py) permitted exact same-origin loopback requests (`localhost`, `127.0.0.1`, `0.0.0.0`, `::1` matching the `Host` header).
  - In **production** (`APP_ENV=production`), the loopback bypass is intentionally **disabled** for CSRF security, so `verify_csrf_for_cookie_auth()` trusts **only** `settings.allowed_origins` — which is built exclusively from `PUBLIC_BASE_URL`.
- **Root cause:**
  - `PUBLIC_BASE_URL` in Render's environment settings either:
    1. Was not set (falling back to the default `http://localhost:8000`), **or**
    2. Did not exactly match the browser's `Origin` header (e.g., `http://` instead of `https://`, wrong subdomain, or a different custom domain / preview URL).
- **Fix (configuration — no code change needed):**
  - In **Render Dashboard → Your Service → Environment**, set:
    ```env
    PUBLIC_BASE_URL=https://<your-exact-service-name>.onrender.com
    ```
    (Must use `https://`, exact hostname from the browser address bar, and no trailing slash.)
  - Save changes to trigger a redeploy.
- **Why this beats loosening prod CSRF checks:**
  - Keeping production origin validation tied strictly to `PUBLIC_BASE_URL` prevents trusting spoofed `Host` headers behind proxies while allowing legitimate same-origin browser requests.
- **Also note:**
  - The duplicate error text (`Request origin is not permitted.` twice) occurs because the UI renders both the failed assistant message bubble and the dismissible inline error banner.
- **Verification:**
  - Confirmed on live Render URL: clicking **Chinese** streamed real tool activity and dish recommendations with zero `403` errors.

---

## Issue #2 · Clunky UX when raising budget after `BUDGET_EXCEEDED`

- **Environment:** Deployed Render HTTPS service (live chat)
- **Status:** Resolved (confirmed working on live Render URL)
- **Symptom:**
  - When adding 2× `Veg Hakka Noodles (Special)` (`₹544`) exceeded the user's `₹500` budget, the agent correctly refused and asked if the user wanted to raise the limit. However, because our 8 MCP tools intentionally exclude a `update_budget` tool (so an LLM or prompt injection can never raise spend silently), saying `"increase my budget limit"` in chat had no quick one-click path — users had to open **Profile → Budget → Save** manually.
  - Additionally, `PATCH /api/profile` with a new `budget` did not clear a previous lower turn-level `cart.active_max_total`, so raising the profile budget would still have been capped by the old turn limit.
- **Fix (preserves 100% of hard budget-trap guardrails):**
  1. [backend/app/api/profile.py](../backend/app/api/profile.py): Explicit `PATCH /api/profile` budget changes now clear any older lower `cart.active_max_total`.
  2. [backend/app/agent/orchestrator.py](../backend/app/agent/orchestrator.py): Forward numeric `prospective_total` and `cap` on `BUDGET_EXCEEDED` `tool_end` events.
  3. [frontend/src/components/BudgetRaiseBanner.tsx](../frontend/src/components/BudgetRaiseBanner.tsx) & [Genie.tsx](../frontend/src/pages/Genie.tsx): Render an inline explicit-approval banner (**Raise to `₹544`**, **Raise to `₹600`**, custom rupee input, **Keep `₹500`**) whenever `BUDGET_EXCEEDED` fires (via chat tool call, text check, or Add/`+` button). Only an explicit human click calls `PATCH /api/profile`; button-triggered retries proceed immediately after approval.
- **Why guardrails stay intact:**
  - Zero change to `policy.py` or MCP tools — direct MCP calls and automated budget-trap tests remain hard-blocked even at `₹1` over cap.
- **Verification:**
  - Backend `test_auth.py` + `test_agent.py` (69 passed) and frontend `typecheck`, `build`, and `BudgetRaiseBanner.test.tsx` (21/21 Vitest). Confirmed live on Render after redeploying `e256cbe`.
