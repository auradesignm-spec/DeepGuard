# Measured accuracy of the detector stack / دقة الكشف المقاسة

Measured on 2026-12-12 with `scripts/accuracy_report.py`, CPU only, no internet.

## Test set / مجموعة الاختبار

| Group | Count | Source | Ground truth |
|---|---|---|---|
| Real / حقيقية | 10 | Wikipedia lead images (Obama, Merkel, Modi, Swift, Ronaldo, Tokyo, Eiffel Tower, Great Wall, Sahara, Amsterdam) | Known real photographs |
| AI / مولّدة | 7 | 6 diffusion generations of this session + 1 ChatGPT-edited PNG | Known synthetic |

The set is small. Treat the numbers as a first baseline, not a product claim.

المجموعة صغيرة. اعتبر الأرقام خط أساس أولي، لا وعداً للمنتج.

## Result / النتيجة

| Metric | Value |
|---|---|
| Accuracy (verdict rule) | 10/17 = **58.8%** |
| False positives (real called fake) | **0** |
| False negatives (fake called real) | 3 |
| Uncertain (review band) | 4 |
| AUC (fused fake probability) | 0.857 |

All 7 AI images were caught only when the C2PA manifest was present. After
metadata removal, 6 of 7 AI images are cleared or left uncertain.

كل صور AI السبع لم تُكشف إلا عبر بصمة C2PA. بعد حذف الميتاداتا، 6 من 7 تُقرأ
"حقيقية" أو "مراجعة".

## Per-model behaviour / سلوك كل نموذج

| Model | AUC | What the run showed |
|---|---|---|
| `sdxl` (Organika) | 0.729 | Best signal. Flags 5/6 AI images ≥ 0.68, but also scores 3 real portraits (Merkel, Ronaldo, Swift) ≥ 0.95. |
| `face_v2` (prithivML) | 0.386 | Chance level. Gives 0.75–0.81 to real faces and 0.20–0.76 to AI faces. |
| `dima806` | — | Uninformative. Gives 0.001 to an obviously generated portrait, 0.4 to real landscapes. |
| `commfor` | not run | Weights file `commfor_384.safetensors` is not in the repository. |

Tile-level scoring (3x3 crops, median) raised `sdxl` to AUC 0.829 and pulled
the worst real-photo score from 0.99 to 0.37, but it lowered AI-image scores
in the same measure, so accuracy stayed flat. Tenfold compute for no net gain
→ not adopted.

## Candidate models tested / نماذج بديلة جُرّبت

| Candidate | AUC | Verdict |
|---|---|---|
| `prithivMLmods/AI-vs-Deepfake-vs-Real-Siglip2` | 0.300 | Rejected: labels all 10 real photographs as AI with probability 1.000 |
| `Ateeqq/ai-vs-human-image-detector` | not tested | Weights download ran at ~110 KB/s; unusable in this environment |

## Conclusion / الخلاصة

The fusion and thresholds are not the bottleneck: the fusion already keeps
false alarms at zero. The bottleneck is model capability on generators
released after the training data. No re-weighting of these three models
raises AI recall; measured on the recorded votes, dropping or re-weighting
`dima806` lowers AUC (0.857 → 0.62–0.69).

الخلاصة: المشكلة ليست في الدمج أو الحدود، بل في قدرة النماذج نفسها على
المولّدات الحديثة. لا توجد إعادة وزن لهذه النماذج الثلاثة ترفع كشف صور AI.

A real accuracy jump needs one of:

1. **A commercial detection API** (paid vendor, per-image pricing) wired in as
   an extra voter. No such vendor is available in the connected services;
   the user must pick one and supply a key.
2. **Fine-tuning on current generators**: 5,000+ labelled images from SD3,
   Flux, Midjourney v6/v7, plus face-swap data. CPU-only training is not
   practical here.
3. **The CommFor weights** (`commfor_384.safetensors`, CVPR 2025, trained on
   4,803 generators), which the arbiter already weights highest at 1.25.

## How to re-measure / كيف تعيد القياس

```bash
cd backend
python scripts/accuracy_report.py --real <real_dir> --fake <fake_dir>
python scripts/accuracy_report.py --real <real_dir> --fake <fake_dir> --strip-metadata
```

`--strip-metadata` re-saves each sample with no EXIF/XMP/C2PA, which is the
case that matters after any upload to a social platform.
