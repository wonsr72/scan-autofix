# -*- coding: utf-8 -*-
"""
책 스캔 PDF 자동 정리 프로그램  (개발자 4UCare)
=================================================
책을 스캐너에 올려 스캔한 PDF에서 아래를 자동으로 처리합니다.

  1) 스캐너가 이미지 가장자리에 남기는 흰 테두리 제거
  2) 책 바깥쪽의 검은 배경과 '책 단면(종이 가장자리 줄무늬)' 제거
  3) 책 가운데(제본부) 쪽과 위/아래쪽의 그림자 제거
  4) 홀수쪽/짝수쪽의 '바깥쪽'을 자동으로 알아내서 서로 다르게 보정
     (오른쪽 쪽은 오른쪽이 바깥, 왼쪽 쪽은 왼쪽이 바깥)
  5) 책 크기를 재서 가장 가까운 규격 용지(A4, B5, A5 …)를 자동으로 고르고,
     모든 쪽에 같은 배율로 확대/축소해서 그 용지에 맞춤
     (글자 크기가 쪽마다 달라지지 않도록 배율은 전체 공통)
  6) 쪽마다 글줄 기울기를 수평으로 바로잡음
  7) 사다리꼴 보정: 위쪽 폭과 아래쪽 폭이 다르게 스캔된 쪽은
     두 폭의 평균을 구해 위·아래 폭이 모두 평균폭이 되도록 맞춤

사용법 (보통은 app_main.py / 책스캔_자동보정.exe 로 실행):
  python scan_autofix.py 입력.pdf
  python scan_autofix.py 입력.pdf 출력.pdf --paper A4 --debug 점검폴더
"""
import argparse
import csv
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

try:
    import pymupdf as fitz
except ImportError:  # 옛 버전 PyMuPDF
    import fitz

# 규격 용지 (가로 mm, 세로 mm). B 계열은 국내에서 흔히 쓰는 JIS B 규격
PAPERS = {
    "A3": (297.0, 420.0), "A4": (210.0, 297.0), "A5": (148.0, 210.0), "A6": (105.0, 148.0),
    "B4": (257.0, 364.0), "B5": (182.0, 257.0), "B6": (128.0, 182.0),
    "Letter": (215.9, 279.4), "Legal": (215.9, 355.6),
}
# 자동 선택 후보: 국내 표준(KS)인 A·B 계열. Letter/Legal 은 --paper 로 직접 지정할 때만 사용
AUTO_PAPERS = ("A3", "A4", "A5", "A6", "B4", "B5", "B6")


def nearest_paper(w_mm, h_mm):
    """책 한 쪽의 크기(mm)와 가장 가까운 규격 용지. 세로(높이)를 주로 보고, 가로는 1/4 비중으로만 봅니다.
    (가로는 제본부 쪽이 스캔에서 조금 잘려 나가므로 덜 믿습니다.) 가로가 더 길면 가로 방향 용지로 돌립니다.
    반환: (이름, 가로mm, 세로mm, 세로 차이 비율)"""
    land = w_mm > h_mm
    best = None
    for name, (pw, ph) in PAPERS.items():
        if name not in AUTO_PAPERS:
            continue
        if land:
            pw, ph = ph, pw
        d = abs(np.log(h_mm / ph)) + 0.25 * abs(np.log(w_mm / pw))
        if best is None or d < best[0]:
            best = (d, name + (" 가로" if land else ""), pw, ph)
    _, name, pw, ph = best
    return name, pw, ph, h_mm / ph - 1.0


# ------------------------------------------------------------------ 설정값
class Params:
    """튜닝 가능한 값들 (단위: 300dpi 기준 픽셀)."""

    def __init__(self, **kw):
        self.frame = 26            # 스캐너가 남기는 흰 테두리 폭
        self.dark = 60             # 이 밝기 미만이면 '검은 배경'
        self.k_run = 6             # 검은 띠가 끝났다고 보는 연속 밝은 픽셀 수(1/2축소 기준)
        self.edge_pct = 90         # 기울어진 경계에서 '가장 안쪽'을 잡는 백분위
        self.stack_window = 170    # 책 단면 줄무늬를 찾는 최대 폭
        self.e_thr = 3.0           # 줄무늬 판정(가로 방향 변화량) 최소값
        self.gap_ok = 12           # 줄무늬 사이 허용 간격
        self.lead_gap = 45         # 줄무늬가 시작되기까지 허용하는 평평한 간격
        self.e_strong = 15.0       # 뒤늦게 나타나도 줄무늬로 인정하는 강한 선의 세기
        self.shadow_tol = 5        # 그림자 판정 밝기 허용치
        self.shadow_step = 30      # 4픽셀 사이에 이만큼 급변하면 그림자가 아니라 디자인 색 띠
        self.cap_outer = 420       # 바깥쪽 최대 제거 폭(이상하면 이웃 쪽 값 사용)
        self.cap_inner = 160       # 제본부 쪽 최대 그림자 폭
        self.cap_top = 160
        self.cap_bottom = 120
        self.margin_outer = 8      # 안전 여유
        self.margin_inner = 4
        self.margin_top = 4
        self.margin_bottom = 8
        self.tol_outer = 60        # 이웃 쪽(같은 홀짝)보다 이만큼 '많이' 잘렸으면 이상값으로 보고 교정
        self.tol_outer_low = 25    # 이웃 쪽보다 이만큼 '적게' 잘렸으면(잔여물 위험) 이상값으로 보고 교정
        self.tol_inner = 50
        self.tol_inner_low = 30
        self.tol_top = 50
        self.tol_bottom = 40
        self.tol_bottom_low = 25
        self.top_pct = 85          # 위쪽 공통 기준선: 전체 쪽 측정값의 이 백분위
        self.scale_pct = 90        # 배율 기준: 쪽 높이의 이 백분위(아래를 자르기보다 종이색으로 채우는 쪽을 택함)
        self.smooth_win = 7        # 이웃 쪽 중앙값을 낼 창 크기(같은 홀짝끼리)
        self.dpi = 300
        self.align = "outer"       # outer: 바깥쪽 기준 정렬 / center: 가운데 정렬
        self.quality = 92
        self.first_page = "auto"   # auto / left / right (PDF 첫 쪽이 왼쪽 쪽인지 오른쪽 쪽인지)
        self.paper_w_mm = 210.0    # 결과 용지 (기본 A4, --paper auto 이면 책 크기에 맞춰 다시 정함)
        self.paper_h_mm = 297.0
        for k, v in kw.items():
            setattr(self, k, v)

    skew_max = 2.0          # 기울기 검색 범위(±°)
    skew_outlier = 0.7      # 이웃 쪽과 이만큼(°) 넘게 다르면 이웃 값으로 대체
    deskew = True
    vcenter = True          # 위·아래 여백을 평균으로 맞춤
    vcenter_min = 0.60      # 글 내용이 쪽 높이의 이 비율 이상일 때만 위아래 중앙 정렬
    vcenter_max = 100       # 위/아래 차이의 절반이 이 값(px, 300dpi)보다 크면 디자인으로 보고 그대로 둠
    streak = True           # 좌/우 제본 그림자·줄 지우기
    streak_strip = 320
    LENGTH_PARAMS = ("frame", "stack_window", "gap_ok", "lead_gap", "cap_outer", "cap_inner", "cap_top",
                     "cap_bottom", "margin_outer", "margin_inner", "margin_top", "margin_bottom",
                     "tol_outer", "tol_outer_low", "tol_inner", "tol_inner_low", "tol_top",
                     "tol_bottom", "tol_bottom_low", "vcenter_max", "streak_strip")

    def rescale_for(self, k):
        """원본 스캔 해상도가 2480px(A4 300dpi)와 다르면 길이 단위 설정값을 같은 비율로 조정."""
        if abs(k - 1.0) < 0.02:
            return
        for name in self.LENGTH_PARAMS:
            setattr(self, name, int(round(getattr(self, name) * k)))

    keystone = True         # 사다리꼴(위/아래 폭 차이) 보정
    ks_min = 0.0015         # 위/아래 폭 차이가 쪽 높이 기준 0.15% 미만이면 보정하지 않음(잡음 수준)
    ks_max = 0.05           # 5% 넘게 차이 나면 측정 실패로 보고 무시
    ks_outlier = 0.006      # 이웃 쪽 값들의 차이가 이 안이면 '고르다'고 봄
    ks_jump = 0.025         # 이웃이 고른데 이 쪽만 2.5% 넘게 다르면 잘못 잰 값으로 보고 이웃 값 사용

    @property
    def out_w(self):
        return int(round(self.paper_w_mm / 25.4 * self.dpi))

    @property
    def out_h(self):
        return int(round(self.paper_h_mm / 25.4 * self.dpi))

    @property
    def page_pt(self):
        return self.paper_w_mm / 25.4 * 72.0, self.paper_h_mm / 25.4 * 72.0


# ------------------------------------------------------------------ 이미지 읽기/쓰기
def decode(data):
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("이미지를 읽을 수 없습니다.")
    return img


def page_image_bytes(doc, page, dpi):
    """쪽에 이미지가 딱 1장이면 원본 그대로(무손실), 아니면 화면으로 그려서 가져옴."""
    try:
        imgs = page.get_images(full=True)
        if len(imgs) == 1:
            info = doc.extract_image(imgs[0][0])
            if info and info.get("ext") in ("jpeg", "jpg", "png") and info["width"] >= 1000:
                return info["image"]
    except Exception:
        pass
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    return pix.tobytes("png")


# ------------------------------------------------------------------ 검출 도구
def first_nondark_run(dark, k):
    """줄마다(가로축 기준) 처음으로 '밝은 픽셀이 k개 연속'인 시작 위치. 없으면 줄 길이."""
    n, length = dark.shape
    if length < k:
        return np.full(n, length)
    cs = np.cumsum((~dark).astype(np.int32), axis=1)
    prev = np.concatenate([np.zeros((n, 1), np.int32), cs[:, : length - k]], axis=1)
    win = cs[:, k - 1:] - prev
    ok = win >= k
    return np.where(ok.any(axis=1), ok.argmax(axis=1), length)


def dark_band(gmax_small, side, P):
    """검은 띠의 폭(풀해상도 픽셀). side: L R T B"""
    h, w = gmax_small.shape
    thr = P.dark
    if side in "LR":
        r0, r1 = int(h * 0.10), int(h * 0.90)
        ws = int(w * 0.45)
        reg = gmax_small[r0:r1, :ws] if side == "L" else gmax_small[r0:r1, w - ws:][:, ::-1]
        first = first_nondark_run(reg < thr, P.k_run)
    else:
        c0, c1 = int(w * 0.10), int(w * 0.90)
        hs = int(h * 0.25)
        reg = gmax_small[:hs, c0:c1] if side == "T" else gmax_small[h - hs:, c0:c1][::-1]
        first = first_nondark_run((reg < thr).T, P.k_run)
    return int(np.percentile(first, P.edge_pct)) * 2


def stack_zone_len(img, side, start, P):
    """검은 띠 끝(start) 뒤에 이어지는 '책 단면 줄무늬' 폭.
    줄무늬 구간은 가로 방향 밝기 변화(E)가 크고, 본문 안쪽은 거의 0입니다.
    쪽 색깔 때문에 생기는 미세한 잡음이 줄무늬로 오인되지 않도록,
    기준값은 '이 쪽 안쪽의 잡음 수준'을 재서 자동으로 정합니다."""
    h, w = img.shape[:2]
    y0, y1 = int(h * 0.15), int(h * 0.85)
    a = max(start - 1, 0)
    b = min(start + P.stack_window + 260, w // 2)
    strip = img[y0:y1, a:b] if side == "L" else img[y0:y1, w - b: w - a][:, ::-1]
    d = np.abs(np.diff(strip.astype(np.int16), axis=1)).max(axis=2)
    E = np.median(d, axis=0)
    base = E[P.stack_window + 20:]
    noise = float(np.median(base)) if len(base) > 50 else 0.0
    thr = max(P.e_thr, noise * 2.5 + 1.5)
    Ew = E[: P.stack_window]
    active = Ew >= thr
    strong = Ew >= P.e_strong
    # (가) 시작부터 이어지는 변화 구간
    last, gap = -1, 0
    for i, v in enumerate(active):
        if v and last == -1 and i > P.gap_ok and not strong[i]:
            v = False
        if v:
            last, gap = i, 0
        else:
            gap += 1
            if gap > (P.gap_ok if last >= 0 else P.lead_gap):
                break
    zone_a = (last + 1) if last >= 0 else 0
    # (나) 평평한 구간 뒤에 강한 세로선(접힘선·단면 줄)이 가까이 있으면 거기까지가 줄무늬
    zone_b = 0
    sidx = np.where(strong)[0]
    if len(sidx) and sidx[0] <= P.lead_gap:
        last_s = sidx[0]
        for j in sidx[1:]:
            if j - last_s <= 40:
                last_s = j
            else:
                break
        k, gap = last_s + 1, 0
        while k < len(active) and gap <= P.gap_ok:
            gap = 0 if active[k] else gap + 1
            k += 1
        zone_b = k - gap
    return max(zone_a, zone_b)


def shadow_len(gray, side, start, cap, P, pct=80):
    """start 지점부터 안쪽으로 '그림자(어두운 그라데이션)'가 이어지는 폭 (좌/우 제본부 쪽용)."""
    h, w = gray.shape
    depth = cap + 300
    r0, r1 = int(h * 0.10), int(h * 0.90)
    reg = gray[r0:r1, start:start + depth] if side == "L" else gray[r0:r1, max(w - start - depth, 0): w - start][:, ::-1]
    prof = np.percentile(reg, pct, axis=0)
    if len(prof) < cap + 120:
        return 0
    plateau = float(np.median(prof[cap: min(len(prof), cap + 250)]))
    good = prof >= plateau - P.shadow_tol
    k = 8
    end = -1
    for i in range(0, min(cap, len(prof) - k) + 1):
        if good[i:i + k].all():
            end = i
            break
    if end <= 0:        # 0: 그림자 없음 / -1: 한도 안에서 끝을 못 찾음 → 그림자가 아니라 디자인으로 판단
        return 0
    # 그림자는 '서서히' 밝아집니다. 중간에 확 바뀌는 곳이 있으면 디자인 색 띠이므로 그림자가 아닙니다.
    sm = np.convolve(np.pad(prof, 4, mode="edge"), np.ones(9) / 9.0, mode="valid")
    seg = sm[: end + 12: 4]
    if len(seg) > 1 and np.abs(np.diff(seg)).max() > P.shadow_step:
        return 0
    return end


def edge_shadow(gray, side, start, cap, P, span):
    """위(T)/아래(B) 가장자리의 부드러운 그림자. 가까운 구간(100~160px 안쪽)의 밝기를 기준으로
    '가장자리가 눈에 띄게 어둡다가 서서히 밝아지는' 경우에만 그 폭을 돌려줍니다.
    (디자인 색 띠처럼 갑자기 바뀌는 곳이나 원래 어두운 쪽은 건드리지 않음)"""
    h, w = gray.shape
    c0, c1 = int(w * span[0]), int(w * span[1])
    depth = 260
    reg = gray[start:start + depth, c0:c1] if side == "T" else gray[max(h - start - depth, 0): h - start, c0:c1][::-1]
    if reg.shape[0] < 170:
        return 0
    prof = np.median(reg, axis=1)
    plateau = float(np.median(prof[100:160]))
    head = float(prof[:6].mean())
    if plateau < 120 or head > plateau - 30:      # 가장자리가 눈에 띄게 어둡지 않으면 그림자 아님
        return 0
    good = prof >= plateau - 8
    end = -1
    for i in range(0, cap + 1):
        if good[i:i + 6].all():
            end = i
            break
    if end <= 0:
        return 0
    sm = np.convolve(np.pad(prof, 4, mode="edge"), np.ones(9) / 9.0, mode="valid")
    seg = sm[: end + 12: 4]
    if len(seg) > 1 and np.abs(np.diff(seg)).max() > P.shadow_step:
        return 0
    return end


# ------------------------------------------------------------------ 1차 측정(쪽마다)
def measure_page(job):
    idx, data, P = job
    img = decode(data)
    h, w = img.shape[:2]
    small = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    gmax = small.max(axis=2)
    fr = P.frame // 2
    if fr > 0:                       # 스캐너 흰 테두리는 '배경'으로 취급
        gmax[:fr, :] = 0
        gmax[-fr:, :] = 0
        gmax[:, :fr] = 0
        gmax[:, -fr:] = 0
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    res = {"idx": idx, "w": w, "h": h}
    for s in "LR":
        band = max(dark_band(gmax, s, P), P.frame)
        zone = stack_zone_len(img, s, band, P)
        res["outer_" + s] = band + zone
        res["band_" + s] = band
        res["zone_" + s] = zone
        iz = stack_zone_len(img, s, P.frame, P)
        res["inner_" + s] = P.frame + iz + shadow_len(gray, s, P.frame + iz, P.cap_inner, P)
    # 위/아래 그림자는 책 바깥쪽 모서리 쪽 절반에서 주로 생기므로, 양쪽 절반을 따로 잰다
    tb = max(dark_band(gmax, "T", P), P.frame)
    bb = max(dark_band(gmax, "B", P), P.frame)
    for s, span in (("L", (0.02, 0.45)), ("R", (0.55, 0.98))):
        res["top_" + s] = tb + edge_shadow(gray, "T", tb, P.cap_top, P, span)
        res["bottom_" + s] = bb + edge_shadow(gray, "B", bb, P.cap_bottom, P, span)
    return res


# ------------------------------------------------------------------ 2차 계산(홀짝 판별/이상값 교정)
def rolling_fix(values, tol_up, tol_down, win):
    """같은 홀짝끼리 이웃 쪽 중앙값과 비교해 이상값을 교정.
    이웃보다 너무 '적게' 잘린 값(tol_down)은 검은 띠/줄무늬가 남아 눈에 띄므로 더 엄격하게,
    너무 '많이' 잘린 값(tol_up)은 여유 있게 봅니다."""
    v = np.asarray(values, float)
    out = v.copy()
    half = win // 2
    fixed = 0
    for i in range(len(v)):
        lo, hi = max(0, i - half), min(len(v), i + half + 1)
        med = np.median(np.delete(v[lo:hi], i - lo)) if hi - lo > 1 else v[i]
        if v[i] > med + tol_up or v[i] < med - tol_down:
            out[i] = med
            fixed += 1
    return out, fixed


def plan_pages(meas, P, log):
    groups = {0: [], 1: []}
    for m in meas:
        groups[m["idx"] % 2].append(m)
    gside = {}
    for g, lst in groups.items():
        if not lst:
            continue
        mL = np.median([m["outer_L"] for m in lst])
        mR = np.median([m["outer_R"] for m in lst])
        gside[g] = "L" if mL > mR else "R"
    for g in (0, 1):
        gside.setdefault(g, "R" if gside.get(1 - g) == "L" else "L")
    if P.first_page in ("left", "right"):
        first = "L" if P.first_page == "left" else "R"
        other = "R" if first == "L" else "L"
        gside = {0: first, 1: other}
    log(f"  홀수/짝수 자동 판별: PDF 1,3,5…쪽은 바깥쪽={'왼쪽' if gside.get(0)=='L' else '오른쪽'}, "
        f"2,4,6…쪽은 바깥쪽={'왼쪽' if gside.get(1)=='L' else '오른쪽'}")
    plan = {}
    nfix = 0
    for g, lst in groups.items():
        side = gside[g]
        inner_side = "R" if side == "L" else "L"
        outer = [m["outer_" + side] for m in lst]
        inner = [m["inner_" + inner_side] for m in lst]
        top = [m["top_" + side] for m in lst]
        bottom = [m["bottom_" + side] for m in lst]
        outer, f1 = rolling_fix(outer, P.tol_outer, P.tol_outer_low, P.smooth_win)
        inner, f2 = rolling_fix(inner, P.tol_inner, P.tol_inner_low, P.smooth_win)
        top, f3 = rolling_fix(top, P.tol_top, P.tol_top, P.smooth_win)
        bottom, f4 = rolling_fix(bottom, P.tol_bottom, P.tol_bottom_low, P.smooth_win)
        nfix += f1 + f2 + f3 + f4
        for j, m in enumerate(lst):
            o = min(outer[j], P.cap_outer + P.stack_window) + P.margin_outer
            i = inner[j] + P.margin_inner
            t = top[j] + P.margin_top
            b = bottom[j] + P.margin_bottom
            w, h = m["w"], m["h"]
            if side == "L":
                x0, x1 = int(round(o)), int(round(w - i))
            else:
                x0, x1 = int(round(i)), int(round(w - o))
            plan[m["idx"]] = {"side": side, "box": (x0, int(round(t)), x1, int(round(h - b))),
                              "outer": o, "inner": i, "top": t, "bottom": b}
    log(f"  이웃 쪽과 너무 달라서 자동 교정한 측정값: {nfix}개")
    # 위쪽은 홀수/짝수 쪽의 글자 시작 높이가 어긋나지 않도록 모든 쪽을 같은 기준선으로 자른다
    # (책 윗면은 스캐너 위쪽 끝에 맞춰 놓여 있으므로 위쪽 기준선이 곧 '같은 높이')
    tops = [pl["top"] for pl in plan.values()]
    top_all = float(np.percentile(tops, P.top_pct))
    for m in meas:
        pl = plan[m["idx"]]
        x0, y0, x1, y1 = pl["box"]
        pl["top"] = top_all
        pl["box"] = (x0, int(round(top_all)), x1, y1)
    log(f"  위쪽 공통 기준선: {top_all:.0f}px (모든 쪽 동일)")
    return plan


# ------------------------------------------------------------------ 기울기 / 상하 여백 / 제본 표시
def estimate_skew(crop, P):
    """잘라낸 쪽의 글줄 기울기를 도(°) 단위로 잰다. (+) = 반시계 방향으로 돌려야 반듯해짐.
    글자 줄이 정확히 가로일 때 '가로줄 합계'의 들쭉날쭉함이 가장 커진다는 성질을 이용한다.
    믿을 수 없으면 None."""
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    h, w = g.shape
    my, mx = int(h * 0.04), int(w * 0.04)
    ink = (g[my:h - my, mx:w - mx] < 125).astype(np.uint8)
    if int(ink.sum()) < 4000:
        return None
    hh, ww = ink.shape
    ctr = (ww / 2.0, hh / 2.0)

    def score(a):
        M = cv2.getRotationMatrix2D(ctr, a, 1.0)
        r = cv2.warpAffine(ink, M, (ww, hh), flags=cv2.INTER_NEAREST)
        prof = r.sum(axis=1).astype(np.float64)
        d = np.diff(prof)
        return float(np.dot(d, d))

    lim = P.skew_max
    coarse = np.arange(-lim, lim + 1e-6, 0.2)
    sc = [score(a) for a in coarse]
    k = int(np.argmax(sc))
    if k == 0 or k == len(coarse) - 1:
        return None                      # 범위 끝에서 최대 → 글줄이 아닌 그림/표 등
    fine = np.arange(coarse[k] - 0.2, coarse[k] + 0.2 + 1e-6, 0.05)
    sf = [score(a) for a in fine]
    best = float(fine[int(np.argmax(sf))])
    if max(sf) < 1.02 * score(0.0) and abs(best) > 0.3:
        return None                      # 0° 와 별 차이 없는데 각도만 큰 경우
    return best


def skew_job(job):
    idx, data, box, P = job
    img = decode(data)
    x0, y0, x1, y1 = box
    return idx, estimate_skew(img[y0:y1, x0:x1], P)


def fix_angles(angles, P):
    """홀/짝 쪽끼리 이웃을 보고, 못 잰 쪽·튀는 쪽은 이웃 중앙값으로 대체."""
    out = {}
    nfix = 0
    for g in (0, 1):
        ids = sorted(i for i in angles if i % 2 == g)
        vals = [angles[i] for i in ids]
        for j, i in enumerate(ids):
            nb = [vals[k] for k in range(max(0, j - 3), min(len(ids), j + 4)) if k != j and vals[k] is not None]
            med = float(np.median(nb)) if nb else 0.0
            v = vals[j]
            if v is None or abs(v - med) > P.skew_outlier:
                out[i] = med
                nfix += 1
            else:
                out[i] = v
    return out, nfix


def ink_rows_extent(out, P):
    """쪽 안의 글자·그림(어두운 것)이 차지하는 위·아래 끝 (없으면 None)."""
    g = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    h, w = g.shape
    mx = int(w * 0.03)
    cnt = (g[:, mx:w - mx] < 100).sum(axis=1)
    rows = cnt >= 4
    rows = rows & (np.roll(rows, 1) | np.roll(rows, -1))     # 홀로 떨어진 한 줄(티끌) 제외
    ys = np.where(rows)[0]
    if len(ys) == 0:
        return None
    return ys[0] * 2, ys[-1] * 2 + 1


def clean_spine_streaks(out, P):
    """쪽 좌/우 가장자리 가까이에 세로로 길게 남은 회색 줄(제본 그림자·접힌 자국)을 종이색으로 지운다.
    - 종이가 흰색인 쪽에만 적용, 색 띠·그림·글자(세로줄 포함 어두운 것)는 건드리지 않는다."""
    H, W = out.shape[:2]
    strip = int(P.streak_strip)
    r0, r1 = int(H * 0.05), int(H * 0.95)
    changed = 0
    for side in "LR":
        if side == "L":
            sl = slice(0, strip)
        else:
            sl = slice(W - strip, W)
        reg = out[r0:r1, sl]                       # 높이 x strip x 3
        ref_sl = slice(strip - 140, strip) if side == "L" else slice(0, 140)
        ref = reg[:, ref_sl].reshape(-1, 3)
        paper = np.median(ref, axis=0)
        if paper.min() < 232 or (paper.max() - paper.min()) > 14:
            continue                                # 종이가 흰색이 아닌 쪽(색 띠 등)은 건드리지 않음
        g = reg.max(axis=2).astype(np.int16)        # 가장 밝은 채널 기준(색 띠는 한 채널이 높음)
        gmin = reg.min(axis=2).astype(np.int16)
        pv = int(paper.mean())
        darker = (g < pv - 4) & (g > 150)           # 종이보다 조금 어두운 회색(진한 글자/선은 제외)
        gray = (g - gmin) < 22                      # 무채색
        frac = (darker & gray).mean(axis=0)         # 열마다: 위아래로 얼마나 길게 이어지는가
        bad = frac > 0.18                           # 은은한 그림자도 잡도록 낮게(글자 픽셀은 따로 보호)
        if not bad.any():
            continue
        bad = cv2.dilate(bad.astype(np.uint8).reshape(1, -1), np.ones((1, 21), np.uint8)).reshape(-1) > 0
        cols = np.where(bad)[0]
        x_idx = cols if side == "L" else cols + (W - strip)
        sub = out[:, x_idx]
        smax = sub.max(axis=2)
        smin = sub.min(axis=2)
        paintable = (smax >= 215) & ((smax - smin) < 22)      # 종이에 가까운 밝은 회색만 → 글자·그림·회색 상자는 그대로
        sub[paintable] = np.clip(paper, 0, 255).astype(np.uint8)
        out[:, x_idx] = sub
        changed += len(cols)
    return changed


# ------------------------------------------------------------------ 3차 출력(쪽마다)
def edge_fill(crop, side, P):
    """잘라낸 쪽의 한쪽 가장자리를 넓혀서 채워야 할 때 무엇으로 채울지 정합니다.
    - 종이색(흰색 계열)이면 그 색 한 가지로 채움  → 글자·그림 조각이 늘어나지 않음
    - 가장자리 색이 모서리(위/아래 끝)까지 똑같이 이어지면 '쪽 전체를 두른 배경색'이므로 그대로 늘림
    - 그 외(잘려 나간 얇은 테두리/띠)는 종이색(흰색)으로 채움  → 넓은 띠가 생기지 않음
    반환: ('const', (b,g,r)) 또는 ('replicate', None)"""
    h, w = crop.shape[:2]
    if side in "LR":
        r0, r1 = int(h * 0.10), int(h * 0.90)
        col = (lambda a, b: crop[a:b, :12]) if side == "L" else (lambda a, b: crop[a:b, w - 12:])
        edge = np.median(col(r0, r1).reshape(-1, 3), axis=0)
        c_top = np.median(col(0, max(int(h * 0.03), 4)).reshape(-1, 3), axis=0)
        c_bot = np.median(col(h - max(int(h * 0.03), 4), h).reshape(-1, 3), axis=0)
    else:
        c0, c1 = int(w * 0.10), int(w * 0.90)
        row = (lambda a, b: crop[:12, a:b]) if side == "T" else (lambda a, b: crop[h - 12:, a:b])
        edge = np.median(row(c0, c1).reshape(-1, 3), axis=0)
        c_top = np.median(row(0, max(int(w * 0.03), 4)).reshape(-1, 3), axis=0)
        c_bot = np.median(row(w - max(int(w * 0.03), 4), w).reshape(-1, 3), axis=0)
    if edge.min() >= 215:                      # 종이색
        return "const", tuple(int(v) for v in edge)
    if np.abs(c_top - edge).max() <= 28 and np.abs(c_bot - edge).max() <= 28:
        return "replicate", None               # 쪽 전체를 두른 배경색
    return "const", (255, 255, 255)            # 잘린 띠/테두리


def add_pad(crop, side, amount, P):
    """crop 의 side 쪽에 amount 픽셀을 덧붙임."""
    if amount <= 0:
        return crop
    mode, color = edge_fill(crop, side, P)
    top = amount if side == "T" else 0
    bottom = amount if side == "B" else 0
    left = amount if side == "L" else 0
    right = amount if side == "R" else 0
    if mode == "replicate":
        return cv2.copyMakeBorder(crop, top, bottom, left, right, cv2.BORDER_REPLICATE)
    return cv2.copyMakeBorder(crop, top, bottom, left, right, cv2.BORDER_CONSTANT, value=color)


def build_geometry(img, box, scale, side, angle, P):
    """잘라내기 + 채우기 + (배율·정렬·회전) 변환 행렬. 측정(작게 그리기)과 최종 출력이 똑같은 식을 씁니다.
    반환: (채운 crop, 3x3 변환행렬 M0, 정보)"""
    x0, y0, x1, y1 = box
    crop = img[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]
    Wo, Ho = P.out_w, P.out_h
    pad_w = max(0, int(np.ceil(Wo / scale - cw)))
    pad_h = max(0, int(np.ceil(Ho / scale - ch)))
    inner_side = "R" if side == "L" else "L"          # 제본부 쪽(채움은 여기에)
    if P.align == "center":
        half = pad_w // 2
        crop = add_pad(crop, "L", half, P)
        crop = add_pad(crop, "R", pad_w - half, P)
    else:
        crop = add_pad(crop, inner_side, pad_w, P)
    crop = add_pad(crop, "B", pad_h, P)
    ch2, cw2 = crop.shape[:2]
    ws = cw2 * scale
    if P.align == "center":
        tx = (Wo - ws) / 2.0
    else:
        tx = 0.0 if side == "L" else Wo - ws
    S = np.array([[scale, 0, tx], [0, scale, 0.0], [0, 0, 1.0]])
    R = np.eye(3)
    if P.deskew and abs(angle) > 0.02:
        R = np.vstack([cv2.getRotationMatrix2D((Wo / 2.0, Ho / 2.0), float(angle), 1.0), [0, 0, 1.0]])
    info = {"pad_w": float(pad_w), "pad_h": float(pad_h),
            "cut_w": round(max(0.0, cw2 * scale - Wo), 1), "cut_h": round(max(0.0, ch2 * scale - Ho), 1)}
    return crop, R @ S, info


def ransac_line(ys, xs, tol, seed):
    """점들(y, x)에 x = a + b*y 직선을 맞춤. 들여쓰기·그림·쪽번호 같은 튀는 점은 무시(RANSAC).
    반환: (a, b, 맞은 점 수, 맞은 점의 y 범위) 또는 None"""
    n = len(ys)
    if n < 6:
        return None
    rng = np.random.default_rng(seed)
    best, best_key = None, None
    for _ in range(300):
        i, j = rng.choice(n, 2, replace=False)
        if abs(ys[j] - ys[i]) < 1e-6:
            continue
        b = (xs[j] - xs[i]) / (ys[j] - ys[i])
        a = xs[i] - b * ys[i]
        res = np.abs(xs - (a + b * ys))
        inl = res <= tol
        key = (int(inl.sum()), -float(res[inl].sum()))
        if best_key is None or key > best_key:
            best_key, best = key, inl
    if best is None or best.sum() < 6:
        return None
    b, a = np.polyfit(ys[best], xs[best], 1)
    res = np.abs(xs - (a + b * ys))
    inl = res <= tol
    if inl.sum() >= 6:
        b, a = np.polyfit(ys[inl], xs[inl], 1)
    return float(a), float(b), int(inl.sum()), float(ys[inl].max() - ys[inl].min())


def measure_keystone(img, seed=0):
    """(반듯하게 돌린 뒤의) 쪽 그림에서 글·그림 내용의 왼쪽 경계선과 오른쪽 경계선을 찾아
    위쪽 폭과 아래쪽 폭을 잽니다. 두 선이 평행하지 않으면 사다리꼴입니다.
    반환: {"kappa": 높이 1px당 폭의 상대 변화, "ym": 평균폭이 되는 높이, "cx": 가운데, "w_top", "w_bot"} 또는 None"""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    h, w = g.shape
    mx, my = int(w * 0.02), int(h * 0.02)
    ink = g[my:h - my, mx:w - mx] < 110
    hh, ww = ink.shape
    step = max(8, int(round(hh / 220)))          # 글 한 줄 정도 높이의 띠
    ys, xl, xr = [], [], []
    for y in range(0, hh - step + 1, step):
        cnt = ink[y:y + step].sum(axis=0)
        cols = np.where(cnt >= 2)[0]
        if len(cols) < 15:
            continue
        ys.append(y + step / 2.0)
        xl.append(cols[0])
        xr.append(cols[-1])
    if len(ys) < 10:
        return None
    ys, xl, xr = np.array(ys), np.array(xl, float), np.array(xr, float)
    tol = max(2.0, ww / 800.0)
    L = ransac_line(ys, xl, tol, seed)
    Rr = ransac_line(ys, xr, tol, seed + 1)
    if L is None or Rr is None:
        return None
    n = len(ys)
    for (_a, _b, cnt, span) in (L, Rr):
        if cnt < max(8, 0.25 * n) or span < 0.40 * hh:
            return None
    # 두 선이 함께 쓸 수 있는 높이 범위(겹치는 부분)
    y_top = max(ys.min(), 0.0)
    y_bot = ys.max()
    wt = (Rr[0] + Rr[1] * y_top) - (L[0] + L[1] * y_top)
    wb = (Rr[0] + Rr[1] * y_bot) - (L[0] + L[1] * y_bot)
    if wt < 0.3 * ww or wb < 0.3 * ww:
        return None
    wavg = (wt + wb) / 2.0
    ym = (y_top + y_bot) / 2.0
    kappa = (Rr[1] - L[1]) / wavg
    cx = ((L[0] + L[1] * ym) + (Rr[0] + Rr[1] * ym)) / 2.0
    return {"kappa": float(kappa), "ym": float(ym + my), "cx": float(cx + mx),
            "w_top": float(wt), "w_bot": float(wb)}


def keystone_job(job):
    """사다리꼴 측정 전용: 쪽을 절반 크기로 반듯하게 그린 뒤 위/아래 폭을 잰다."""
    idx, data, box, scale, side, angle, P = job
    img = decode(data)
    crop, M0, _ = build_geometry(img, box, scale, side, angle, P)
    Mh = np.diag([0.5, 0.5, 1.0]) @ M0
    small = cv2.warpAffine(crop, Mh[:2], (P.out_w // 2, P.out_h // 2), flags=cv2.INTER_AREA,
                           borderMode=cv2.BORDER_REPLICATE)
    r = measure_keystone(small, seed=idx)
    if r is None:
        return idx, None
    return idx, {"kappa": r["kappa"] / 2.0, "ym": r["ym"] * 2.0, "cx": r["cx"] * 2.0,
                 "w_top": r["w_top"] * 2.0, "w_bot": r["w_bot"] * 2.0}


def fix_keystone(raw, P):
    """잰 쪽은 그 쪽 값을 그대로 쓰고(쪽마다 스캔 상태가 다르므로),
    못 잰 쪽(그림·표지 등)은 같은 홀/짝 이웃 쪽들의 값이 서로 비슷할 때만 그 중앙값을 씁니다.
    아주 작은 차이는 0(보정 안 함). 값 q = 쪽 높이 전체에서 생기는 폭 차이 비율(kappa x 쪽 높이)."""
    Ho = P.out_h
    out = {}
    nfix = 0
    for g in (0, 1):
        ids = sorted(i for i in raw if i % 2 == g)
        q = [None if raw[i] is None or abs(raw[i]["kappa"] * Ho) > P.ks_max else raw[i]["kappa"] * Ho
             for i in ids]
        for j, i in enumerate(ids):
            v = q[j]
            nb = [q[k] for k in range(max(0, j - 3), min(len(ids), j + 4)) if k != j and q[k] is not None]
            steady = len(nb) >= 3 and (max(nb) - min(nb)) <= P.ks_outlier     # 이웃 쪽들이 서로 비슷함
            if v is None:
                v = float(np.median(nb)) if steady else 0.0
                nfix += 1
            elif steady and abs(v - float(np.median(nb))) > P.ks_jump:
                # 이웃 쪽들은 고른데 이 쪽만 크게 튐 → 글 배치(표·보기 목록 등) 때문에 잘못 잰 것으로 봄
                v = float(np.median(nb))
                nfix += 1
            if abs(v) < P.ks_min:
                v = 0.0
            base = raw[i] if (raw[i] is not None and q[j] is not None) else {}
            out[i] = {"kappa": v / Ho, "ym": base.get("ym", Ho / 2.0), "cx": base.get("cx", P.out_w / 2.0)}
    return out, nfix


def render_page(job):
    idx, data, box, scale, side, angle, ks, P = job
    img = decode(data)
    crop, M0, info = build_geometry(img, box, scale, side, angle, P)
    Wo, Ho = P.out_w, P.out_h

    dy = 0.0
    if P.vcenter:
        # 먼저 작게(1/2) 그려서 글 내용의 위/아래 끝을 잰 뒤, 위·아래 여백이 같아지도록 움직인다
        Mh = np.diag([0.5, 0.5, 1.0]) @ M0
        small = cv2.warpAffine(crop, Mh[:2], (Wo // 2, Ho // 2), flags=cv2.INTER_AREA,
                               borderMode=cv2.BORDER_REPLICATE)
        ext = ink_rows_extent(cv2.resize(small, (Wo, Ho), interpolation=cv2.INTER_NEAREST), P)
        if ext is not None:
            top_m, bot_m = ext[0], Ho - ext[1]
            if (ext[1] - ext[0]) >= P.vcenter_min * Ho:
                raw = (bot_m - top_m) / 2.0
                # 표지·구분 쪽처럼 위/아래가 일부러 다르게 디자인된 쪽(큰 차이)은 건드리지 않는다
                if abs(raw) <= P.vcenter_max:
                    dy = float(raw)

    kappa = float(ks["kappa"]) if (P.keystone and ks) else 0.0
    if kappa == 0.0:
        T = np.array([[1, 0, 0], [0, 1, dy], [0, 0, 1.0]])
        M = T @ M0
        out = cv2.warpAffine(crop, M[:2], (Wo, Ho), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    else:
        # 사다리꼴 보정: 줄(y)마다 가운데(cx)를 중심으로 가로 배율을 바꿔서
        # 위쪽 폭과 아래쪽 폭이 모두 '평균폭'이 되게 한다. (회전·배율과 합쳐 한 번에 다시 그림 → 화질 손실 최소)
        cx, ym = float(ks["cx"]), float(ks["ym"])
        Minv = np.linalg.inv(M0)
        out = np.empty((Ho, Wo, 3), np.uint8)
        xs = np.arange(Wo, dtype=np.float32)
        band = 512
        for y_a in range(0, Ho, band):
            y_b = min(Ho, y_a + band)
            yy = np.arange(y_a, y_b, dtype=np.float32)[:, None] - np.float32(dy)   # 위아래 이동 전 좌표
            r = 1.0 + np.float32(kappa) * (yy - np.float32(ym))
            xk = np.float32(cx) + (xs[None, :] - np.float32(cx)) * r                 # 사다리꼴 원래 위치
            mapx = (Minv[0, 0] * xk + Minv[0, 1] * yy + Minv[0, 2]).astype(np.float32)
            mapy = (Minv[1, 0] * xk + Minv[1, 1] * yy + Minv[1, 2]).astype(np.float32)
            out[y_a:y_b] = cv2.remap(crop, mapx, mapy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    nstreak = clean_spine_streaks(out, P) if P.streak else 0
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, int(P.quality)])
    if not ok:
        raise RuntimeError(f"{idx + 1}쪽 JPEG 저장 실패")
    info.update({"angle": round(float(angle), 2), "dy": round(dy, 1), "streak": nstreak,
                 "keystone_pct": round(kappa * Ho * 100.0, 2)})
    return idx, buf.tobytes(), info


# ------------------------------------------------------------------ 메인
def parse_pages(spec, n):
    if not spec:
        return list(range(n))
    res = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            res += list(range(int(a) - 1, min(int(b), n)))
        else:
            res.append(int(part) - 1)
    return [p for p in res if 0 <= p < n]


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="책 스캔 PDF 자동 보정 (여백 정리·기울기·사다리꼴·규격 용지 맞춤)")
    ap.add_argument("input", help="스캔한 PDF")
    ap.add_argument("output", nargs="?", help="결과 PDF (생략하면 '원본이름_정리.pdf')")
    ap.add_argument("--dpi", type=int, default=300, help="결과 해상도 (기본 300)")
    ap.add_argument("--align", choices=["outer", "center"], default="outer",
                    help="outer: 책 바깥쪽 기준 정렬(기본) / center: 가운데 정렬")
    ap.add_argument("--first-page", choices=["auto", "left", "right"], default="auto",
                    help="PDF 첫 쪽이 책의 왼쪽 쪽인지 오른쪽 쪽인지 (기본 auto: 자동 판별)")
    ap.add_argument("--quality", type=int, default=92, help="JPEG 품질 (기본 92)")
    ap.add_argument("--frame", type=int, default=None,
                    help="스캐너가 가장자리에 남기는 흰 테두리 폭(px, 기본 26). 테두리가 없는 스캐너는 0")
    ap.add_argument("--no-deskew", action="store_true", help="기울기 보정을 하지 않음")
    ap.add_argument("--no-vcenter", action="store_true", help="위·아래 여백 평균 맞춤을 하지 않음")
    ap.add_argument("--no-streak", action="store_true", help="좌우 제본 줄 지우기를 하지 않음")
    ap.add_argument("--no-keystone", action="store_true", help="사다리꼴(위/아래 폭 차이) 보정을 하지 않음")
    ap.add_argument("--paper", default="auto",
                    help="결과 용지: auto(책 크기에 가장 가까운 규격, 기본) 또는 " + ", ".join(PAPERS))
    ap.add_argument("--pages", help="일부만 처리 예: 1-20 또는 1,5,9")
    ap.add_argument("--workers", type=int, default=max(1, min(4, os.cpu_count() or 1)))
    ap.add_argument("--debug", help="점검용 폴더(측정표 CSV와 비교 그림 저장)")
    a = ap.parse_args(argv)

    P = Params(dpi=a.dpi, align=a.align, first_page=a.first_page, quality=a.quality)
    P.deskew = not a.no_deskew
    P.vcenter = not a.no_vcenter
    P.streak = not a.no_streak
    P.keystone = not a.no_keystone
    paper_arg = (a.paper or "auto").strip()
    if paper_arg.lower() != "auto":
        key = {k.lower(): k for k in PAPERS}.get(paper_arg.lower())
        if key is None:
            print("알 수 없는 용지 이름:", paper_arg, "→ 쓸 수 있는 값: auto,", ", ".join(PAPERS))
            return 2
        P.paper_w_mm, P.paper_h_mm = PAPERS[key]
        paper_arg = key
    src = a.input
    if not os.path.isfile(src):
        print("입력 파일을 찾을 수 없습니다:", src)
        return 2
    dst = a.output or os.path.splitext(src)[0] + "_정리.pdf"

    def log(msg):
        print(msg, flush=True)

    t0 = time.time()
    try:
        doc = fitz.open(src)
    except Exception as e:
        print("PDF를 열 수 없습니다(손상되었거나 암호가 걸린 파일일 수 있음):", e)
        return 2
    if doc.needs_pass:
        print("암호가 걸린 PDF는 처리할 수 없습니다. 암호를 푼 뒤 다시 실행해 주세요.")
        return 2
    pages = parse_pages(a.pages, len(doc))
    if not pages:
        print("처리할 쪽이 없습니다. --pages 값을 확인해 주세요.")
        return 2
    log(f"[1/4] PDF 읽는 중: 총 {len(doc)}쪽 중 {len(pages)}쪽 처리")
    datas = {}
    for p in pages:
        datas[p] = page_image_bytes(doc, doc[p], P.dpi)

    # 홀짝 판별은 '원래 쪽 번호' 기준이어야 하므로 idx는 PDF 쪽 인덱스를 그대로 사용
    first_img = decode(datas[pages[0]])
    pw_in = doc[pages[0]].rect.width / 72.0
    src_dpi = first_img.shape[1] / pw_in if pw_in > 0 else 300.0
    if not (50 <= src_dpi <= 1200):
        src_dpi = 300.0
    P.rescale_for(src_dpi / 300.0)
    if a.frame is not None:
        P.frame = int(a.frame)
    del first_img
    log("[2/4] 여백/그림자 위치 분석 중 …")
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        meas = []
        for k, r in enumerate(ex.map(measure_page, [(p, datas[p], P) for p in pages], chunksize=2), 1):
            meas.append(r)
            if k % 20 == 0 or k == len(pages):
                log(f"   분석 {k}/{len(pages)}")
    meas.sort(key=lambda m: m["idx"])

    plan = plan_pages(meas, P, log)

    heights = [pl["box"][3] - pl["box"][1] for pl in plan.values()]
    widths = [pl["box"][2] - pl["box"][0] for pl in plan.values()]
    book_h = float(np.percentile(heights, P.scale_pct)) / src_dpi * 25.4
    book_w = float(np.median(widths)) / src_dpi * 25.4
    if paper_arg.lower() == "auto":
        name, pw, ph, diff = nearest_paper(book_w, book_h)
        P.paper_w_mm, P.paper_h_mm = pw, ph
        kind = "규격과 거의 같음" if abs(diff) < 0.02 else ("규격보다 큼 → 축소" if diff > 0 else "규격보다 작음 → 확대")
        log(f"  책 한 쪽 크기(측정): 약 {book_w:.0f} x {book_h:.0f} mm → 가장 가까운 규격 용지 {name} "
            f"({pw:g} x {ph:g} mm), {kind}")
    else:
        log(f"  결과 용지: {paper_arg} ({P.paper_w_mm:g} x {P.paper_h_mm:g} mm) (사용자 지정)")
    scale = P.out_h / float(np.percentile(heights, P.scale_pct))
    log(f"  공통 배율: {scale:.4f}배 (모든 쪽 동일, 실제 크기 기준 {P.paper_h_mm / book_h * 100:.1f}%)")

    angles = {p: 0.0 for p in pages}
    if P.deskew:
        log("  글줄 기울기 재는 중 …")
        raw = {}
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            for idx, ang in ex.map(skew_job, [(p, datas[p], plan[p]["box"], P) for p in pages], chunksize=2):
                raw[idx] = ang
        angles, nfx = fix_angles(raw, P)
        va = np.array(list(angles.values()))
        log(f"  기울기 보정: |각도|>0.3° 인 쪽 {int((abs(va) > 0.3).sum())}쪽, 평균 {np.mean(abs(va)):.2f}° "
            f"(못 잰/튀는 값 {nfx}개는 이웃 쪽 값으로 대체)")

    kst = {p: None for p in pages}
    if P.keystone:
        log("  사다리꼴(위/아래 폭 차이) 재는 중 …")
        rawk = {}
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            jobs_k = [(p, datas[p], plan[p]["box"], scale, plan[p]["side"], angles[p], P) for p in pages]
            for idx, r in ex.map(keystone_job, jobs_k, chunksize=2):
                rawk[idx] = r
        kst, nkf = fix_keystone(rawk, P)
        q = np.array([abs(v["kappa"]) * P.out_h * 100 for v in kst.values()])
        nmeas = sum(1 for v in rawk.values() if v is not None)
        log(f"  사다리꼴 보정: 폭 차이 0.15% 이상인 쪽 {int((q > 0).sum())}쪽, 최대 {q.max():.2f}%, "
            f"평균 {q.mean():.2f}% (잰 쪽 {nmeas}쪽, 못 잰·튀는 {nkf}쪽은 이웃 쪽 값 사용)")

    log(f"[3/4] 잘라내고 {P.paper_w_mm:g} x {P.paper_h_mm:g} mm 용지에 맞추는 중 …")
    out_pdf = fitz.open()
    report = []
    jobs = [(p, datas[p], plan[p]["box"], scale, plan[p]["side"], angles[p], kst[p], P) for p in pages]
    results = {}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for k, (idx, jpg, info) in enumerate(ex.map(render_page, jobs, chunksize=2), 1):
            results[idx] = (jpg, info)
            if k % 20 == 0 or k == len(jobs):
                log(f"   처리 {k}/{len(jobs)}")
    for p in pages:
        jpg, info = results[p]
        page = out_pdf.new_page(width=P.page_pt[0], height=P.page_pt[1])
        page.insert_image(page.rect, stream=jpg)
        pl = plan[p]
        report.append({"쪽": p + 1, "바깥쪽": "왼쪽" if pl["side"] == "L" else "오른쪽",
                       "바깥제거px": round(pl["outer"]), "제본부제거px": round(pl["inner"]),
                       "위제거px": round(pl["top"]), "아래제거px": round(pl["bottom"]),
                       "제본부쪽 채움px": info["pad_w"], "아래 채움px": info["pad_h"],
                       "제본부쪽 잘림px": info["cut_w"], "아래 잘림px": info["cut_h"],
                       "기울기보정도": info["angle"], "사다리꼴보정%": info["keystone_pct"],
                       "위아래이동px": info["dy"], "제본줄지움열": info["streak"]})
    try:
        toc = doc.get_toc()
        if toc and len(pages) == len(doc):
            out_pdf.set_toc(toc)
        out_pdf.set_metadata({"title": (doc.metadata or {}).get("title", "") or os.path.basename(src)})
    except Exception:
        pass
    log("[4/4] 저장 중 …")
    out_pdf.save(dst, deflate=True, garbage=3)
    out_pdf.close()

    if a.debug:
        os.makedirs(a.debug, exist_ok=True)
        with open(os.path.join(a.debug, "측정표.csv"), "w", newline="", encoding="utf-8-sig") as f:
            wr = csv.DictWriter(f, fieldnames=list(report[0].keys()))
            wr.writeheader()
            wr.writerows(report)
        sample = pages[:: max(1, len(pages) // 12)][:12]
        tiles = []
        for p in sample:
            img = decode(datas[p])
            x0, y0, x1, y1 = plan[p]["box"]
            cv2.rectangle(img, (x0, y0), (x1, y1), (0, 0, 255), 16)
            left = cv2.resize(img, (360, int(360 * img.shape[0] / img.shape[1])))
            out_img = decode(results[p][0])
            right = cv2.resize(out_img, (360, int(360 * out_img.shape[0] / out_img.shape[1])))
            tile = np.full((max(left.shape[0], right.shape[0]) + 22, 740, 3), 255, np.uint8)
            tile[22:22 + left.shape[0], 0:360] = left
            tile[22:22 + right.shape[0], 380:740] = right
            cv2.putText(tile, f"p{p+1} {'L' if plan[p]['side']=='L' else 'R'}-outer", (4, 16),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1)
            tiles.append(tile)
        for k in range(0, len(tiles), 3):
            row = tiles[k:k + 3]
            while len(row) < 3:
                row.append(np.full_like(tiles[0], 255))
            hmax = max(t.shape[0] for t in row)
            row = [cv2.copyMakeBorder(t, 0, hmax - t.shape[0], 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255)) for t in row]
            cv2.imwrite(os.path.join(a.debug, f"비교_{k // 3 + 1}.png"), np.hstack(row))

    log(f"완료! {len(pages)}쪽, {time.time() - t0:.0f}초 → {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
