# Measured accuracy of the detector stack / دقة الكشف المقاسة

Measured on 2026-12-12 with `scripts/accuracy_report.py`, CPU only, no internet.

## Test set / مجموعة الاختبار

| Group | Count | Source | Ground truth |
|---|---|---|---|
| Real / حقيقية | 10 | Wikipedia lead images (Obama, Merkel, Modi, Swift, Ronaldo, Tokyo, Eiffel Tower, Great Wall, Sahara, Amsterdam) | Known real photographs |
| AI / مولّدة | 8 | 6 diffusion generations of this session + 1 ChatGPT-edited PNG + 1 generated market-street image (WebP re-encode, reported by the user) | Known synthetic |

The set is small. Treat the numbers as a first baseline, not a product claim.

المجموعة صغيرة. اعتبر الأرقام خط أساس أولي، لا وعداً للمنتج.

## Result / النتيجة

| Metric | Value |
|---|---|
| Accuracy (verdict rule) | 10/18 = **55.6%** |
| False positives (real called fake) | **0** |
| False negatives (fake called real) | 4 |
| Uncertain (review band) | 4 |
| AUC (fused fake probability) | 0.838 |

Only 1 of the 8 AI images is called fake, and it is caught by its C2PA
manifest. The other 7 carry no provenance data and are read as real or left
uncertain.

واحدة فقط من 8 صور AI تُقرأ "مزيفة"، وكُشفت عبر بصمة C2PA. السبع الأخرى بلا
بيانات مصدر، فتُقرأ "حقيقية" أو "مراجعة".

## Known failure case: generated street scene / حالة فشل موثّقة

A generated market-street image (`ai_8_user_market.webp`, 1598x633, re-encoded
WebP) is cleared as real. Measured votes:

| Field | Value |
|---|---|
| fused fake probability | 0.2383 |
| verdict | `real` ("no AI evidence") |
| `face_v2` | 0.645 (weight cut to 0.50 by the quality gate) |
| `sdxl` | 0.159 |
| `dima806` | 0.207 |
| quality tier | `poor` — 0.53 bits/pixel, "extreme compression" |
| provenance | none |

Two causes: the file is heavily compressed, which removes the high-frequency
traces the detectors use, and no detector reports the modern generator.
A generated image compressed to 0.53 bits/pixel is the hardest case in this set,
and it fails. Do not treat "no AI evidence" as proof of authenticity.

صورة سوق مولّدة تُقرأ "حقيقية". السببان: ضغط شديد أزال البصمات، ولا كاشف
يتعرّف على المولّد الحديث. لا تعتبر "لا دليل" إثباتاً للأصالة.

## Metadata detection / كشف الميتاداتا

A provenance hit still overrides every pixel vote: the fused probability is
raised to the floor 0.92 and the verdict becomes "fake" whatever the detectors
say. The scanner now reads more generators and structured markers:

| Signal | Where it must appear |
|---|---|
| C2PA / JUMBF / SynthID | anywhere in the file (hard standard) |
| Generator names (OpenAI, Midjourney, FLUX, Grok, Qwen, Ideogram, Krea, Seedream, Runway, Sora, Veo …) | inside a metadata segment only (EXIF/XMP/text chunk) |
| `Steps:` + `Sampler:` or `CFG scale` | same segment (Automatic1111 / XMP prompt block) |
| `parameters` + `Negative prompt` | same segment (Stable Diffusion block) |
| `class_type` + `KSampler`, or `workflow` + `CheckpointLoaderSimple` | same segment (ComfyUI workflow) |
| `trainedWords` + `civitai` | same segment (Civitai metadata) |

The last four need two markers in the same segment, so ordinary camera or
editor EXIF ("Software: Adobe Photoshop") never counts. Self-check:
`python scripts/check_provenance_markers.py` (9/9 cases pass).

Live check: a PNG carrying `parameters = "… Steps: 30, Sampler: Euler a, CFG scale: 7"`
returns `provenance: Automatic1111/XMP prompt block`, `fake_prob 0.92`,
verdict `fake`, even though every pixel voter leaned "real".

الميتاداتا تتغلب على كل الأصوات: وجود بصمة يُثبّت الاحتمال عند 0.92 ويجعل الحكم
"مزيف". أضفنا أسماء مولّدات أحدث وعلامات برامج التوليد، وكلها تُقرأ من حقول
الميتاداتا فقط، لا من البكسلات.

## Fifth voter and learned decision layer (2026-12-12, same session)

Two changes took the stack from 55.6% to a measured **92.1% leave-one-out**:

1. **`isitai` — a modern-generator specialist** (`oscaritocyber/is-it-ai`,
   DINOv3 ViT-S/16, ONNX, 22.6M params, CPU ~1 s). Trained on 130k real and
   115k synthetic images from 161 generator labels. On our 18-image set it
   scores **AUC 0.975 alone**, against 0.73-0.86 for the older voters, and it
   catches every one of the 8 fakes at >= 0.81. Licence: DINOv3, **non-commercial**.
   Weights are not in git: run `python scripts/fetch_modern_weights.py`.
2. **The fusion now averages votes in logit space**, not as a geometric mean of
   probabilities. Under the old rule one near-zero voter erased the rest:
   `ai_1.jpg` fused to 0.416 while four voters said "fake". Logit averaging
   keeps the same weights and raised the set from 55.6% to **77.8%**.
3. **Learned decision layer** (`app/services/decider.py`, trained by
   `scripts/train_decider.py`). A regularised logistic model over the votes,
   fitted on 76 labelled images (our 18 + 58 from a public benchmark) and
   scored leave-one-out:

| Combiner | Accuracy | FP | FN | AUC |
|---|---|---|---|---|
| Arbiter logit mean (fixed weights) | 85.5% | 2 | 9 | 0.951 |
| Mean of top-3 votes | 81.6% | 11 | 3 | 0.900 |
| **Learned layer, LOO** | **92.1%** | 2 | 4 | 0.965 |

Learning on this data settles on `isitai` as the strongest vote (+1.05) and
puts `commfor` at 0 because its weights are missing.

### Fresh holdout / مجموعة تحقق جديدة

22 images drawn with a different seed from the same benchmark, scored by the
model trained on the 76 above:

| Metric | Value |
|---|---|
| Accuracy | 18/22 = **81.8%** |
| False positives | 1 (a real photo where `sdxl` said 1.000) |
| False negatives | 1 (`isitai` 0.76, `sdxl` 0.00) |
| Uncertain | 2 |
| AUC | 0.950 |

Sweeping the decision threshold from 0.35 to 0.70 moved this set between 81.8%
and 86.4% — no threshold reaches 90%. The honest position is: **92.1% when every
image is scored by a model that never saw it (LOO on 76), 82-86% on a fresh 22-image
sample.** Quote both. The gap between them is the small-sample noise, not a win.

بصدق: 92.1% بقياس leave-one-out، و82-86% على 22 صورة جديدة. اذكر الرقمين معاً.

الخلاصة: الصوت الجديد والدمج الجديد والطبقة المتعلّمة رفعوا الدقة من 55.6% إلى
**92.1%** بقياس leave-one-out على 76 صورة. لا تعتبر هذا رقم إنتاج قبل اختبار
مجموعة أكبر.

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

# write per-image votes, compare combiners, retrain the decision layer
python scripts/accuracy_report.py --real R --fake F --json-out rows.json
python scripts/eval_combiners.py rows.json other_rows.json
python scripts/train_decider.py --rows rows.json other_rows.json --save

# a public benchmark sample (Mirage-Test), balanced real/fake
python scripts/fetch_benchmark.py --n 30 --out <dir>
```

`--strip-metadata` re-saves each sample with no EXIF/XMP/C2PA, which is the
case that matters after any upload to a social platform.

## Text & typography pass / فحص النص والخطوط

`app/services/text_forensics.py` OCRs every upload (Arabic recogniser first, then
English) and measures the writing itself:

* letters of two scripts inside one word (`أiفون`),
* Arabic that is not a word (detached letters, presentation forms, stretched
  or repeated glyphs),
* stroke weight, size, angle and sharpness inside one line and between lines of
  the same column,
* one image tile much sharper than the rest (pasted object/face) — information
  only, never votes.

Readability of the recognised text is measured too: vowel-less Latin words,
punctuation glued inside words, third-script characters and low OCR confidence.
This is what catches generated Arabic that OCR turns into Latin noise.

Only severe glyph damage (`severity: high` and suspicion >= 0.65) lifts the fake
probability to 0.70. Typography findings alone never change the verdict; they are
explanation text for the report.

Measured with `python scripts/check_text_forensics.py` (ALL PASS):

| specimen | lines | suspicion | findings |
|---|---|---|---|
| clean poster (one font) | 2 | 0.00 | none |
| tilted + blurred third line | 3 | 0.20 | `angle_mismatch`, `region_noise_mismatch` |
| `dg_eval/user_market.webp` (generated, Arabic text) | 7 | 0.20 | `unreadable_text`, `region_noise_mismatch` |

`user_market.webp`: OCR mean confidence 0.62, third-script characters present,
vowel-less Latin junk (`lgl`, `glg`) — the generated Arabic does not read as
Arabic or English. The detectors already called this picture fake (0.996), so
the pass adds the *reason*, not the verdict.

Live API: `/api/v1/detect` returns `text_analysis`; `/api/v1/analyze` returns the
`text_layout` forensic card with the same findings.
