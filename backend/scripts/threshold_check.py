"""How much does the decision threshold change accuracy?

    python scripts/threshold_check.py --train rows_a.json rows_b.json --test rows_c.json

Fits the learned layer on the train rows (leave-one-out report) and scores the
test rows at several thresholds. Explanatory only: the shipped threshold is
0.5 unless this says otherwise.
"""

import argparse
import json
import math
import sys

import numpy as np

FEATURES = ["isitai", "commfor", "face_v2", "sdxl", "dima806"]
CLIP = 0.005


def logit(p):
    p = min(max(float(p), CLIP), 1 - CLIP)
    return math.log(p / (1 - p))


def vec(votes):
    return np.array([logit(votes[f]) if f in votes else 0.0 for f in FEATURES])


def fit(X, y, l2=1.0, iters=3000, lr=0.1):
    w = np.zeros(X.shape[1])
    b = 0.0
    n = len(y)
    for _ in range(iters):
        p = 1.0 / (1.0 + np.exp(-(X @ w + b)))
        err = p - y
        w -= lr * (X.T @ err / n + l2 * w / n)
        b -= lr * float(err.mean())
    return w, float(b)


def rows(path):
    out = []
    for p in path:
        with open(p, "r", encoding="utf-8") as f:
            out.extend([r for r in json.load(f) if r.get("votes") and len(r["votes"]) >= 3])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", nargs="+", required=True)
    ap.add_argument("--test", nargs="+", required=True)
    args = ap.parse_args()

    tr = rows(args.train)
    X = np.stack([vec(r["votes"]) for r in tr])
    y = np.array([1 if r["truth"] == "fake" else 0 for r in tr])
    w, b = fit(X, y)

    loo = []
    for i in range(len(tr)):
        m = np.ones(len(tr), dtype=bool)
        m[i] = False
        ww, bb = fit(X[m], y[m], iters=1200, lr=0.2)
        loo.append(1.0 / (1.0 + math.exp(-(float(X[i] @ ww) + bb))))

    te = rows(args.test)
    Xt = np.stack([vec(r["votes"]) for r in te])
    yt = np.array([1 if r["truth"] == "fake" else 0 for r in te])
    pt = [1.0 / (1.0 + math.exp(-(float(x @ w) + b))) for x in Xt]

    print(f"train n={len(tr)}  test n={len(te)}")
    for t in (0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7):
        loo_acc = float(((np.array(loo) >= t).astype(int) == y).mean())
        te_acc = float(((np.array(pt) >= t).astype(int) == yt).mean())
        fp = int(((np.array(pt) >= t) & (yt == 0)).sum())
        fn = int(((np.array(pt) < t) & (yt == 1)).sum())
        print(f"  thr={t:.2f}  LOO={loo_acc:.1%}  test={te_acc:.1%} (fp={fp} fn={fn})")


if __name__ == "__main__":
    sys.exit(main())
