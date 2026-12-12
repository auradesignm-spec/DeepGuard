"""Compare vote-combining rules offline on saved per-image rows.

    python scripts/eval_combiners.py rows1.json rows2.json ...

Rows come from ``accuracy_report.py --json-out``. Every rule is scored with
leave-one-out when it has fitted parameters, so the numbers are honest on small
sets. Nothing here changes the app; it tells us which rule to ship.
"""

import json
import math
import sys

import numpy as np

FEATURES = ["isitai", "commfor", "face_v2", "sdxl", "dima806"]
CLIP = 0.005
BASE_W = {"isitai": 1.30, "commfor": 1.25, "face_v2": 1.0, "sdxl": 1.0, "dima806": 0.7}


def logit(p):
    p = min(max(float(p), CLIP), 1 - CLIP)
    return math.log(p / (1 - p))


def sigmoid(z):
    return 1.0 / (1.0 + math.exp(-z))


def load(paths):
    rows = []
    for p in paths:
        with open(p, "r", encoding="utf-8") as f:
            for r in json.load(f):
                if r.get("votes") and len(r["votes"]) >= 3:
                    rows.append(r)
    return rows


def metrics(probs, y):
    acc = float(((np.array(probs) >= 0.5).astype(int) == y).mean())
    fp = int(((np.array(probs) >= 0.5) & (y == 0)).sum())
    fn = int(((np.array(probs) < 0.5) & (y == 1)).sum())
    return acc, fp, fn


def rank_auc(probs, y):
    pos = [p for p, t in zip(probs, y) if t == 1]
    neg = [p for p, t in zip(probs, y) if t == 0]
    if not pos or not neg:
        return float("nan")
    wins = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def rule_logit_mean(row):
    votes = row["votes"]
    tot = num = 0.0
    for k, v in votes.items():
        w = BASE_W.get(k, 1.0)
        tot += w
        num += w * logit(v)
    return sigmoid(num / tot)


def rule_max3(row):
    vals = sorted(row["votes"].values(), reverse=True)[:3]
    return float(np.mean(vals))


def fit_lr(X, y, l2=1.0, iters=3000, lr=0.1, nonneg=False):
    n, d = X.shape
    w = np.zeros(d)
    b = 0.0
    for _ in range(iters):
        p = 1.0 / (1.0 + np.exp(-(X @ w + b)))
        err = p - y
        gw = X.T @ err / n + l2 * w / n
        gb = err.mean()
        w -= lr * gw
        if nonneg:
            w = np.maximum(w, 0.0)
        b -= lr * gb
    return w, float(b)


def vector(row):
    return np.array([logit(row["votes"][f]) if f in row["votes"] else 0.0 for f in FEATURES])


def main():
    rows = load(sys.argv[1:])
    X = np.stack([vector(r) for r in rows])
    y = np.array([1 if r["truth"] == "fake" else 0 for r in rows])
    print(f"rows: {len(rows)} ({int(y.sum())} fake / {int((1 - y).sum())} real)\n")

    # fixed rules
    for name, fn in (("arbiter logit-mean", rule_logit_mean), ("mean of top-3 votes", rule_max3)):
        probs = [fn(r) for r in rows]
        acc, fp, fn_ = metrics(probs, y)
        print(f"{name:24s} acc={acc:.1%} fp={fp} fn={fn_} auc={rank_auc(probs, y):.3f}")

    # fitted rules, scored leave-one-out
    for l2 in (0.5, 1.0, 3.0):
        for nonneg in (False, True):
            probs = []
            for i in range(len(rows)):
                mask = np.ones(len(rows), dtype=bool)
                mask[i] = False
                w, b = fit_lr(X[mask], y[mask], l2=l2, iters=1200, lr=0.2, nonneg=nonneg)
                probs.append(sigmoid(float(X[i] @ w) + b))
            acc, fp, fn_ = metrics(probs, y)
            w, b = fit_lr(X, y, l2=l2, nonneg=nonneg)
            tag = "nonneg" if nonneg else "free"
            print(f"{'LR l2=' + str(l2):24s} [{tag}] LOO acc={acc:.1%} fp={fp} fn={fn_} "
                  f"auc={rank_auc(probs, y):.3f}  w={np.round(w, 2)} b={b:+.2f}")


if __name__ == "__main__":
    main()
