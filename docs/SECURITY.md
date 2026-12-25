# Security and threat model

**Limit:** limited fictional portfolio demo, not audited production banking software.

| Threat | Implemented control |
|---|---|
| Credential exposure | Random-salt, memory-hard scrypt hashing. No raw password persisted. Generic login errors. |
| Session theft/replay | Random session token, only hash stored in DB, 12-hour absolute expiry, HttpOnly + SameSite Strict; Secure required in public config; explicit logout invalidates. |
| Cross-site requests | CSRF header token bound to session, exact Origin check on mutations, no permissive CORS, TrustedHost middleware. |
| Cross-tenant access | Session membership derives an opaque workspace DB path; endpoints do not accept client tenant identifiers. Separate ledger databases. |
| Privilege abuse | Invite-only reviewer role, owner cannot release own flagged transfer, reviewer cannot initiate transfer, owner can revoke reviewer. |
| Duplicate or inconsistent payments | Idempotency key + request hash, serialization and atomic ledger/outbox/decision writes. |
| Brute force | DB-backed IP and username throttles, signup cap, four concurrent password hashing slots. |
| Injection and UI | Parameterized SQL statements, escaped dynamic HTML, CSP, frame denial, no-store API responses, typed request validation. |
| Public network exposure | Candidate Caddy HTTPS config, proxy-only public ports, Secure session cookies, HSTS and no public API docs/failure controls. |

## Residual risks and deployment boundary

No independent penetration test, security audit, real fraud evaluation, email verification, password recovery, MFA, data-at-rest encryption, external identity, abuse-reporting UI, distributed rate limiting or fine-grained financial compliance. Public user volume is capped, username availability is visible, and malicious signup flooding can consume capacity. Invited reviewers see the whole workspace's fictional records. An in-flight request authorized before revocation can still complete. Reviewer authorization is role-separated but the owner can invite a second account they control for a demo; this is not a bank's independent compliance process. No actual personal/financial records are permitted. A public sandbox should use unique demo usernames/passwords, monitoring, an owner-controlled HTTPS domain, backups, updates and a reset/retention policy. Turn off public access if abuse is detected.

The model uses synthetic data and must never be used for real financial decisions. No direct payment rails, user bank credentials or real-world identities. Use only fictional data. Public deployment configs are not cloud-tested, and Docker/client browser rendering are not verified in the build environment.
