"""Self-check for the metadata provenance rules.

    python scripts/check_provenance_markers.py

Builds small images in memory with and without generator metadata and asserts
which ones the scanner condemns. Prints PASS/FAIL per case; exits 1 on failure.
"""

import io
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from PIL import Image, PngImagePlugin  # noqa: E402

from app.services.detector import provenance_scan_bytes  # noqa: E402


def png(text: dict) -> bytes:
    img = Image.new("RGB", (64, 64), (120, 90, 60))
    info = PngImagePlugin.PngInfo()
    for k, v in text.items():
        info.add_text(k, v)
    buf = io.BytesIO()
    img.save(buf, format="PNG", pnginfo=info)
    return buf.getvalue()


def jpeg_bytes(comment: bytes) -> bytes:
    img = Image.new("RGB", (64, 64), (10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    raw = buf.getvalue()
    # insert a COM segment right after SOI
    segment = b"\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment
    return raw[:2] + segment + raw[2:]


CASES = [
    ("A1111 parameter block", png({"parameters": "a cat, Steps: 30, Sampler: Euler a, CFG scale: 7"}), True),
    ("SD negative prompt", png({"parameters": "a cat, Negative prompt: blurry"}), True),
    ("ComfyUI workflow", png({"prompt": '{"3": {"class_type": "KSampler"}}'}), True),
    ("generator name in XMP", jpeg_bytes(b"<x:xmpmeta>ideogram.ai</x:xmpmeta>"), True),
    ("grok watermark text", png({"Description": "made with Grok"}), True),
    ("photoshop only", png({"Software": "Adobe Photoshop 25.0"}), False),
    ("camera exif only", png({"Make": "SAMSUNG", "Model": "SM-G991B"}), False),
    ("steps without sampler", png({"Comment": "Steps: 30"}), False),
    ("clean image", png({}), False),
]


def main() -> int:
    failures = 0
    for name, raw, expected in CASES:
        hit, detail = provenance_scan_bytes(raw)
        ok = hit == expected
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {name:26s} hit={hit} detail={detail!r}")
    print(f"\n{len(CASES) - failures}/{len(CASES)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
