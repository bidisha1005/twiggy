# Twiggy Genie • intended architecture

Update this design to reflect the deployed commit before submission.

```mermaid
flowchart TD
  UI["React chat and cart"] -->|"Chat and events"| G["FastAPI Genie"]
  UI --> A["Identity and profile"]
  E["Evaluation runner"] --> G
  E --> A
  G <-->|"Function calls and results"| L["Groq"]
  G -->|"Authenticated MCP client"| M["Streamable HTTP /mcp"]
  X["Inspector or external assistant"] --> M
  M --> S["Commerce services and policy"]
  R["Commerce API"] --> S
  S --> DB[("PostgreSQL")]
  A --> DB
  G -->|"Conversation state"| DB
  I["Catalogue import"] --> DB
```

## Data model

| Relation | Keys and invariants |
|---|---|
| users | UUID PK, kind, email unique when present, password hash for registered users, city, address, lat/lng, diet, exclusions, budget, profile_version, token_version, expiry for temporary users |
| restaurants | Original ID PK, city, cuisine, coordinates, description, rating, opening fields and price band |
| dishes | Original ID PK, restaurant FK, name, veg_type, jain_friendly, spice, allergens, integer price, prep and rating |
| carts / cart_items | One active cart per user, restaurant FK, version, active cap. Unique (cart_id,dish_id), positive quantity |
| confirmations | ID digest unique, owner FK, cart/version, profile version, snapshot, amount, stage, expiry, consumed and invalidated timestamps |
| orders | UUID PK, owner FK, unique final approval FK, immutable item/address snapshot, amount, placed_at and cancelled_at |
| conversations | ID, owner FK, bounded state, selected item, constraints, pending action and last order |
| mutation_requests | Unique (owner,operation,request_id), payload fingerprint and prior outcome for idempotence |

Index restaurant city and availability, dish restaurant and price, order owner and time, confirmation digest and expiry. Use migrations and transaction locks. Enforce ownership in every lookup.

## Trust boundaries and trade-offs

- One service simplifies deployment and same-origin streaming. Internal HTTP MCP adds a hop and requires asynchronous handlers. It tests the same tool surface external clients use.
- Use short-lived signed bearer JWTs with fixed algorithm, issuer, audience, expiry and subject validation. Revoke via token version on logout. Hash passwords with Argon2id. For the browser use secure HttpOnly same-site cookies in production, CSRF protection and origin checks for state changes. Bridge authenticated browser identity to a scoped server-side MCP bearer. No browser provider keys. Rate-limit guest, eval and model traffic.
- PostgreSQL transactions protect approvals under concurrency. Replace old approvals on edits. External clients control how they obtain human consent. Genie enforces separate affirmative turns in code.
- Server-calculated elapsed time survives process restarts. Polling trades a short display delay for simpler operations. Straight-line ETA is approximate. Structured catalogue fields reduce injection exposure. No vector search needed for 3,000 structured dishes.
