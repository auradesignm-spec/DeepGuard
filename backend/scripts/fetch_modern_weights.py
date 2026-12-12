"""Download the "is-it-ai" detector files into backend/models/is_it_ai.

    python scripts/fetch_modern_weights.py

The ONNX weights (90 MB) and the model's own helper modules are not in git.
This script fetches them and prints the resulting path. Run it once after a
fresh clone; the fifth voter stays disabled until the files exist.
"""

import os
import sys

from huggingface_hub import snapshot_download

TARGET = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "models", "is_it_ai"))
REPO = "oscaritocyber/is-it-ai"


def main() -> int:
    print(f"downloading {REPO} -> {TARGET}")
    snapshot_download(
        REPO,
        local_dir=TARGET,
        allow_patterns=["*.py", "*.json", "*.onnx", "*.md"],
    )
    onnx = os.path.join(TARGET, "model.onnx")
    if not os.path.exists(onnx):
        print("model.onnx is missing after the download", file=sys.stderr)
        return 1
    print(f"ok: {onnx} ({os.path.getsize(onnx) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
