# PayFlow AI Pro — secure payment risk and review platform

**Independent portfolio banking simulation.** Sign up, create your own private fictional payment workspace, analyze a transfer with trained machine learning, submit payments, and invite a separate reviewer to approve or reject flagged requests. No real money, bank integration, customer financial data or affiliation with any financial institution.

## Quick start (Windows, Docker Desktop)

1. Extract the ZIP. In VS Code, open **PayFlow-Pro** (the folder containing `compose.yaml`).
2. Start Docker Desktop; right-click that folder and choose **Open in Integrated Terminal**.
3. Run:

```powershell
docker compose up --build -d
```

4. Open **http://localhost:8002** on your computer. This version uses a different Compose project and port from the earlier versions. It does not overwrite or migrate previous demo data.
5. Click **Create account** and choose a fictional username and a unique password at least 12 characters long. Leave invitation blank to create a new private workspace. Never enter your real banking credentials.

Docker uses a persistent volume. Stop with `docker compose stop` and restart with `docker compose up -d`. The original PayFlow and PayFlow AI versions are preserved. Avoid deleting volumes unless intentionally resetting the sandbox.

## Demonstrate the entire system in five minutes

For a fresh owner workspace, the following are the baseline examples. Click a scenario button, then **Analyze risk** (read-only) and **Transfer funds** (actual simulated submission).

| Scenario | Expected fresh-workspace score | Action |
|---|---:|---|
| Extreme $12,000 | 95.81 | Block: no money moved |
| Large $1,800 | 52.06 | Queued for review: no money moved |
| Routine $25 | 0.75 | Approve: equal debit and credit |

For the review demo, submit Extreme first, submit Large next, then resolve Large with a reviewer before trying Routine. A successful payment changes the balance and model history; later scores may differ from these fresh-account baselines.

- Open **Workspace members → Create reviewer invitation → Copy code**.
- Open a private/incognito browser window at http://localhost:8002. Click Create account, choose a different username and password, paste the one-time invitation. This account joins the owner's workspace as a reviewer. (Alternatively use a trusted second person.)
- In **Review queue**, the reviewer can inspect the AI explanation and approve or reject the pending payment. An owner cannot approve their own review. Approval rechecks risk and available funds, then atomically posts the payment, ledger entries, and delivery event. A payment that now scores 80 or higher cannot be released.
- The original owner dashboard shows the resolution, reviewer's username, balanced ledger and delivered event after refresh. Replay the same resolution: no duplicate payment.
- Register a third owner without an invitation; this separate workspace starts with fresh accounts and cannot access the first workspace.
- Sign out and back in to verify data persists.

The invitation expires after one hour, is single use, and generating a new unused invitation invalidates the previous one. Revoking reviewer access disables their login and sessions. Only share invitations with someone you trust to see the fictional workspace.

## What is implemented

| Area | Implementation |
|---|---|
| Identity | Username/password registration, sign-in, sign-out, hashed opaque sessions, HttpOnly/SameSite cookies; scrypt with random salts |
| Access control | Per-workspace database, server-derived workspace ID, owner/reviewer roles, single-use invites, revoke access, CSRF and Origin validation |
| AI | Trained logistic-regression classifier, local portable inference, exact feature contributions, live server-derived payment history |
| Review | Separate reviewer verifies queued medium-risk requests; approve/reject/cancel, fresh risk and funds check, audit and idempotency |
| Banking | Integer cents, double-entry ledger, transactional outbox, concurrency-safe balance updates, replay, retry/dead-letter |
| Frontend | Sign-in/register, role-aware dashboards, risk preview, review queue, member management, ledger and event history |
| Testing | 29 automated backend tests; live HTTP end-to-end smoke with separate API and worker |
| CI/CD | GitHub CI workflow including Docker smoke; optional manually triggered, verified SSH deployment workflow (configuration provided; not run on GitHub) |
| Deployment | Local Docker Compose and separate HTTPS Caddy/Compose cloud deployment configuration (not deployed or verified on AWS) |

## Trained AI, not just rules

The shipped model was trained using scikit-learn logistic regression on 18,000 synthetic records and tested on 6,000 held-out synthetic labels. Synthetic test ROC AUC 0.9379, F1 0.7708, accuracy 88.68%. These do not represent real fraud-detection performance. Feature contributions use exact learned log-odds, not SHAP. The policy uses below 45 approve, 45–below 80 review, 80+ block. The stored model and first decision remain intact after reviewer action; approval has a fresh recheck stored separately. This is not a generative AI or bank fraud prediction product.

See [MODEL_CARD.md](docs/MODEL_CARD.md) for the data assumptions, evaluation methodology and limits. Optional retraining with Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-ml.txt
.\.venv\Scripts\python.exe -m ml.train
```

The bundled model loads without a paid AI API, internet access, or the scientific Python libraries. Rebuild the app to load retrained model parameters.

## Run without Docker (optional)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8002
```

Run ` .\.venv\Scripts\python.exe -m app.worker` in a second terminal. API docs: http://localhost:8002/docs (local only). For macOS/Linux use `python3 -m venv .venv` and `.venv/bin/python`.

## Automated tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

For a fresh disposable running local test instance, run `python scripts/smoke_http.py --url http://127.0.0.1:8002` using the environment with development requirements. It creates fictional test accounts and transfers. Do not point it at other people's installations.

Review [TEST-RESULTS.txt](docs/TEST-RESULTS.txt), [VERIFICATION.md](docs/VERIFICATION.md), [ARCHITECTURE.md](docs/ARCHITECTURE.md) and [SECURITY.md](docs/SECURITY.md).

## Publish your portfolio

[DEPLOYMENT.md](docs/DEPLOYMENT.md) includes GitHub upload, CI checks, a manual AWS/Linux deployment approach, HTTPS configuration and an optional gated deployment pipeline. A real hosting account, DNS name and SSH access must be configured by the owner. Hosting may cost money. The public configuration is a candidate for a **fictional sandbox** only, not a production banking environment. Do not publish a live demo until you have tested the deployment and reviewed security.

## Project layout

- `app/auth.py`: identity, rate limits, sessions, invitations, membership
- `app/core.py`: ledger, payments, assessment and review transactions
- `app/main.py`: protected FastAPI endpoints and security middleware
- `app/risk.py`, `app/risk_model.json`, `ml/train.py`: trained model, explanation and evaluation
- `app/worker.py`: workspace-scoped event consumer
- `web/`: responsive sign-in and dashboard
- `tests/`, `scripts/smoke_http.py`: automated regression and live integration checks
- `compose.yaml`, `compose.public.yaml`, `Caddyfile`, `.github/workflows/`: local and candidate cloud/CI configurations
- `docs/`: architecture, model card, security, verification, deployment and interview guide

## Limits

No real banking, real fraud labels, personally identifiable financial data, account recovery, MFA, financial compliance, independently validated access/security controls, external payments, or scale testing. SQLite per workspace is a single-host architecture. Authentication is for a limited public demo, not a banking identity platform. No claim of actual AWS deployment or real-world adoption. See SECURITY.md.
