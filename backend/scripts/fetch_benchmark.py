"""Download a balanced sample of a public AI-image benchmark for measurement.

    python scripts/fetch_benchmark.py --n 30 --out <dir>

Uses Yunncheng/Mirage-Test (ICML 2026 OmniAID release): folders named
``Category/0_real`` and ``Category/1_fake``. Files are fetched one by one so we
never download the full 41 GB dataset. The output layout is::

    <out>/real/*.jpg      <out>/fake/*.jpg

Nothing here is imported by the app; it only builds a measurement set.
"""

import argparse
import json
import os
import random
import sys
from collections import defaultdict

from huggingface_hub import hf_hub_download

REPO = "Yunncheng/Mirage-Test"
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30, help="images per class")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    from huggingface_hub import list_repo_files

    rng = random.Random(args.seed)
    files = [f for f in list_repo_files(REPO, repo_type="dataset") if f.lower().endswith(IMAGE_EXTS)]
    by_class = defaultdict(list)
    for f in files:
        parts = f.split("/")
        if len(parts) < 3:
            continue
        cat, label = parts[0], parts[1]
        if label == "0_real":
            by_class["real"].append((cat, f))
        elif label == "1_fake":
            by_class["fake"].append((cat, f))

    for cls in ("real", "fake"):
        items = sorted(by_class[cls])
        cats = sorted({c for c, _ in items})
        per_cat = max(1, args.n // max(1, len(cats)))
        picked = []
        for cat in cats:
            pool = [f for c, f in items if c == cat]
            rng.shuffle(pool)
            picked.extend(pool[:per_cat])
        picked = picked[: args.n]
        target = os.path.join(args.out, cls)
        os.makedirs(target, exist_ok=True)
        print(f"{cls}: {len(picked)} images from {len(cats)} categories", flush=True)
        for i, rel in enumerate(picked):
            try:
                path = hf_hub_download(REPO, rel, repo_type="dataset")
                ext = os.path.splitext(rel)[1]
                dst = os.path.join(target, f"{cls}_{i:03d}{ext}")
                if not os.path.exists(dst):
                    with open(path, "rb") as src, open(dst, "wb") as out:
                        out.write(src.read())
                print(f"  {i+1}/{len(picked)} {rel}", flush=True)
            except Exception as e:
                print(f"  FAILED {rel}: {e}", flush=True)
    print("done", json.dumps({"real": len(os.listdir(os.path.join(args.out, 'real'))), "fake": len(os.listdir(os.path.join(args.out, 'fake')))}))


if __name__ == "__main__":
    sys.exit(main())
