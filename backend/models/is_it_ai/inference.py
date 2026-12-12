"""Is It AI? — run the detector on image files with ONNX Runtime (no PyTorch needed).

    pip install onnxruntime numpy pillow opencv-python
    python inference.py picture.jpg [more pictures...]
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime

from spectral import peak_strength
from views import inference_views, load

HERE = Path(__file__).resolve().parent


class IsItAI:
    def __init__(self, folder=HERE, providers=('CPUExecutionProvider',)):
        folder = Path(folder)
        self.settings = json.loads((folder/'detector.json').read_text())
        self.session = onnxruntime.InferenceSession(str(folder/'model.onnx'), providers=list(providers))

    def __call__(self, path):
        image = load(path)                                  # EXIF rotation, transparency over white, RGB
        logits = self.session.run(None, {'views': inference_views(image)})[0]
        score = float(logits.mean())                        # a logit, not a probability
        peak = peak_strength(image)                         # None under 512 px or on flat pictures
        by_model = score >= self.settings['model_threshold']
        by_peak = peak is not None and peak >= self.settings['peak_threshold']
        return dict(ai=bool(by_model or by_peak), by_model=bool(by_model), by_peak=bool(by_peak),
                    score=score, peak=peak, views=len(logits))


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    detector = IsItAI()
    for name in sys.argv[1:]:
        r = detector(name)
        verdict = 'Probably AI-generated' if r['ai'] else 'No signs of AI'
        peak = 'n/a' if r['peak'] is None else f"{r['peak']:.2f}"
        print(f"{name}: {verdict}  (model {r['score']:+.2f}, 2px pattern {peak})")
