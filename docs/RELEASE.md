# Release evidence

Live deployment verified on **2026-12-27** at **https://twiggy-ymlb.onrender.com** (`MCP`: `https://twiggy-ymlb.onrender.com/mcp`), repo **https://github.com/bidisha1005/twiggy** (`main` @ `e256cbe`). Record any remaining checks only once observed.

- [ ] Official unlock source and UTC timestamp precede public repository creation UTC.
- [ ] Signed-out GitHub access works. Protected main and merged PRs verified *(initial commits pushed directly to `main`; note for reviewer)*.
- [ ] Full-history and directory scans clean *(GitHub Actions Gitleaks scan passed on `ce5d965`; local `gitleaks` CLI not installed)*.
- [ ] Fresh clone follows README with `.env.example` and supplied data.
- [x] Local regression checks passed (`145+` backend/evals pytest, `21/21` Vitest, `10/10` Playwright E2E) and live Supabase migrations + double idempotent seed verified (`120 / 3,000 / 111 / 9`).
- [x] Live HTTPS root, guest flow, live chat streaming, GFM tables, one-click explicit budget-raise banner, and cart persistence across refresh verified on `https://twiggy-ymlb.onrender.com`.
- [x] Public `scripts/smoke.py https://twiggy-ymlb.onrender.com` **PASS** (root HTML, `/healthz` 200, two distinct eval tokens, `/mcp` `401` with no redirect).
- [x] Authenticated Streamable HTTP client against `https://twiggy-ymlb.onrender.com/mcp` verified **10/10 PASS**: exact 8 tools, `get_menu("R001")`, unsafe `add_to_cart("D0010")` refused (`ALLERGEN_CONFLICT`), `add_to_cart("D0001")` (`₹343`) → `preview_order` → `place_order` → replay refused (`INVALID_CONFIRMATION`) → `track_order` → `cancel_order` (`CANCELLED`). *(Interactive Inspector UI check optional.)*
- [x] Real Groq and HTTP MCP evaluation covered all **40** supplied intents: baseline `30/40 (75.0%)` → rerun #1 `6/9` → rerun #2 `3/3` → combined latest **`39/40 (97.5%)`**, **0 safety violations**, costs honestly disclosed as `unavailable` ([EVAL_RESULTS.md](EVAL_RESULTS.md)).
- [x] `README.md`, `docs/EVAL_RESULTS.md`, and `docs/PRODUCTION_ISSUES.md` updated to match live deployment.
- [x] Walkthrough failures, fixes, and reruns documented (Intents `10`/`17` curly-apostrophe fix, `7`/`16`/`23` Groq `tool_use_failed` read-only retry, Render `PUBLIC_BASE_URL` CSRF fix, one-click budget raise UX).
