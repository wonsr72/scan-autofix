# -*- mode: python ; coding: utf-8 -*-
# 설치용 빌드: 보정 프로그램(ScanAutoFix)과 트레이(ScanAutoFixTray)를 한 폴더에 부품을 나눠 쓰게 묶음.
# 한 개짜리 exe 와 달리 실행할 때마다 압축을 풀지 않아 빨리 열린다.
import os
import re
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

ROOT = os.path.dirname(SPECPATH)
ICON = os.path.join(SPECPATH, "app.ico")
with open(os.path.join(ROOT, "app_main.py"), encoding="utf-8") as f:
    VERSION = re.search(r'^VERSION = "([\d.]+)"', f.read(), re.M).group(1)


def version_info(desc, exe):
    nums = tuple((list(map(int, VERSION.split("."))) + [0] * 4)[:4])
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[StringFileInfo([StringTable("041204B0", [
                  StringStruct("FileDescription", desc), StringStruct("ProductName", "책스캔 자동보정"),
                  StringStruct("FileVersion", VERSION), StringStruct("ProductVersion", VERSION),
                  StringStruct("OriginalFilename", exe)])]),
              VarFileInfo([VarStruct("Translation", [0x0412, 1200])])])


conv = Analysis([os.path.join(ROOT, "app_main.py")], pathex=[ROOT],
                hiddenimports=["env_check", "scan_autofix"],
                excludes=["onnxruntime", "matplotlib", "pandas", "PIL"])
tray = Analysis([os.path.join(ROOT, "tray_main.py")], pathex=[ROOT],
                hiddenimports=["pystray._win32"], datas=[(ICON, ".")],
                excludes=["numpy", "cv2", "tkinter"])

conv_exe = EXE(PYZ(conv.pure), conv.scripts, [], exclude_binaries=True, name="ScanAutoFix",
               console=True, icon=ICON, version=version_info("책스캔 자동보정", "ScanAutoFix.exe"))
tray_exe = EXE(PYZ(tray.pure), tray.scripts, [], exclude_binaries=True, name="ScanAutoFixTray",
               console=False, icon=ICON, version=version_info("책스캔 자동보정 (알림 영역)", "ScanAutoFixTray.exe"))
COLLECT(conv_exe, conv.binaries, conv.datas, tray_exe, tray.binaries, tray.datas, name="ScanAutoFixApp")
