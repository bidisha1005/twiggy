# Antigravity working agreement

Read docs/PRD.md in full before changing code. Treat the brief, section 3 contract and phase table as binding. This file is also suitable as explicit instructions if your editor does not automatically load it.

## Start each phase

- Identify requested phase, exact branch, dependencies, intended files and tests. Read git status, current branch, existing conventions and previous PR evidence. Preserve local work. Stop on conflicting changes or unresolved dependencies.
- Phase 00 begins only in a new public repository created strictly after the verified unlock. Never infer the unlock from the dataset. Protect main. No direct project commits there. Branch from updated main, one PR per phase, squash after review. Do not push, publish, deploy or merge without owner authorization.
- Implement only the requested phase and associated tests. Keep folder names in section 6. Do not silently change external paths, token response, MCP transport, tool names, IDs, Groq provider, safety rules or scope. Document implementation choices and unresolved ambiguity.
- Put failing regression tests before fixes. No mock success in production. No test-ID-specific production logic. No saving credentials, raw headers, private chat data or model reasoning. Ask the owner to configure private environment variables through local/provider settings, never chat.
- Update README status, docs/AI_USAGE.md and architecture when applicable. Use real command output. Mark skipped, blocked and failed work distinctly. Run staged and history secret checks, applicable tests and prior regression suites. Report changed files, tests, observed results, residual risks, manual checks, proposed semantic commit and PR summary. Stop at the phase boundary.
