"""Final decision layer: one learned model over every detector's vote.

The five detectors vote independently. ``_arbiter_fuse`` combines those votes
with hand-set weights. This module adds the *learned* final stage the project
wanted: a logistic regression trained on labelled samples that maps the five
votes to one probability, so the weights come from measurement instead of
guesswork (for example: dima806 votes are close to noise on our data and get a
weight near zero, while the modern-generator specialist carries most of the
signal).

The layer is optional by design:

* no ``backend/models/decider.json``  -> the arbiter result is used unchanged;
* fewer than 3 voters present         -> fall back (a 2-vote decision is not a
  trained model, it is a coin toss);
* any error                          -> fall back, never raise.

The file is produced by ``scripts/train_decider.py``, which also prints a
leave-one-out accuracy so the saved model never claims more than it measured.
"""

import json
import logging
import math
import os
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

DECIDER_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "models", "decider.json")
)
VOTE_CLIP = 0.005
MIN_VOTERS = 3

_CACHE: Optional[Dict] = None
_CACHE_LOADED = False


def _logit(p: float) -> float:
    p = min(max(float(p), VOTE_CLIP), 1.0 - VOTE_CLIP)
    return math.log(p / (1.0 - p))


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def load_decider(force_reload: bool = False) -> Optional[Dict]:
    """Load the trained weights once. Returns None when not trained yet."""
    global _CACHE, _CACHE_LOADED
    if _CACHE_LOADED and not force_reload:
        return _CACHE
    _CACHE_LOADED = True
    _CACHE = None
    if not os.path.exists(DECIDER_PATH):
        return None
    try:
        with open(DECIDER_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data.get("weights"), dict):
            logger.warning("decider.json has no weights map; ignoring")
            return None
        _CACHE = data
    except Exception as e:
        logger.error("Failed to load decider.json: %s", e)
    return _CACHE


def decide(votes: Dict[str, float]) -> Optional[Tuple[float, Dict]]:
    """Learned final probability, or None when the layer cannot be applied."""
    model = load_decider()
    if model is None or len(votes) < MIN_VOTERS:
        return None
    weights = model["weights"]
    z = float(model.get("bias", 0.0))
    used = {}
    for name, value in votes.items():
        w = float(weights.get(name, 0.0))
        if w == 0.0:
            continue
        z += w * _logit(value)
        used[name] = w
    if not used:
        return None
    return _sigmoid(z), {
        "trained_on": model.get("trained_on"),
        "loo_accuracy": model.get("loo_accuracy"),
        "weights": used,
    }


def describe() -> Dict:
    """Small status dict for the report/UI."""
    model = load_decider()
    if model is None:
        return {"available": False, "path": DECIDER_PATH}
    return {
        "available": True,
        "path": DECIDER_PATH,
        "trained_on": model.get("trained_on"),
        "loo_accuracy": model.get("loo_accuracy"),
        "weights": model.get("weights"),
    }
