# Verification — PayFlow AI Pro

- 29 automated backend tests passed in this workspace (original banking and risk tests adapted to the secure API; new identity, privacy, role, concurrency and public-config tests).
- A separate Uvicorn API process and separate worker passed the live HTTP smoke script. Registered owner, invited reviewer and separate owner; checked auth, static assets, isolated workspace, AI preview, approval, queued review, block, reviewer-only resolution, retries, balances, ledger, outbox delivery and logout.
- Public-mode app behavior verified with HTTPS TestClient origin and Secure-cookie assertions, HSTS, disabled manual actions and docs. This is not real TLS termination.
- Node JavaScript syntax, static HTML/JS ID consistency, and YAML syntax verified.
- Model unchanged from prior v2: trained and evaluated on 24,000 synthetic scenarios; see model card. No representative real-world data was accessed.
- Docker executable and a usable local browser binary were unavailable. Actual containerized build, browser clicks/rendering and Caddy HTTPS are **not verified** in this workspace.
- GitHub CI (including configured container smoke), manual deployment workflow, cloud host, domain, SSH and deployment have **not been executed**. User must configure and verify.
- No penetration test, cloud load test, real banking integration, real fraud validation or operational compliance assessment.

This is a verified local engineering sandbox, not a production banking system. See SECURITY.md and DEPLOYMENT.md.
