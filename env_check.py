# -*- coding: utf-8 -*-
"""
실행 환경 점검 · 부품 자동 설치 · 환경 설정  (표준 라이브러리만 사용)
=====================================================================
프로그램을 돌리기 전에 아래를 차례로 확인합니다.

  1) 운영체제 : 종류, 버전, 64비트 여부
  2) 하드웨어 : CPU 코어 수, 전체/사용 가능 메모리, 결과를 저장할 디스크의 남은 용량
  3) 실행 부품 : numpy, OpenCV(cv2), PyMuPDF
       - 파이썬 스크립트로 실행할 때 : 없는 부품을 pip 로 자동 설치 (pip 가 없으면 ensurepip 로 먼저 설치)
       - exe 로 실행할 때 : 부품은 exe 안에 들어 있으므로, 제대로 읽히는지만 확인
       - Windows 에서 'Visual C++ 런타임'이 없어 OpenCV 를 못 읽으면 Microsoft 공식 설치 파일을 받아 자동 설치
  4) 환경 설정 : 콘솔 UTF-8 설정, 메모리·CPU 에 맞는 동시 작업 수 계산,
                 결과를 '책스캔_설정.json' 과 '환경점검_결과.txt' 로 저장
"""
import ctypes
import importlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

REQUIRED = [  # (import 이름, pip 이름, 보여줄 이름)
    ("numpy", "numpy", "numpy"),
    ("cv2", "opencv-python-headless", "OpenCV"),
    ("pymupdf", "pymupdf<2", "PyMuPDF"),   # 2.x 는 AI 부품(onnxruntime 등)까지 깔려 무거움
]
VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"   # Microsoft 공식 주소
MIN_PY = (3, 9)
MB_PER_WORKER = 700        # 300dpi 한 쪽을 처리할 때 작업 하나가 쓰는 메모리(여유 포함)
MB_PER_PAGE_OUT = 0.9      # 결과 PDF 한 쪽당 대략 용량


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def app_dir():
    """설정·점검 결과를 둘 폴더: exe 옆(쓸 수 없으면 사용자 폴더)."""
    base = os.path.dirname(sys.executable if is_frozen() else os.path.abspath(__file__))
    try:
        test = os.path.join(base, ".write_test")
        with open(test, "w") as f:
            f.write("x")
        os.remove(test)
        return base
    except OSError:
        d = os.path.join(os.path.expanduser("~"), "책스캔_자동보정")
        os.makedirs(d, exist_ok=True)
        return d


# ------------------------------------------------------------------ 콘솔
def setup_console():
    """Windows 콘솔을 UTF-8 로 바꿔 한글이 깨지지 않게 함."""
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    os.environ.setdefault("PYTHONUTF8", "1")


# ------------------------------------------------------------------ 하드웨어 / OS
def memory_mb():
    """(전체, 사용 가능) 메모리 MB. 모르면 (None, None)."""
    try:
        if os.name == "nt":
            class MEMSTAT(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEMSTAT()
            m.dwLength = ctypes.sizeof(MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.ullTotalPhys // 2**20, m.ullAvailPhys // 2**20
        elif os.path.exists("/proc/meminfo"):
            info = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    info[k] = int(v.split()[0])
            return info["MemTotal"] // 1024, info.get("MemAvailable", info.get("MemFree", 0)) // 1024
        elif sys.platform == "darwin":
            total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]).strip()) // 2**20
            return total, total // 2
    except Exception:
        pass
    return None, None


def cpu_name():
    try:
        if os.name == "nt":
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        if os.path.exists("/proc/cpuinfo"):
            with open("/proc/cpuinfo") as f:
                for line in f:
                    if line.startswith("model name"):
                        return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or platform.machine()


def os_info():
    sysname = platform.system()
    ver = platform.version()
    rel = platform.release()
    if sysname == "Windows":
        try:
            build = sys.getwindowsversion().build
            rel = "11" if build >= 22000 else rel
            ver = f"{ver} (build {build})"
        except Exception:
            pass
    return sysname, rel, ver, platform.machine(), sys.maxsize > 2**32


# ------------------------------------------------------------------ 부품
def try_import(mod):
    try:
        if mod == "pymupdf":
            try:
                importlib.import_module("pymupdf")
            except ImportError:
                importlib.import_module("fitz")
        else:
            importlib.import_module(mod)
        return True, ""
    except Exception as e:      # ImportError 뿐 아니라 DLL 읽기 실패(OSError)도 잡는다
        return False, f"{type(e).__name__}: {e}"


def pip_install(pkgs, log):
    """없는 부품을 pip 로 설치 (스크립트로 실행할 때만)."""
    py = sys.executable
    ok, _ = try_import("pip")
    if not ok:
        log("   pip 가 없어 먼저 설치합니다 (ensurepip) …")
        subprocess.call([py, "-m", "ensurepip", "--upgrade"])
    cmd = [py, "-m", "pip", "install", "--disable-pip-version-check", "--upgrade"] + pkgs
    log("   설치 명령: " + " ".join(cmd[2:]))
    r = subprocess.call(cmd)
    if r != 0:      # 관리자 권한이 없을 때를 대비해 사용자 폴더에 다시 시도
        r = subprocess.call(cmd[:4] + ["--user"] + cmd[4:])
    importlib.invalidate_caches()
    return r == 0


def vc_runtime_present():
    if os.name != "nt":
        return True
    sysdir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    return all(os.path.exists(os.path.join(sysdir, d)) for d in ("vcruntime140.dll", "msvcp140.dll"))


def install_vc_runtime(log):
    """Microsoft Visual C++ 재배포 패키지를 받아서 설치 (관리자 승인 창이 뜰 수 있음)."""
    if os.name != "nt":
        return False
    path = os.path.join(tempfile.gettempdir(), "vc_redist.x64.exe")
    try:
        log("   Microsoft Visual C++ 런타임을 내려받는 중 …")
        urllib.request.urlretrieve(VC_REDIST_URL, path)
        log("   설치 중 … (관리자 승인 창이 뜨면 '예'를 눌러 주세요)")
        r = subprocess.call([path, "/install", "/passive", "/norestart"])
        return r in (0, 1638, 3010)    # 0 성공, 1638 이미 최신, 3010 재부팅 필요
    except Exception as e:
        log(f"   런타임 자동 설치 실패: {e}")
        return False


# ------------------------------------------------------------------ 점검 전체
def run(out_dir=None, n_pages_hint=0, log=print, auto_install=True):
    """환경을 점검하고 필요한 것을 설치·설정한다.
    반환: dict(ok=bool, workers=int, report=[...], settings_path=...)"""
    setup_console()
    rep = []

    def say(msg):
        rep.append(msg)
        log(msg)

    ok_all = True
    say("=" * 58)
    say(" 실행 환경 점검 (운영체제 · 하드웨어 · 실행 부품)")
    say("=" * 58)
    sysname, rel, ver, mach, is64 = os_info()
    say(f"[운영체제] {sysname} {rel}  {ver}  ({mach}, {'64비트' if is64 else '32비트'})")
    if sysname == "Windows":
        try:
            if sys.getwindowsversion().major < 10:
                say("   ! Windows 10 이상을 권장합니다. (7/8 에서는 일부 부품이 동작하지 않을 수 있음)")
        except Exception:
            pass
    if not is64:
        say("   ! 32비트 환경입니다. 큰 PDF 는 메모리가 모자랄 수 있습니다.")

    cores = os.cpu_count() or 1
    tot, avail = memory_mb()
    say(f"[CPU] {cpu_name()}  / 논리 코어 {cores}개")
    if tot:
        say(f"[메모리] 전체 {tot / 1024:.1f} GB, 사용 가능 {avail / 1024:.1f} GB")
    else:
        say("[메모리] 확인할 수 없음 (기본값으로 진행)")

    target = out_dir or os.getcwd()
    try:
        du = shutil.disk_usage(target)
        free_gb = du.free / 2**30
        need_mb = max(200.0, n_pages_hint * MB_PER_PAGE_OUT * 2.0)
        say(f"[디스크] '{os.path.splitdrive(os.path.abspath(target))[0] or '/'}' 남은 용량 {free_gb:.1f} GB"
            f" (필요 예상 {need_mb:.0f} MB)")
        if du.free / 2**20 < need_mb:
            say("   ! 남은 용량이 부족합니다. 다른 드라이브에 저장하거나 공간을 비워 주세요.")
            ok_all = False
    except Exception:
        say("[디스크] 확인할 수 없음")

    if not is_frozen():
        say(f"[파이썬] {platform.python_version()}  ({sys.executable})")
        if sys.version_info < MIN_PY:
            say(f"   ! 파이썬 {MIN_PY[0]}.{MIN_PY[1]} 이상이 필요합니다.")
            ok_all = False
    else:
        say("[실행 형태] 단독 실행 파일(exe) – 파이썬 설치 없이 동작")

    # 부품
    if os.name == "nt":
        say("[Visual C++ 런타임] " + ("있음" if vc_runtime_present() else "시스템에 없음 (부품을 못 읽을 때만 자동 설치)"))
    missing = []
    for mod, pipname, label in REQUIRED:
        good, err = try_import(mod)
        say(f"[부품] {label:<8} {'OK' if good else '없음/오류'}" + ("" if good else f"  ({err[:90]})"))
        if not good:
            missing.append((mod, pipname, label, err))
    if missing and auto_install:
        if is_frozen():
            if os.name == "nt" and any(("DLL" in m[3]) or ("OSError" in m[3]) for m in missing):
                if install_vc_runtime(say):
                    missing = [m for m in missing if not try_import(m[0])[0]]
        else:
            say("→ 없는 부품을 자동으로 설치합니다 (처음 한 번만, 인터넷 필요) …")
            pip_install([m[1] for m in missing], say)
            missing = [m for m in missing if not try_import(m[0])[0]]
        for m in missing:
            say(f"   ! {m[2]} 를 준비하지 못했습니다.")
        if not missing:
            say("   부품 준비 완료")
    if missing:
        ok_all = False

    # 환경 설정: 동시 작업 수
    workers = max(1, min(cores, 8))
    if avail:
        workers = max(1, min(workers, int((avail - 800) // MB_PER_WORKER)))
    dpi = 300
    if avail and avail < 2000:
        say("   ! 사용 가능 메모리가 2GB 미만입니다. 한 번에 하나씩 처리합니다.")
        workers = 1
    say(f"[설정] 동시 작업 수 {workers}개, 결과 해상도 {dpi}dpi")

    settings = {"workers": workers, "dpi": dpi, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "os": f"{sysname} {rel}", "cpu_cores": cores, "ram_mb": tot, "ok": ok_all}
    base = app_dir()
    spath = os.path.join(base, "책스캔_설정.json")
    try:
        with open(spath, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        with open(os.path.join(base, "환경점검_결과.txt"), "w", encoding="utf-8-sig") as f:
            f.write("\n".join(rep) + "\n")
    except OSError:
        spath = None
    say("점검 결과: " + ("정상 – 실행할 수 있습니다." if ok_all else "문제가 있습니다. 위의 '!' 표시를 확인해 주세요."))
    say("-" * 58)
    return {"ok": ok_all, "workers": workers, "dpi": dpi, "report": rep, "settings_path": spath}


if __name__ == "__main__":
    r = run()
    sys.exit(0 if r["ok"] else 1)
