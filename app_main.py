# -*- coding: utf-8 -*-
"""
책스캔 자동보정 – 실행 시작점 (exe 로 만들 때도 이 파일이 시작점)
=================================================================
  1) 실행 환경 점검 + 필요한 부품 자동 설치 + 환경 설정   (env_check.py)
  2) PDF 선택 : exe/bat 위로 끌어다 놓기, 명령줄 인수, 또는 파일 선택 창
  3) 보정 실행 : 여백 정리, 기울기, 사다리꼴(평균폭), 근사 규격 용지 맞춤   (scan_autofix.py)

사용 예:
  책스캔_자동보정.exe                       → 파일 선택 창이 뜸
  책스캔_자동보정.exe 책1.pdf 책2.pdf        → 여러 권을 차례로 처리
  책스캔_자동보정.exe 책.pdf --paper A4      → 용지를 A4 로 고정
  책스캔_자동보정.exe --check-only           → 환경 점검만
"""
import ctypes
import multiprocessing
import os
import sys
import traceback

import env_check

VERSION = "3.1"


def pick_files():
    """파일 선택 창. 안 되면 콘솔에서 경로를 입력받음."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        files = filedialog.askopenfilenames(title="보정할 스캔 PDF를 고르세요 (여러 개 가능)",
                                            filetypes=[("PDF 파일", "*.pdf"), ("모든 파일", "*.*")])
        root.destroy()
        return list(files)      # 창을 닫았으면 빈 목록
    except Exception:
        pass
    try:
        p = input("PDF 경로를 입력하세요 (탐색기에서 파일을 이 창으로 끌어다 놓아도 됩니다): ").strip().strip('"')
    except EOFError:
        return []
    return [p] if p else []


def mark_running():
    """실행 중임을 설치 프로그램에 알림 (installer/ScanAutoFix.iss 의 AppMutex). 끝나면 저절로 풀림."""
    if os.name == "nt":
        ctypes.windll.kernel32.CreateMutexW(None, False, "ScanAutoFix_Converting")


def split_args(argv):
    """PDF 파일 경로와 옵션을 나눔. 옵션 값(예: --paper A4)은 옵션 쪽에 남김."""
    files, opts = [], []
    takes_value = {"--dpi", "--align", "--first-page", "--quality", "--frame", "--pages", "--workers",
                   "--debug", "--paper", "--output"}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            opts.append(a)
            if a in takes_value and i + 1 < len(argv) and "=" not in a:
                opts.append(argv[i + 1])
                i += 1
        else:
            files.append(a)
        i += 1
    return files, opts


def pause_if_needed(interactive):
    if interactive:
        try:
            input("\n엔터 키를 누르면 창이 닫힙니다 …")
        except EOFError:
            pass


def main():
    env_check.setup_console()
    mark_running()
    argv = sys.argv[1:]
    check_only = "--check-only" in argv
    no_check = "--no-check" in argv
    no_pause = "--no-pause" in argv
    argv = [a for a in argv if a not in ("--check-only", "--no-check", "--no-pause")]
    files, opts = split_args(argv)
    # 더블클릭(인수 없음)이나 끌어다 놓기로 실행했으면 마지막에 창이 바로 닫히지 않게 멈춤
    interactive = (os.name == "nt") and not no_pause

    print(f"책스캔 자동보정 v{VERSION}  (여백 정리 · 기울기 · 사다리꼴 평균폭 · 규격 용지 맞춤)\n")
    if "--help" in opts or "-h" in files:
        import scan_autofix
        scan_autofix.main(["--help"])
        return 0

    out_dir = os.path.dirname(os.path.abspath(files[0])) if files else None
    env = {"ok": True, "workers": None}
    if not no_check:
        env = env_check.run(out_dir=out_dir)
        if not env["ok"]:
            print("환경에 문제가 있어 중단합니다. 위의 '!' 표시를 확인해 주세요.")
            pause_if_needed(interactive)
            return 3
    if check_only:
        pause_if_needed(interactive)
        return 0

    import scan_autofix    # 부품 준비가 끝난 뒤에 읽어야 함

    if not files:
        files = pick_files()
    if not files:
        print("선택한 PDF가 없습니다.")
        return 1
    if env.get("workers") and "--workers" not in opts:
        opts += ["--workers", str(env["workers"])]

    output = None
    if "--output" in opts:
        k = opts.index("--output")
        output = opts[k + 1] if k + 1 < len(opts) else None
        del opts[k:k + 2]
    fails = 0
    for n, f in enumerate(files, 1):
        f = f.strip().strip('"')
        print(f"\n######## ({n}/{len(files)}) {os.path.basename(f)}")
        if not f.lower().endswith(".pdf") or not os.path.isfile(f):
            print("  PDF 파일이 아니거나 찾을 수 없습니다:", f)
            fails += 1
            continue
        args = [f] + ([output] if output and len(files) == 1 else []) + opts
        try:
            rc = scan_autofix.main(args)
        except SystemExit as e:       # argparse 오류 등
            rc = e.code if isinstance(e.code, int) else 1
        except MemoryError:
            print("  메모리가 부족합니다. --workers 1 로 다시 실행해 보세요.")
            rc = 1
        except Exception:
            print("  처리 중 오류가 났습니다:")
            traceback.print_exc()
            rc = 1
        if rc:
            fails += 1
    print(f"\n모두 끝났습니다. 성공 {len(files) - fails}개, 실패 {fails}개")
    pause_if_needed(interactive)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    multiprocessing.freeze_support()     # exe 에서 여러 작업을 동시에 돌릴 때 꼭 필요
    sys.exit(main())
