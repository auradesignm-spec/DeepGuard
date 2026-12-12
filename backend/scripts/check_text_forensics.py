"""Self-check for the text & typography forensic pass.

    python scripts/check_text_forensics.py

Builds synthetic pictures whose writing is known to be clean or broken, then
prints what the analyzer measured. It never asserts on OCR quality alone: the
glyph-level checks and the layout checks are deterministic.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

from app.services import text_forensics as tf  # noqa: E402

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def clean_image() -> Image.Image:
    img = Image.new("RGB", (520, 200), "white")
    draw = ImageDraw.Draw(img)
    font = _font(26)
    draw.text((40, 50), "SUMMER SALE 2026", font=font, fill="black")
    draw.text((40, 100), "Visit our store today", font=font, fill="black")
    return img


def broken_image() -> Image.Image:
    """One paragraph written with three different weight/size/angle pieces."""
    img = Image.new("RGB", (520, 240), "white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 30), "Annual report summary", font=_font(30, bold=True), fill="black")

    mid = Image.new("RGB", (420, 50), "white")
    ImageDraw.Draw(mid).text((0, 8), "figures for the second quarter", font=_font(18), fill="black")
    img.paste(mid, (40, 90))

    rotated = Image.new("RGB", (420, 60), "white")
    ImageDraw.Draw(rotated).text((0, 14), "and the outlook for next year", font=_font(24), fill="black")
    rotated = rotated.rotate(7, expand=True, fillcolor="white")
    rotated = rotated.filter(ImageFilter.GaussianBlur(1.4))
    img.paste(rotated, (40, 140))
    return img


def main() -> int:
    ok = True

    tokens = tf._token_anomalies("مرحبا أiفون بالعالم")
    print("mixed-script tokens:", tokens["mixed_script_tokens"])
    ok &= "أiفون" in tokens["mixed_script_tokens"]

    garbled = tf._token_anomalies("ا ل ك ل م ة")
    print("garbled tokens:", garbled["garbled_arabic_tokens"])
    ok &= bool(garbled["garbled_arabic_tokens"])

    for name, img, expect_high in (
        ("clean", clean_image(), False),
        ("broken", broken_image(), True),
    ):
        result = tf.analyze(img)
        ids = [f["id"] for f in result["findings"]]
        print(
            f"{name}: text_found={result['text_found']} lines={len(result['lines'])} "
            f"suspicion={result['suspicion']} findings={ids}"
        )
        if result["text_found"]:
            high = [f for f in result["findings"] if f["severity"] == "high"]
            if name == "broken":
                # the tilted, blurred line must be reported and must not vote
                ok &= "angle_mismatch" in ids and not tf.raises_verdict(result)
            else:
                ok &= not high and not ids
        card = tf.check_card(img)
        print(f"{name}: card status={card['status']} flag={card.get('flag')}")

    print("ALL PASS" if ok else "FAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
