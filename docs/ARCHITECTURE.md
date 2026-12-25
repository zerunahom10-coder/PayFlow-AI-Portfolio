# System design — PayFlow AI Pro

```mermaid
flowchart LR
  UI[Owner or reviewer browser] --> API[FastAPI]
  API --> ID[(Identity and role DB)]
  API --> S[Server-derived workspace scope]
  S --> ML[Trained logistic model]
  S --> TX[Atomic workspace transaction]
  ML --> TX
  TX --> A[(Payment and risk audit)]
  TX --> L[(Accounts and double-entry ledger)]
  TX --> O[(Outbox)]
  R[Invited reviewer] --> API
  W[Separate worker] --> O
  W --> RECEIPTS[(Local delivery receipts)]
  T[Offline model training] --> ML
```

## Isolation boundary
Each owner creates a workspace with a UUID assigned on the server. Identity DB stores membership and roles. Every protected endpoint resolves a server-side session and derives the workspace DB path from membership; it never takes a caller-supplied workspace path. A separate SQLite file per workspace isolates accounts, ledger, reviews and event history. An invited reviewer explicitly joins that workspace, can see its fictional history, but cannot create payments or invites. Revocation removes future access and sessions. The independent worker enumerates registered workspaces from the identity DB and uses scoped connections.

## Request and review flow
1. Validate session, CSRF token, role, amount and idempotency key.
2. Start BEGIN IMMEDIATE in the workspace database; serialize writer actions.
3. Replay an existing matching idempotency key without re-scoring; reject mismatched data.
4. Check funds and infer risk from server history. Store first model score, features, version, decision and explanation.
5. Low risk: atomically write a payment, opposing ledger entries and durable event. Medium: queue a review; no reserve. High: record block; no payment.
6. Reviewer approves or rejects; owner may cancel. Approval reruns balance validation/model under the transaction lock, fails closed if high risk or insufficient funds, and atomically writes ledger, outbox and one durable resolution. The original model score is not rewritten. Retries return the resolution and transfer ID without duplicate money movement.
7. Worker delivers due events. Receipt ID deduplicates, failures retry with backoff, five failures dead-letter, owner can replay. Not an external settlement system or an exactly-once guarantee across services.

## APIs
Local Swagger: /docs. Public config disables docs and manual worker controls.

| Endpoint | Role |
|---|---|
| POST /api/auth/register, /api/auth/login | unauthenticated, origin/rate checks |
| GET /api/auth/session | authenticated |
| POST /api/auth/logout | authenticated + CSRF |
| GET /api/dashboard, /api/risk/model | owner/reviewer |
| POST /api/risk/preview, /api/transfers | owner |
| POST /api/reviews/{id}/resolve | reviewer approves/rejects; owner cancels |
| POST /api/workspace/invite, GET /api/workspace/members | owner |
| POST /api/workspace/members/{id}/revoke | owner |
| POST /api/events/{id}/replay | owner |
| POST /api/demo/worker | owner/local mode only |

POST transfer: 201 approved; 202 pending review; 200 blocked/replayed; invalid data 400/422; conflicts 409. An approval results in a transfer ID only if payment actually posted. Request fingerprint guards changes using same key. Reconciliation checks balance against ledger and two signed entries per transfer.

## Scaling discussion
One SQLite database per workspace and one identity DB are intentionally single-host. Identity is a bottleneck and serial writes are bounded; worker polls all workspaces. For large multi-host deployment, migrate to PostgreSQL with transactions/tenant policies, partitioned queues and consumer idempotency, standard managed identity, observability, model monitoring and asynchronous worker scheduling. This is design discussion, not an implemented capability.
