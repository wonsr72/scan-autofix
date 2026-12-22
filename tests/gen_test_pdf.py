# -*- coding: utf-8 -*-
"""시험용 '책 스캔' PDF 만들기.
A4(300dpi) 스캔 화면 위에 규격보다 작은 책 쪽을 올리고
기울기, 사다리꼴(위/아래 폭 차이), 검은 배경, 스캐너 흰 테두리, 제본부 그림자를 일부러 넣는다.
정답값(각도, 위/아래 폭 비율)은 같은 이름의 .json 으로 저장한다."""
import json
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    import pymupdf as fitz
except ImportError:
    import fitz

DPI = 300
MM = DPI / 25.4
FONT = next((f for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", r"C:\Windows\Fonts\arial.ttf",
                          "/System/Library/Fonts/Supplemental/Arial.ttf") if __import__("os").path.exists(f)), None)
if FONT is None:
    raise SystemExit("시험용 글꼴을 찾을 수 없습니다.")
WORDS = ("scan book page margin paper width height average trapezoid correction quality "
         "reading test sample sentence english junior level basic answer question choose").split()


def make_page(w_mm, h_mm, seed, figure=False):
    rng = np.random.default_rng(seed)
    W, H = int(w_mm * MM), int(h_mm * MM)
    im = Image.new("RGB", (W, H), (250, 249, 246))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(FONT, 38)
    ml, mr, mt, mb = int(20 * MM), int(18 * MM), int(22 * MM), int(25 * MM)
    y = mt
    d.text((ml, y), f"Chapter {seed}", font=ImageFont.truetype(FONT, 60), fill=(20, 20, 20))
    y += 110
    line_h = 58
    while y < H - mb - line_h:
        if figure and abs(y - H * 0.5) < 260:
            d.rectangle([ml, y, W - mr, y + 480], outline=(30, 30, 30), width=5, fill=(225, 235, 245))
            y += 520
            continue
        words, tw = [], 0
        while True:
            wd = str(rng.choice(WORDS))
            ww = d.textlength(wd + " ", font=f)
            if tw + ww > W - ml - mr:
                break
            words.append(wd)
            tw += ww
        indent = 60 if rng.random() < 0.15 else 0
        last = rng.random() < 0.12
        x0 = ml + indent
        if last:
            words = words[: max(2, len(words) // 2)]
        if last or len(words) < 2:
            d.text((x0, y), " ".join(words), font=f, fill=(15, 15, 15))
        else:   # 양쪽 맞춤
            wsum = sum(d.textlength(wd, font=f) for wd in words)
            gap = (W - mr - x0 - wsum) / (len(words) - 1)
            x = x0
            for wd in words:
                d.text((x, y), wd, font=f, fill=(15, 15, 15))
                x += d.textlength(wd, font=f) + gap
        y += line_h
    d.text((W // 2 - 20, H - mb + 40), str(seed), font=f, fill=(15, 15, 15))
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)


def scan(page, outer, angle, ks, seed):
    """page 를 A4 스캔 화면에 놓는다. outer: 'R' 이면 오른쪽이 책 바깥(오른쪽 쪽). ks: 아래폭/위폭 - 1"""
    rng = np.random.default_rng(seed + 100)
    h, w = page.shape[:2]
    # 사다리꼴: 위쪽 폭 = w*(1 - ks/2), 아래쪽 폭 = w*(1 + ks/2) (가운데 기준) → 평균폭 = w
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dt, db = w * ks / 4.0, w * ks / 4.0
    dst = np.float32([[dt, 0], [w - dt, 0], [w + db, h], [-db, h]])
    pad = int(abs(db)) + 4
    dst += np.float32([pad, 0])
    Mk = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(page, Mk, (w + 2 * pad, h), borderValue=(0, 0, 0), flags=cv2.INTER_CUBIC)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), Mk, (w + 2 * pad, h))
    # 회전
    R = cv2.getRotationMatrix2D((warped.shape[1] / 2, h / 2), angle, 1.0)
    warped = cv2.warpAffine(warped, R, (warped.shape[1], h), flags=cv2.INTER_CUBIC, borderValue=(0, 0, 0))
    mask = cv2.warpAffine(mask, R, (mask.shape[1], h))
    SW, SH = int(210 * MM), int(297 * MM)
    canvas = np.full((SH, SW, 3), 18, np.uint8)
    canvas += rng.integers(0, 12, canvas.shape, dtype=np.uint8)
    top = 40
    # 제본부(안쪽)는 스캔 화면 가장자리에 붙이고 조금 잘림
    cut = 60
    if outer == "R":
        x0 = -cut - pad
    else:
        x0 = SW - warped.shape[1] + cut + pad
    xs0, xs1 = max(0, x0), min(SW, x0 + warped.shape[1])
    sub = warped[:, xs0 - x0: xs1 - x0]
    m = mask[:, xs0 - x0: xs1 - x0] > 128
    hh = min(h, SH - top)
    reg = canvas[top:top + hh, xs0:xs1]
    reg[m[:hh]] = sub[:hh][m[:hh]]
    # 제본부 그림자
    gx = np.arange(SW, dtype=np.float32)
    dist = gx if outer == "R" else (SW - 1 - gx)
    shade = np.clip(0.75 + 0.25 * dist / 120.0, 0.75, 1.0)
    canvas = (canvas.astype(np.float32) * shade[None, :, None]).astype(np.uint8)
    # 스캐너 흰 테두리
    fr = 26
    canvas[:fr] = 255
    canvas[-fr:] = 255
    canvas[:, :fr] = 255
    canvas[:, -fr:] = 255
    return canvas


def main(out_pdf, n=10, w_mm=190, h_mm=268):
    doc = fitz.open()
    truth = []
    rng = np.random.default_rng(7)
    for i in range(n):
        outer = "R" if i % 2 == 0 else "L"
        angle = float(rng.uniform(0.4, 1.2) * (1 if i % 2 else -1)) if i % 2 == 1 else float(rng.uniform(-0.15, 0.15))
        ks = float(rng.uniform(0.012, 0.03)) * (1 if rng.random() < 0.7 else -1)
        if i == 3:
            ks = 0.0
        page = make_page(w_mm, h_mm, i + 1, figure=(i == 4))
        img = scan(page, outer, angle, ks, i)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        p = doc.new_page(width=595.276, height=841.890)
        p.insert_image(p.rect, stream=buf.tobytes())
        truth.append({"page": i + 1, "outer": outer, "angle": round(angle, 3), "keystone_pct": round(ks * 100, 2)})
    doc.save(out_pdf)
    with open(out_pdf.replace(".pdf", ".json"), "w", encoding="utf-8") as f:
        json.dump({"book_mm": [w_mm, h_mm], "pages": truth}, f, ensure_ascii=False, indent=1)
    print("saved", out_pdf)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    a = sys.argv[1:]
    main(a[0], int(a[1]) if len(a) > 1 else 10, float(a[2]) if len(a) > 2 else 190,
         float(a[3]) if len(a) > 3 else 268)
