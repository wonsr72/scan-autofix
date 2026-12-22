# -*- coding: utf-8 -*-
"""결과 PDF를 다시 재서 사다리꼴(위/아래 폭 차이)과 기울기가 남아 있는지 검사."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
import scan_autofix as S

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

doc = S.fitz.open(sys.argv[1])
P = S.Params()
qs, sk = [], []
for i, page in enumerate(doc):
    img = S.decode(S.page_image_bytes(doc, page, 300))
    r = S.measure_keystone(img, seed=i)
    a = S.estimate_skew(img, P)
    q = None if r is None else r["kappa"] * img.shape[0] * 100
    print(f"p{i+1}: size {img.shape[1]}x{img.shape[0]}  page {page.rect.width:.1f}x{page.rect.height:.1f}pt  "
          f"keystone {'-' if q is None else f'{q:+.2f}%'}  skew {a}")
    if q is not None:
        qs.append(abs(q))
    if a is not None:
        sk.append(abs(a))
print(f"남은 사다리꼴 평균 {np.mean(qs):.2f}% 최대 {np.max(qs):.2f}% | 남은 기울기 평균 {np.mean(sk):.2f}° 최대 {np.max(sk):.2f}°")
if qs and max(qs) > 1.0:
    print("실패: 사다리꼴이 1% 넘게 남은 쪽이 있습니다.")
    sys.exit(1)
