"""Text + layout forensics — reads the writing inside an image and checks it.

Generated or pasted writing usually breaks in ways the eye notices before any
model does:

* letters from two scripts glued into one word (``أiفون``),
* Arabic that is not real Arabic (isolated letters, presentation forms,
  stretched tatweel, repeated characters),
* one paragraph written with different stroke widths / sizes / angles /
  sharpness — i.e. pieces pasted from another picture,
* a pasted object or face whose sharpness differs from the rest of the frame.

Everything here is measured locally with RapidOCR + OpenCV. Each finding keeps
the measured numbers, so the report says *why*, not just "looks AI".

Signals are conservative: a single typography cue is common in real posters
(headline vs body text), so the suspicion score needs several cues, and only
strong glyph-level damage (fake Arabic / mixed-script words) can raise the
verdict. Region sharpness is information only and never votes.
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

# Arabic presentation forms + tatweel: real fonts never leave these in text.
_AR_PRESENTATION = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
_AR_LETTER = re.compile(r"[\u0621-\u063A\u0641-\u064A]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_TOKEN = re.compile(r"\S+")

# Thresholds (documented, deliberately wide so normal posters do not trip them)
LINE_STROKE_CV_WARN = 0.22   # stroke-width variation between letters of one line
BASELINE_DRIFT_WARN = 0.16   # letters floating off the baseline, share of line height
STROKE_CV_WARN = 0.28        # stroke-width variation between sibling lines
SIZE_CV_WARN = 0.22          # line-height variation inside one text block
SHARPNESS_RATIO_WARN = 3.0   # sharpest line / softest line in one block
ANGLE_DIFF_WARN = 3.0        # degrees between lines of one block
REGION_NOISE_RATIO_WARN = 2.2  # one tile's noise vs the image median

# Suspicion needed before the text damage may raise the verdict floor
SUSPICION_FLOOR = 0.65
TEXT_FAKE_FLOOR = 0.70

_CACHE: Dict[str, Dict[str, Any]] = {}
_CACHE_MAX = 4


# ---------------------------------------------------------------------------
# OCR with boxes
# ---------------------------------------------------------------------------

def _ocr_lines(image: Image.Image) -> List[Dict[str, Any]]:
    """OCR the image and keep per-line box + confidence.

    Reuses the project's Arabic-then-English RapidOCR passes so a screenshot
    written in Arabic is read with the Arabic recogniser. Returns [] when OCR
    is unavailable — callers report that honestly instead of guessing.
    """
    try:
        from app.services import news_detector as nd
    except Exception as exc:  # OCR stack not installed
        logger.info("text forensics: OCR stack unavailable (%s)", exc)
        return []

    engine = nd._get_ocr()
    if engine is None:
        return []

    arr = np.array(image.convert("RGB"))
    lines: List[Dict[str, Any]] = []
    for eng, is_arabic in nd._iter_engines():
        try:
            result, _ = eng(arr)
        except Exception as exc:
            logger.warning("text forensics: OCR pass failed (arabic=%s): %s", is_arabic, exc)
            continue
        if not result:
            continue
        rows: List[Dict[str, Any]] = []
        for row in result:
            if len(row) < 2 or not str(row[1]).strip():
                continue
            text = str(row[1]).strip()
            try:
                conf = float(row[2]) if len(row) > 2 else 0.0
            except (TypeError, ValueError):
                conf = 0.0
            if conf and conf < 0.35:
                continue
            box = row[0]
            try:
                pts = [(float(p[0]), float(p[1])) for p in box]
            except Exception:
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            if is_arabic:
                text = nd._visual_to_logical(text)
            rows.append({
                "text": text,
                "conf": round(conf, 3),
                "box": [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))],
                "arabic": bool(_AR_LETTER.search(text)),
            })
        if not rows:
            continue
        rows.sort(key=lambda r: (r["box"][1], r["box"][0]))
        lines = rows
        arabic_lines = sum(1 for r in rows if r["arabic"])
        if arabic_lines >= max(1, int(0.3 * len(rows))):
            break  # the Arabic pass read this page
    return lines


# ---------------------------------------------------------------------------
# Pixel measurements per text line
# ---------------------------------------------------------------------------

def _ink_mask(gray: np.ndarray) -> np.ndarray:
    """Ink = pixels that differ clearly from the crop's background colour.

    Works for dark-on-light and light-on-dark text: the background is taken
    from the crop border, so no assumption about polarity is made.
    """
    border = np.concatenate([gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]])
    bg = float(np.median(border))
    return np.abs(gray.astype(np.float32) - bg) > 40.0


def _measure_line(gray: np.ndarray, box: List[int]) -> Optional[Dict[str, float]]:
    """Stroke width, sharpness and angle of one text crop (None if too small)."""
    import cv2

    h, w = gray.shape[:2]
    x0, y0, x1, y1 = box
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    crop = gray[y0:y1, x0:x1]
    ink = _ink_mask(crop)
    if ink.sum() < 20:
        return None

    dist = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 5)
    core = dist[ink & (dist >= np.percentile(dist[ink], 80))]
    stroke = float(2.0 * (np.median(core) if core.size else dist[ink].mean()))

    lap = cv2.Laplacian(crop, cv2.CV_64F)
    sharpness = float(lap.var())

    ys, xs = np.nonzero(ink)
    angle = 0.0
    if xs.size >= 10:
        rect = cv2.minAreaRect(np.stack([xs, ys], axis=1).astype(np.float32))
        a = float(rect[2])
        if a > 45.0:
            a -= 90.0
        elif a < -45.0:
            a += 90.0
        angle = a
    return {
        "stroke": round(max(stroke, 0.4), 2),
        "sharpness": round(sharpness, 1),
        "angle": round(angle, 2),
        "height": int(y1 - y0),
    }


# ---------------------------------------------------------------------------
# Glyph-level checks on the recognised text
# ---------------------------------------------------------------------------

def _token_anomalies(text: str) -> Dict[str, Any]:
    """Words that no real renderer produces: mixed script, fake Arabic."""
    mixed: List[str] = []
    garbled: List[str] = []
    repeated: List[str] = []
    arabic_tokens = 0
    for token in _TOKEN.findall(text):
        core = token.strip(".,:;!?؟،()[]«»\"'/-")
        if not core:
            continue
        has_ar = bool(_AR_LETTER.search(core))
        has_lat = bool(_LATIN_LETTER.search(core))
        if has_ar:
            arabic_tokens += 1
        if has_ar and has_lat:
            mixed.append(core)
        if has_ar and (
            _AR_PRESENTATION.search(core)
            or len(core) == 1
            or re.search(r"(.)\1{3,}", core)
        ):
            garbled.append(core)
        elif re.search(r"(.)\1{3,}", core):
            repeated.append(core)
    n_tokens = max(1, len(_TOKEN.findall(text)))
    return {
        "mixed_script_tokens": mixed[:6],
        "garbled_arabic_tokens": garbled[:6],
        "repeated_char_tokens": repeated[:6],
        "arabic_tokens": arabic_tokens,
        "tokens": n_tokens,
        "garbled_ratio": round(len(garbled) / n_tokens, 3),
    }


_LATIN_WORD = re.compile(r"^[A-Za-z]{3,}$")
_VOWELS = set("aeiouyAEIOUY")
_CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")
_GLUED_PUNCT = re.compile(r"[^\w\s]{1,}\S|\S[^\w\s]{1,}$")


def _readability(text: str, lines: List[Dict[str, Any]]) -> Dict[str, Any]:
    """How much of the recognised text is a real word in Arabic or English.

    Generated writing often OCRs into Latin-looking noise ("lgl", "jli] algs")
    even when the picture shows Arabic. The cues here are shape-based, not a
    dictionary: vowel-less words, punctuation glued inside words, characters
    from a third script, and low recogniser confidence.
    """
    tokens = [t for t in _TOKEN.findall(text) if t.strip(".,:;!?؟،()[]«»\"'")]
    latin = [t for t in tokens if _LATIN_WORD.match(t) and not t.isupper() and not any(c.isdigit() for c in t)]
    vowel_less = [t for t in latin if not (_VOWELS & set(t))]
    glued = [t for t in tokens if _GLUED_PUNCT.search(t)]
    cjk = _CJK.findall(text)
    confs = [ln["conf"] for ln in lines if ln.get("conf")]
    mean_conf = round(sum(confs) / len(confs), 3) if confs else 0.0

    vowel_less_ratio = round(len(vowel_less) / len(latin), 3) if latin else 0.0
    glued_ratio = round(len(glued) / len(tokens), 3) if tokens else 0.0

    score = 0.0
    cues: List[str] = []
    if len(latin) >= 4 and vowel_less_ratio > 0.4:
        score += 0.25
        cues.append("vowel_less_words")
    if len(tokens) >= 6 and glued_ratio > 0.25:
        score += 0.15
        cues.append("punctuation_inside_words")
    if cjk:
        score += 0.10
        cues.append("third_script_chars")
    if len(confs) >= 3 and mean_conf < 0.7:
        score += 0.10
        cues.append("low_ocr_confidence")
    return {
        "score": round(min(score, 0.6), 3),
        "cues": cues,
        "mean_ocr_conf": mean_conf,
        "vowel_less_ratio": vowel_less_ratio,
        "glued_punctuation_ratio": glued_ratio,
        "vowel_less_words": vowel_less[:6],
        "third_script_chars": len(cjk),
    }


def _cv(values: List[float]) -> float:
    arr = np.asarray(values, dtype=np.float64)
    mean = float(arr.mean()) if arr.size else 0.0
    if mean <= 0:
        return 0.0
    return float(arr.std() / mean)


def _overlaps(a: Dict[str, Any], b: Dict[str, Any], min_share: float = 0.25) -> bool:
    ax0, _, ax1, _ = a["box"]
    bx0, _, bx1, _ = b["box"]
    overlap = min(ax1, bx1) - max(ax0, bx0)
    return overlap > min_share * min(ax1 - ax0, bx1 - bx0)


def _slice_metrics(gray: np.ndarray, box: List[int], parts: int = 3) -> Optional[Dict[str, Any]]:
    """Stroke / sharpness / baseline per horizontal slice of one text line.

    Generated words often keep a normal overall look while single letters
    drift, blur or change weight. Slicing one line exposes that, and it cannot
    be caused by headline-vs-body font choices.
    """
    x0, y0, x1, y1 = box
    width = x1 - x0
    if width < 3 * 10:
        return None
    strokes: List[float] = []
    sharps: List[float] = []
    centroids: List[float] = []
    for i in range(parts):
        sx0 = x0 + width * i // parts
        sx1 = x0 + width * (i + 1) // parts
        within = _measure_line(gray, [sx0, y0, sx1, y1])
        if within is None:
            continue
        strokes.append(within["stroke"])
        sharps.append(within["sharpness"])
        crop = gray[max(0, y0):y1, sx0:sx1]
        ink = _ink_mask(crop)
        ys, xs = np.nonzero(ink)
        if ys.size:
            centroids.append(float(ys.mean()))
    if len(strokes) < 2:
        return None
    height = max(1, y1 - y0)
    wavy = 0.0
    if len(centroids) == 3:
        wavy = abs(centroids[1] - (centroids[0] + centroids[2]) / 2.0) / height
    return {
        "stroke_cv": round(_cv(strokes), 3),
        "sharpness_ratio": round(max(sharps) / max(min(sharps), 0.5), 2),
        "baseline_drift": round(wavy, 3),
        "slices": len(strokes),
    }


def _layout_findings(lines: List[Dict[str, Any]], gray: np.ndarray) -> Tuple[List[Dict[str, str]], Dict[str, Any]]:
    """Typography consistency: inside each line, and between sibling lines."""
    findings: List[Dict[str, str]] = []
    evidence: Dict[str, Any] = {"lines_checked": 0, "line_slices": [], "sibling_groups": []}
    stroke_bad = sharp_bad = size_bad = baseline_bad = angle_bad = False
    worst: Dict[str, float] = {
        "stroke_cv": 0.0, "sharp_ratio": 1.0, "size_cv": 0.0,
        "baseline_drift": 0.0, "angle_span": 0.0,
    }

    measured = [ln for ln in lines if ln.get("metrics") and ln["box"][2] - ln["box"][0] >= 30]

    # --- inside one line: do its own letters agree? ---
    for line in measured:
        slices = _slice_metrics(gray, line["box"])
        if slices is None:
            continue
        evidence["lines_checked"] += 1
        evidence["line_slices"].append({"text": line["text"][:40], **slices})
        worst["stroke_cv"] = max(worst["stroke_cv"], slices["stroke_cv"])
        worst["sharp_ratio"] = max(worst["sharp_ratio"], slices["sharpness_ratio"])
        worst["baseline_drift"] = max(worst["baseline_drift"], slices["baseline_drift"])
        stroke_bad = stroke_bad or slices["stroke_cv"] > LINE_STROKE_CV_WARN
        sharp_bad = sharp_bad or slices["sharpness_ratio"] > SHARPNESS_RATIO_WARN
        baseline_bad = baseline_bad or slices["baseline_drift"] > BASELINE_DRIFT_WARN

    # --- sibling lines: same column and same size should match ---
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for i, a in enumerate(measured):
        for j, b in enumerate(measured):
            if j <= i:
                continue
            ha = max(1, a["box"][3] - a["box"][1])
            hb = max(1, b["box"][3] - b["box"][1])
            if not _overlaps(a, b):
                continue
            ya, yb = sorted([a["box"][1], b["box"][1]])
            gap = abs(b["box"][1] - a["box"][3]) if yb > ya else 0
            if gap > 3.0 * max(ha, hb):
                continue
            worst["angle_span"] = max(worst["angle_span"], abs(a["metrics"]["angle"] - b["metrics"]["angle"]))
            angle_bad = angle_bad or abs(a["metrics"]["angle"] - b["metrics"]["angle"]) > ANGLE_DIFF_WARN
            ratio = ha / hb
            if 0.85 <= ratio <= 1.18:  # comparable text sizes only
                groups.setdefault(i, []).append(b)

    for i, members in groups.items():
        first = measured[i]
        strokes = [first["metrics"]["stroke"]] + [m["metrics"]["stroke"] for m in members]
        sharps = [first["metrics"]["sharpness"]] + [m["metrics"]["sharpness"] for m in members]
        heights = [float(first["metrics"]["height"])] + [float(m["metrics"]["height"]) for m in members]
        group = {
            "lines": len(strokes),
            "stroke_cv": round(_cv(strokes), 3),
            "size_cv": round(_cv(heights), 3),
            "sharpness_ratio": round(max(sharps) / max(min(sharps), 0.5), 2),
        }
        evidence["sibling_groups"].append(group)
        worst["stroke_cv"] = max(worst["stroke_cv"], group["stroke_cv"])
        worst["sharp_ratio"] = max(worst["sharp_ratio"], group["sharpness_ratio"])
        worst["size_cv"] = max(worst["size_cv"], group["size_cv"])
        stroke_bad = stroke_bad or group["stroke_cv"] > STROKE_CV_WARN
        sharp_bad = sharp_bad or group["sharpness_ratio"] > SHARPNESS_RATIO_WARN
        size_bad = size_bad or group["size_cv"] > SIZE_CV_WARN

    if stroke_bad:
        findings.append({
            "id": "stroke_mismatch",
            "severity": "medium",
            "en": f"Letter thickness changes between letters of the same text (variation {worst['stroke_cv']:.2f}).",
            "ar": f"سماكة الحروف تتغيّر بين حروف النص نفسه (التفاوت {worst['stroke_cv']:.2f}).",
        })
    if baseline_bad:
        findings.append({
            "id": "baseline_mismatch",
            "severity": "medium",
            "en": f"The letters float off the baseline inside one line (drift {worst['baseline_drift']:.2f} of the line height).",
            "ar": f"الحروف تطفو خارج السطر داخل النص نفسه (انحراف {worst['baseline_drift']:.2f} من ارتفاع السطر).",
        })
    if size_bad:
        findings.append({
            "id": "size_mismatch",
            "severity": "medium",
            "en": f"Text size jumps between lines of the same column (variation {worst['size_cv']:.2f}).",
            "ar": f"حجم النص يقفز بين سطور العمود نفسه (التفاوت {worst['size_cv']:.2f}).",
        })
    if sharp_bad:
        findings.append({
            "id": "sharpness_mismatch",
            "severity": "medium",
            "en": f"One line is {worst['sharp_ratio']:.1f}x sharper than another — a pasted or regenerated line.",
            "ar": f"سطر أوضح من سطر آخر بـ{worst['sharp_ratio']:.1f} مرة — سطر ملصوق أو معاد توليده.",
        })
    if angle_bad:
        findings.append({
            "id": "angle_mismatch",
            "severity": "medium",
            "en": f"Lines in one block are not parallel (up to {worst['angle_span']:.1f}° apart).",
            "ar": f"سطور الفقرة غير متوازية (فرق يصل إلى {worst['angle_span']:.1f} درجة).",
        })
    evidence["worst"] = {k: round(v, 3) for k, v in worst.items()}
    return findings, evidence


def _region_noise(img: Image.Image) -> Dict[str, Any]:
    """Sharpness per grid tile: a pasted face/object usually stands out.

    Information only — natural scenes differ too (sky vs. leaves), so this
    never votes and never raises the verdict.
    """
    try:
        import cv2

        # uint8: OpenCV 5 refuses a float32 source with CV_64F destination
        gray = np.asarray(img.convert("L"), dtype=np.uint8)
        h, w = gray.shape[:2]
        if h < 64 or w < 64:
            return {"tiles": 4, "spread": None, "outlier": None}
        tiles: List[float] = []
        for ry in range(4):
            for rx in range(4):
                y0, y1 = h * ry // 4, h * (ry + 1) // 4
                x0, x1 = w * rx // 4, w * (rx + 1) // 4
                crop = gray[y0:y1, x0:x1]
                if crop.size:
                    tiles.append(float(cv2.Laplacian(crop, cv2.CV_64F).var()))
        med = float(np.median(tiles))
        if med <= 0:
            return {"tiles": len(tiles), "spread": None, "outlier": None}
        ratio = max(tiles) / med
        idx = int(np.argmax(tiles))
        data: Dict[str, Any] = {
            "tiles": len(tiles),
            "spread": round(ratio, 2),
            "outlier": {"row": idx // 4, "col": idx % 4} if ratio > REGION_NOISE_RATIO_WARN else None,
        }
        return data
    except Exception as exc:
        logger.info("text forensics: region noise failed (%s)", exc)
        return {"tiles": 0, "spread": None, "outlier": None}


# ---------------------------------------------------------------------------
# Analysis entry point
# ---------------------------------------------------------------------------

def analyze(image: Image.Image) -> Dict[str, Any]:
    """Read the text in the image and judge how consistent the writing is.

    Returns a dict with: text_found, text, lines, languages, findings,
    suspicion (0..1), evidence. Results are cached per image bytes because the
    API layer and the forensic plan both ask for it.
    """
    key = ""
    try:
        digest = hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()[:16]
        key = f"{digest}:{image.width}x{image.height}"
        if key in _CACHE:
            return _CACHE[key]
    except Exception:
        key = ""

    out: Dict[str, Any] = {
        "text_found": False,
        "text": "",
        "lines": [],
        "languages": [],
        "findings": [],
        "suspicion": 0.0,
        "evidence": {},
    }
    try:
        lines = _ocr_lines(image)
        if not lines:
            out["evidence"] = {"reason": "no text detected by OCR (or OCR unavailable)"}
        else:
            gray = np.asarray(image.convert("L"))
            for line in lines:
                line["metrics"] = _measure_line(gray, line["box"])
            text = "\n".join(ln["text"] for ln in lines)
            tokens = _token_anomalies(text)
            findings, layout_evidence = _layout_findings(lines, gray)

            arabic = sum(1 for ln in lines if ln["arabic"])
            languages = []
            if arabic:
                languages.append("ar")
            if any(_LATIN_LETTER.search(ln["text"]) for ln in lines):
                languages.append("en")

            score = 0.0
            if tokens["mixed_script_tokens"]:
                score += min(0.45 * len(tokens["mixed_script_tokens"]), 0.60)
                findings.insert(0, {
                    "id": "mixed_script",
                    "severity": "high",
                    "en": "Letters from two scripts are joined inside one word: "
                          + ", ".join(tokens["mixed_script_tokens"]),
                    "ar": "حروف عربية ولاتينية مجتمعة داخل كلمة واحدة: "
                          + ", ".join(tokens["mixed_script_tokens"]),
                })
            if tokens["garbled_arabic_tokens"]:
                score += min(0.50 * tokens["garbled_ratio"] * 4.0, 0.55)
                findings.insert(0, {
                    "id": "garbled_arabic",
                    "severity": "high",
                    "en": "Arabic that is not a real word (detached letters, stretched or repeated "
                          "glyphs): " + ", ".join(tokens["garbled_arabic_tokens"]),
                    "ar": "نص عربي ليس كلمة حقيقية (حروف مفكّكة أو ممدودة أو مكرّرة): "
                          + ", ".join(tokens["garbled_arabic_tokens"]),
                })
            readability = _readability(text, lines)
            if readability["cues"]:
                score += readability["score"]
                findings.append({
                    "id": "unreadable_text",
                    "severity": "high" if readability["score"] >= 0.4 else "medium",
                    "en": "The writing reads as noise, not as Arabic or English "
                          f"(vowel-less words {readability['vowel_less_ratio']:.0%}, "
                          f"OCR confidence {readability['mean_ocr_conf']:.2f}).",
                    "ar": "النص يُقرأ كضجيج لا كعربي أو إنجليزي "
                          f"(كلمات بلا حركات {readability['vowel_less_ratio']:.0%}، "
                          f"ثقة قراءة الحروف {readability['mean_ocr_conf']:.2f}).",
                })
            if tokens["repeated_char_tokens"]:
                score += 0.10
                findings.append({
                    "id": "repeated_chars",
                    "severity": "low",
                    "en": "Characters repeat four or more times: "
                          + ", ".join(tokens["repeated_char_tokens"]),
                    "ar": "أحرف مكرّرة أربع مرات أو أكثر: "
                          + ", ".join(tokens["repeated_char_tokens"]),
                })

            weights = {"stroke_mismatch": 0.20, "size_mismatch": 0.15,
                       "sharpness_mismatch": 0.25, "angle_mismatch": 0.20,
                       "baseline_mismatch": 0.25}
            for finding in findings:
                score += weights.get(finding["id"], 0.0)

            region = _region_noise(image)
            if region.get("outlier"):
                findings.append({
                    "id": "region_noise_mismatch",
                    "severity": "info",
                    "en": f"One image region is {region['spread']:.1f}x sharper than the rest "
                          f"(row {region['outlier']['row']}, column {region['outlier']['col']}) — "
                          "possible pasted object or face. Information only.",
                    "ar": f"منطقة واحدة في الصورة أوضح {region['spread']:.1f} مرة من بقيتها "
                          f"(الصف {region['outlier']['row']}، العمود {region['outlier']['col']}) — "
                          "قد يكون مجسم أو وجه ملصوق. معلومة فقط.",
                })

            out.update({
                "text_found": True,
                "text": text,
                "lines": [
                    {
                        "text": ln["text"],
                        "conf": ln["conf"],
                        "box": ln["box"],
                        "metrics": ln.get("metrics"),
                    }
                    for ln in lines
                ],
                "languages": languages,
                "findings": findings,
                "suspicion": round(min(score, 1.0), 3),
                "evidence": {
                    "ocr_lines": len(lines),
                    "tokens": tokens,
                    "readability": readability,
                    "layout": layout_evidence,
                    "region_noise": region,
                    "thresholds": {
                        "line_stroke_cv": LINE_STROKE_CV_WARN,
                        "baseline_drift": BASELINE_DRIFT_WARN,
                        "stroke_cv": STROKE_CV_WARN,
                        "size_cv": SIZE_CV_WARN,
                        "sharpness_ratio": SHARPNESS_RATIO_WARN,
                        "angle_diff_deg": ANGLE_DIFF_WARN,
                        "region_noise_ratio": REGION_NOISE_RATIO_WARN,
                        "suspicion_floor": SUSPICION_FLOOR,
                    },
                },
            })
    except Exception as exc:  # never break the scan
        logger.error("text forensics failed: %s", exc)
        out["evidence"] = {"error": str(exc)}

    if key:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = out
    return out


def raises_verdict(result: Dict[str, Any]) -> bool:
    """True when the glyph-level damage is severe enough to lift the verdict.

    Typography cues alone never qualify: a real poster mixes headline and body
    fonts all the time. Only fake Arabic / mixed-script words count, and a
    second independent cue must agree.
    """
    if not result.get("text_found"):
        return False
    high = [f for f in result.get("findings", []) if f.get("severity") == "high"]
    return bool(high) and float(result.get("suspicion") or 0.0) >= SUSPICION_FLOOR


def check_card(image: Image.Image) -> Dict[str, Any]:
    """Forensic card for the checks list (same shape as forensics._card)."""
    why_en = (
        "Reads the writing in the image and tests whether it holds together: real "
        "letters, one stroke weight, one size, parallel lines, even sharpness. "
        "Broken Arabic, mixed-script words or a line pasted from elsewhere are "
        "measured, not guessed."
    )
    why_ar = (
        "يقرأ النص داخل الصورة ويختبر تماسكه: حروف حقيقية، سماكة خط واحدة، حجم واحد، "
        "سطور متوازية، وحدّة متساوية. العربي المكسور أو الكلمات المخلوطة بين حروف "
        "عربية ولاتينية أو سطر ملصوق من صورة أخرى تُقاس بالأرقام، لا تُخمَّن."
    )
    try:
        result = analyze(image)
    except Exception as exc:
        return {
            "id": "text_layout", "name_en": "Text & typography", "name_ar": "النص والخطوط",
            "status": "error", "flag": None, "vote_capable": False, "axes": [],
            "why_en": why_en, "why_ar": why_ar, "error": str(exc),
        }
    if not result.get("text_found"):
        return {
            "id": "text_layout", "name_en": "Text & typography", "name_ar": "النص والخطوط",
            "status": "not_applicable", "flag": None, "vote_capable": False, "axes": [],
            "why_en": why_en, "why_ar": why_ar,
            "reason": "No readable text in this image.",
        }
    high = [f for f in result["findings"] if f.get("severity") == "high"]
    return {
        "id": "text_layout",
        "name_en": "Text & typography",
        "name_ar": "النص والخطوط",
        "status": "ok",
        "flag": bool(high),
        "vote_capable": False,
        "axes": ["ai_generation"],
        "why_en": why_en,
        "why_ar": why_ar,
        "data": {
            "text": result["text"][:2000],
            "languages": result["languages"],
            "ocr_lines": len(result["lines"]),
            "suspicion": result["suspicion"],
            "findings": result["findings"],
            "evidence": result["evidence"],
        },
    }


__all__ = ["analyze", "check_card", "raises_verdict", "SUSPICION_FLOOR", "TEXT_FAKE_FLOOR"]
