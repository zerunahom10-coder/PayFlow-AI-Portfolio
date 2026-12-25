"""Train and export an explainable classifier from explicitly synthetic data.
Run from the project root: python -m ml.train
No customer records or external services are used.
"""
import json
import math
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score, average_precision_score, confusion_matrix, precision_score,
    recall_score, f1_score, roc_auc_score, brier_score_loss,
)
from sklearn.model_selection import train_test_split

FEATURES = ["balance_fraction", "relative_amount_log2", "recent_transfers", "new_recipient", "amount_log2"]
SEED = 42
MODEL = Path(__file__).resolve().parents[1] / "app" / "risk_model.json"


def generate(n=24000):
    rng = np.random.default_rng(SEED)
    # Diverse fictional transfer contexts, including a minority of extreme bursts.
    balance = np.exp(rng.uniform(np.log(200), np.log(20000), n))
    fraction = rng.beta(1.2, 3.8, n)
    extreme = rng.random(n) < .20
    fraction[extreme] = rng.uniform(.55, .99, extreme.sum())
    amount = np.maximum(.01, balance * fraction)
    typical = np.exp(rng.uniform(np.log(60), np.log(1200), n))
    recent = np.minimum(rng.poisson(1.0, n) + extreme * rng.integers(1, 8, n), 12)
    new = rng.binomial(1, np.where(extreme, .65, .28))
    x = np.column_stack((fraction, np.minimum(np.log2(1 + amount / typical), 8),
                         recent, new, np.minimum(np.log2(1 + amount / 100), 10)))
    # The simulation's label generator models risk with noise. It is NOT bank data,
    # and the learned metrics measure agreement with this artificial process only.
    latent = -6.15 + x @ np.array([3.0, .70, .45, .90, .25]) + rng.normal(0, .45, n)
    y = rng.binomial(1, 1 / (1 + np.exp(-latent)))
    return x, y


def train():
    x, y = generate()
    xt, xv, yt, yv = train_test_split(x, y, test_size=.25, random_state=SEED, stratify=y)
    model = LogisticRegression(max_iter=1000, random_state=SEED)
    model.fit(xt, yt)
    p = model.predict_proba(xv)[:, 1]
    pred = p >= .5
    metrics = {
        "samples": len(x), "training_samples": len(xt), "test_samples": len(xv),
        "test_positive_rate": round(float(yv.mean()), 4),
        "roc_auc": round(float(roc_auc_score(yv, p)), 4),
        "average_precision": round(float(average_precision_score(yv, p)), 4),
        "accuracy": round(float(accuracy_score(yv, pred)), 4),
        "precision": round(float(precision_score(yv, pred, zero_division=0)), 4),
        "recall": round(float(recall_score(yv, pred, zero_division=0)), 4),
        "f1": round(float(f1_score(yv, pred, zero_division=0)), 4),
        "brier": round(float(brier_score_loss(yv, p)), 4),
        "confusion_matrix": confusion_matrix(yv, pred).tolist(),
        "evaluation_threshold": .5,
    }
    artifact = {
        "version": "payflow-logistic-v1", "algorithm": "Logistic regression",
        "dataset": "Synthetic transfer scenarios (seed 42)", "seed": SEED,
        "features": FEATURES, "weights": model.coef_[0].tolist(),
        "intercept": float(model.intercept_[0]),
        "policy": {"review": .45, "block": .8}, "metrics": metrics,
    }
    # Verify portable inference matches scikit-learn (no pickle or runtime dependency).
    z = xv @ np.array(artifact["weights"]) + artifact["intercept"]
    assert np.max(np.abs(p - 1 / (1 + np.exp(-z)))) < 1e-12
    MODEL.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics, indent=2))
    return artifact


if __name__ == "__main__":
    train()
