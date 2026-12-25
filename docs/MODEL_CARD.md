# Model card: PayFlow logistic regression v1

## Intended use
Educational model for fictional transfers; demonstrates a full model lifecycle, real trained weights, local inference, explanation, risk policy and idempotent decision audit. Never use for real banking, lending, identity, eligibility or consequential decisions.

## Training and evaluation
`python -m ml.train` generates 24,000 synthetic contexts using NumPy seed 42. Typical and available amounts, previous outgoing counts and recipient history are sampled across fictional ordinary and extreme scenarios. A probabilistic label generator uses these inputs plus noise; labels are synthetic, not actual fraud. A stratified 75/25 split (18,000/6,000) is held out from fitting. Logistic regression is fitted by scikit-learn 1.8.0, with max_iter=1000. Inference parity was asserted to within 1e-12 against scikit-learn predictions across the held-out set. There is no downloaded dataset and no actual personal data.

| Held-out metric | Value |
|---|---:|
| ROC AUC | 0.9379 |
| Average precision | 0.8682 |
| Accuracy | 88.68% |
| Precision | 81.57% |
| Recall | 73.06% |
| F1 | 0.7708 |
| Brier score | 0.0816 |
| Positive label rate | 26.05% |

Classification threshold: 0.50. Confusion matrix (actual row / predicted column): TN=4179, FP=258, FN=421, TP=1142. This is not performance on real fraud, and the artificial prevalence is not representative of actual banking. No external validation or test across time, geography or groups. Scores are outputs of a synthetic classifier, not calibrated real-world probabilities.

## Features and explanations
- Transfer amount / available balance (0–1)
- log2(1 + amount / typical transfer amount), clipped to 8
- Count of successful outgoing transfers over past ten minutes, clipped to 12
- Recipient never previously paid (0/1)
- log2(1 + amount in USD / $100), clipped to 10

Typical transfer is the average of the last 20 completed outgoing transfers, or a $250 fallback. Recent counts and recipient history use completed transfers only. Logarithms compress skewed values. The model uses learned coefficients and intercept; the exact explanation is intercept plus the sum of feature values multiplied by their learned coefficients, in log-odds units. The sigmoid converts this to the model score. This is not a SHAP implementation. All features used for gating originate on the server.

## Decision policy
Score <45 approved; 45 to below 80 review; 80+ blocked. These demonstration thresholds were selected for the project, not tuned to a real-world cost objective. Review records do not reserve money. A separate invited reviewer can approve or reject; approval rechecks funds and risk and cannot release a now-blocked payment. Decisions and reviewer resolutions are separate records. An invalid or insufficient-funds request fails before risk assessment. Preview is read-only, and final scoring occurs under the ledger transaction lock. The assessed decision is persisted even if declined. Retries use the decision from the original request instead of recalculating. Historical transfers from before v2 have no AI score.

## Failure and risk
A model error causes the transfer transaction to roll back; misclassification is possible and risks may change over time. A blocked request is not proof of fraud. The synthetic generator embeds assumed relationships, so high held-out performance primarily reflects learning that generator. The model sees no device fingerprint, geolocation, external recipient, merchant, user demographics or actual fraud investigation history. Repeated failed attempts are not included in the history feature. Production would require authentic authorized data, drift and bias monitoring, human review and explanations, cost-sensitive policy validation, access control, risk-team approval, monitoring and independent validation. The demo supplies role-separated simulated review and a local audit, but not production validation, monitoring or governance.
