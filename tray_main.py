# -*- coding: utf-8 -*-
"""
책스캔 자동보정 – 작업 표시줄 알림 영역(트레이) 프로그램
========================================================
Windows 를 켤 때 자동으로 실행되어 시계 옆에 아이콘으로 조용히 대기합니다.
창을 띄우지 않으며, 아이콘을 누르면 PDF 고르는 창이 열립니다.

  ScanAutoFixTray.exe                 → 알림 영역에서 대기
  ScanAutoFixTray.exe --welcome       → 대기하면서 안내 알림을 한 번 표시 (설치 직후)
  ScanAutoFixTray.exe --startup on    → 시작프로그램 등록만 하고 끝 (off 는 해제)
"""
import ctypes
import os
import subprocess
import sys
import time

APP_NAME = "책스캔 자동보정"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "ScanAutoFix"          # installer/ScanAutoFix.iss 의 [Registry] 와 같아야 함
MUTEX_NAME = "ScanAutoFixTray_SingleInstance"
ERROR_ALREADY_EXISTS = 183


def base_dir():
    return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


def resource(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.join(base_dir(), "installer")), name)


def error_box(msg):
    ctypes.windll.user32.MessageBoxW(None, msg, APP_NAME, 0x10)


# ------------------------------------------------------------------ 시작프로그램
def startup_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_VALUE)
        return True
    except OSError:
        return False


def set_startup(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ,
                              '"%s"' % os.path.join(base_dir(), "ScanAutoFixTray.exe"))
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except FileNotFoundError:
                pass


# ------------------------------------------------------------------ 메뉴 동작
def open_converter():
    exe = os.path.join(base_dir(), "ScanAutoFix.exe")
    try:
        subprocess.Popen([exe], cwd=os.path.expanduser("~"),
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    except OSError as e:
        error_box(f"보정 프로그램을 열 수 없습니다.\n{exe}\n\n{e}")


def open_manual():
    path = os.path.join(base_dir(), "사용설명서.txt")
    try:
        os.startfile(path)
    except OSError as e:
        error_box(f"사용설명서를 열 수 없습니다.\n{path}\n\n{e}")


def toggle_startup(icon, item):
    try:
        set_startup(not startup_enabled())
    except OSError as e:
        error_box(f"시작프로그램 설정을 바꾸지 못했습니다.\n\n{e}")
    icon.update_menu()


def run_tray(welcome):
    import pystray
    from PIL import Image

    M = pystray.MenuItem
    icon = pystray.Icon("ScanAutoFix", Image.open(resource("app.ico")), APP_NAME, pystray.Menu(
        M("PDF 골라서 보정하기", lambda icon, item: open_converter(), default=True),
        M("사용설명서", lambda icon, item: open_manual()),
        pystray.Menu.SEPARATOR,
        M("Windows 켤 때 자동 실행", toggle_startup, checked=lambda item: startup_enabled()),
        M("종료", lambda icon, item: icon.stop()),
    ))

    def setup(ic):
        # 로그인 직후에는 작업 표시줄이 아직 준비되지 않아 등록이 실패할 수 있어 다시 시도
        for _ in range(30):
            try:
                ic.visible = True
                break
            except OSError:
                time.sleep(2)
        if welcome and ic.visible:
            ic.notify("시계 옆 아이콘을 누르면 PDF를 골라 보정할 수 있어요.", APP_NAME)

    icon.run(setup=setup)


def main():
    argv = sys.argv[1:]
    if "--startup" in argv:
        value = argv[argv.index("--startup") + 1:][:1]
        if value not in (["on"], ["off"]):
            return 2
        set_startup(value == ["on"])
        return 0

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)    # 끝날 때까지 갖고 있음
    if handle and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return 0
    run_tray("--welcome" in argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
