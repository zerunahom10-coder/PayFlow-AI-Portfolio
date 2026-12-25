# Talking about PayFlow AI Pro

## 60-second explanation
"PayFlow AI Pro is a simulated payment operations platform I use to demonstrate explainable machine learning and reliable banking software. Users register into isolated workspaces and invite a second reviewer. The API derives features from trusted balance and transfer history, predicts risk with a trained logistic regression model, and chooses approval, review or block. A separate reviewer can release a review only after funds and current risk are checked again. Completed payments write debit/credit entries and an outbox event atomically. Idempotency prevents double payment, including concurrent review retries. I used cookie authentication, role enforcement, SQLite workspace isolation, Docker and automated tests to make the project reproducible."

Be accurate: this is an AI-assisted portfolio project with fictional money and synthetic training labels, not a real bank or deployed commercial product. Explain your own contributions (requirements, running, testing, interpreting results and what you understand).

## Interview questions
1. Why did you use per-workspace databases? Easy single-host isolation and portable local demo. A server session, not a caller-supplied tenant ID, determines the DB.
2. Why scrypt? It is memory-hard, salted password hashing, not reversible encryption.
3. Why HttpOnly cookies and CSRF tokens? Prevent browser JavaScript from reading sessions; confirm state-changing requests from the intended client.
4. Why separate owner/reviewer roles? The person who initiates a flagged transaction cannot use the owner role to approve it. Reviewer permissions are deliberately limited.
5. Why recheck at approval? A pending review does not reserve funds; balances and risk features can change.
6. Why transactional outbox and double-entry accounting? All entries, the committed payment, audit and event agree; independent worker can recover after transient failure.
7. Why a trained logistic model? Portable inference, exact contributions, straightforward evaluation; a different model would require validation.
8. What do the metrics mean? 0.938 ROC AUC and 88.68% accuracy on held-out synthetic labels, not real fraud.
9. How would you scale/secure it for a real bank? Managed identity, account ownership, PostgreSQL, durable broker, real authorized labels, monitoring, review controls, access audits, independent security testing and regulations.
10. Where is it deployed? Describe only actual local/cloud results; CI/CD and candidate AWS Docker/TLS configurations are included but not yet run on GitHub/cloud.

## Suggested resume bullet (adapt to your actual contribution)
PayFlow AI Pro — AI-assisted payment simulation with trained explainable logistic regression (0.938 ROC AUC on synthetic holdout), secure cookie sessions, isolated workspaces, owner/reviewer roles, atomic ledger and idempotent review approvals; verified 29 automated backend tests and a local end-to-end HTTP smoke test.

Use only results you have personally verified or explicitly attribute to automated/assistant verification. Do not claim actual users, production fraud detection, AWS deployment or commercial adoption unless accomplished.
