"""Train the final decision layer (logistic regression over detector votes).

    python scripts/accuracy_report.py --real R --fake F --json-out rows.json
    python scripts/train_decider.py --rows rows.json --save

Input is the per-image vote dump written by ``accuracy_report.py --json-out``.
The features are the five detector votes in logit space; a missing vote is 0
(neutral). Output is ``backend/models/decider.json`` plus a leave-one-out
accuracy printed to the terminal. LOO is the honest number: it measures every
sample with a model that never saw it, which matters on a small set.

No scikit-learn: plain NumPy batch gradient descent, L2 regularised.
"""

import argparse
import json
import math
import os
import sys

import numpy as np

FEATURES = ["isitai", "commfor", "face_v2", "sdxl", "dima806"]
VOTE_CLIP = 0.005
DEFAULT_OUT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "models", "decider.json")
)


def _logit(p):
    p = min(max(float(p), VOTE_CLIP), 1 - VOTE_CLIP)
    return math.log(p / (1 - p))


def _vector(votes):
    return np.array([_logit(votes[f]) if f in votes else 0.0 for f in FEATURES], dtype=np.float64)


def _fit(X, y, l2=1.0, iters=4000, lr=0.1):
    n, d = X.shape
    w = np.zeros(d)
    b = 0.0
    for _ in range(iters):
        z = X @ w + b
        p = 1.0 / (1.0 + np.exp(-z))
        err = p - y
        gw = X.T @ err / n + l2 * w / n
        gb = err.mean()
        w -= lr * gw
        b -= lr * gb
    return w, float(b)


def _prob(w, b, x):
    return float(1.0 / (1.0 + math.exp(-(float(x @ w) + b))))


def _acc(probs, y):
    pred = (np.array(probs) >= 0.5).astype(int)
    return float((pred == y).mean())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", required=True, nargs="+", help="one or more JSON dumps from accuracy_report.py --json-out")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--l2", type=float, default=1.0)
    args = ap.parse_args()

    rows = []
    for path in args.rows:
        with open(path, "r", encoding="utf-8") as f:
            rows.extend(json.load(f))
    rows = [r for r in rows if r.get("votes") and len(r["votes"]) >= 3]
    if len(rows) < 10:
        raise SystemExit(f"only {len(rows)} usable rows; need at least 10")

    X = np.stack([_vector(r["votes"]) for r in rows])
    y = np.array([1 if r["truth"] == "fake" else 0 for r in rows])

    # Leave-one-out: every sample scored by a model trained without it.
    loo_probs = []
    for i in range(len(rows)):
        mask = np.ones(len(rows), dtype=bool)
        mask[i] = False
        w, b = _fit(X[mask], y[mask], l2=args.l2, iters=1500, lr=0.2)
        loo_probs.append(_prob(w, b, X[i]))
    loo = _acc(loo_probs, y)

    w, b = _fit(X, y, l2=args.l2)
    train_acc = _acc([_prob(w, b, x) for x in X], y)

    print(f"rows: {len(rows)}  ({int(y.sum())} fake / {int((1 - y).sum())} real)")
    print(f"train accuracy : {train_acc:.1%}")
    print(f"LOO accuracy   : {loo:.1%}   <- honest number")
    print("weights (logit space):")
    for name, wi in zip(FEATURES, w):
        print(f"  {name:8s} {wi:+.3f}")
    print(f"  bias     {b:+.3f}")

    if args.save:
        os.makedirs(os.path.dirname(args.out), exist_ok=True)
        payload = {
            "weights": {n: round(float(v), 4) for n, v in zip(FEATURES, w)},
            "bias": round(b, 4),
            "features": FEATURES,
            "trained_on": len(rows),
            "train_accuracy": round(train_acc, 4),
            "loo_accuracy": round(loo, 4),
            "note": "logistic regression over detector votes in logit space; "
                    "LOO accuracy is the reported quality",
        }
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=1)
        print(f"saved -> {args.out}")


if __name__ == "__main__":
    sys.exit(main())
