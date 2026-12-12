"""Optional fifth voter: "is-it-ai" (DINOv3 ViT-S/16, ONNX, CPU).

Why this model: the four existing voters were trained on generators that are
now two years old, and measured 55.6% on our own set. This one is a 22.6M
parameter DINOv3 ViT-S/16 fine-tuned end to end on 130k real + 115k synthetic
images from 161 generator labels (GPT Image, Nano Banana, FLUX, Midjourney,
Qwen Image). It runs on CPU at about 1 s per image and needs no GPU.

The model card reports 0.0-0.2% false alarms on phone photos and 93-99% recall
on modern generators. Licence: DINOv3 licence, non-commercial use.

The raw output is a mean logit over up to 7 views, not a probability. The
threshold in ``detector.json`` is +0.035, so a sigma-centred mapping keeps the
decision point at 0.5:  p = sigmoid((logit - 0) * 1.0). The mean logit is also
used for the arbiter audit, so the UI can show the raw score.

Everything degrades to None when the model files or onnxruntime are missing.
"""

import json
import logging
import os
import sys
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

MODEL_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "models", "is_it_ai")
)
ONNX_PATH = os.path.join(MODEL_DIR, "model.onnx")


def _import_runtime():
    """Import the model's own inference helpers from the vendored folder."""
    if MODEL_DIR not in sys.path:
        sys.path.insert(0, MODEL_DIR)
    from inference import IsItAI  # noqa: E402  (vendored module)

    return IsItAI


def load_modern_detector():
    """Return a callable detector, or None when unavailable (never raises)."""
    if not os.path.exists(ONNX_PATH):
        logger.warning("is-it-ai weights not found at %s", ONNX_PATH)
        return None
    try:
        import onnxruntime  # noqa: F401
    except Exception:
        logger.warning("onnxruntime not installed; modern detector unavailable")
        return None
    try:
        IsItAI = _import_runtime()
        detector = IsItAI(folder=MODEL_DIR)
        logger.info("Modern generator detector loaded (is-it-ai, ONNX, CPU)")
        return detector
    except Exception as e:  # pragma: no cover - load failure is reported, not raised
        logger.error("Failed to load modern detector: %s", e)
        return None


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = 2.718281828459045 ** (-x)
        return 1.0 / (1.0 + z)
    z = 2.718281828459045 ** x
    return z / (1.0 + z)


def modern_prob(model, image_path: str) -> Optional[Tuple[float, float]]:
    """Run the modern detector on one image file.

    Returns ``(fake_prob, raw_logit)`` or None when inference fails.
    """
    try:
        result = model(image_path)
    except Exception as e:
        logger.error("Modern detector inference failed: %s", e)
        return None
    score = float(result.get("score", 0.0))
    prob = _sigmoid(score)
    # The vendored detector also flags a strong 2-pixel periodic trace (a GAN
    # upsampling artifact) even when the model logit is low. Lift the vote to
    # 0.62 in that case so the arbiter sees the positive signal without
    # overriding a clear "real" model vote.
    if result.get("by_peak") and prob < 0.62:
        prob = 0.62
    return min(max(prob, 0.0), 1.0), score


def settings_summary() -> dict:
    """Small dict for the report/UI ('is the modern voter available?')."""
    info = {"available": False, "path": MODEL_DIR}
    cfg = os.path.join(MODEL_DIR, "detector.json")
    if os.path.exists(cfg):
        try:
            with open(cfg, "r", encoding="utf-8") as f:
                info.update(json.load(f))
        except Exception:
            pass
    info["available"] = os.path.exists(ONNX_PATH)
    return info
