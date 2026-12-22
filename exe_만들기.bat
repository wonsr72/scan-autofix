@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title 책스캔 자동보정 - 단독 실행 exe 만들기

echo ==========================================================
echo   책스캔 자동보정 : 단독 실행 프로그램(exe) 만들기
echo   - 파이썬이 없으면 자동으로 설치합니다
echo   - 필요한 부품을 설치하고 exe 한 개로 묶습니다
echo ==========================================================
echo.

rem ---------- 1. 운영체제 점검 ----------
set "ARCH=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "ARCH=%PROCESSOR_ARCHITEW6432%"
if /i not "%ARCH%"=="AMD64" goto :no64
echo [1/5] 운영체제: 64비트 Windows 확인

rem ---------- 2. 파이썬 찾기 / 자동 설치 ----------
set "PY="
py -3.12 -c "import sys" >nul 2>nul && set "PY=py -3.12"
if not defined PY py -3 -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>nul && set "PY=python"
if defined PY goto :havepy

echo [2/5] 파이썬이 없어 자동으로 설치합니다. 몇 분 걸릴 수 있습니다.
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
where winget >nul 2>nul
if errorlevel 1 goto :pydownload
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
if exist "%PYEXE%" goto :pyinstalled

:pydownload
echo        python.org 에서 설치 파일을 내려받는 중 ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile \"$env:TEMP\python-3.12.10-amd64.exe\""
if errorlevel 1 goto :nopy
"%TEMP%\python-3.12.10-amd64.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0
if not exist "%PYEXE%" goto :nopy

:pyinstalled
set "PY="%PYEXE%""

:havepy
for /f "delims=" %%v in ('call %PY% -c "import platform; print(platform.python_version())"') do set "PYVER=%%v"
echo [2/5] 파이썬 %PYVER% 사용

rem ---------- 3. 빌드 전용 가상환경 + 부품 설치 ----------
echo [3/5] 빌드용 부품 설치 중 ... 처음에는 몇 분 걸립니다
if not exist ".build_venv\Scripts\python.exe" %PY% -m venv .build_venv
if errorlevel 1 goto :fail
set "VPY=.build_venv\Scripts\python.exe"
"%VPY%" -m pip install --disable-pip-version-check --upgrade pip >nul
"%VPY%" -m pip install --disable-pip-version-check -r requirements.txt pyinstaller
if errorlevel 1 goto :fail

rem ---------- 4. exe 만들기 ----------
echo [4/5] exe 만드는 중 ...
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --console --name ScanAutoFix ^
  --hidden-import env_check --hidden-import scan_autofix ^
  --exclude-module onnxruntime --exclude-module matplotlib --exclude-module pandas ^
  app_main.py
if errorlevel 1 goto :fail
copy /y "dist\ScanAutoFix.exe" "책스캔_자동보정.exe" >nul
if errorlevel 1 goto :fail

rem ---------- 5. 만든 exe 시험 실행 ----------
echo [5/5] 만든 exe 로 환경 점검을 시험 실행합니다
rem cmd 가 한글 이름 exe 를 바로 실행하지 못하는 경우가 있어 같은 파일인 dist\ScanAutoFix.exe 로 시험
"dist\ScanAutoFix.exe" --check-only --no-pause
if errorlevel 1 goto :fail

echo.
echo 완성! 이 폴더의 "책스캔_자동보정.exe" 하나만 있으면 됩니다.
echo 다른 PC 에 복사해도 파이썬 없이 실행됩니다.
echo 사용법: PDF 파일을 exe 위로 끌어다 놓거나, exe 를 더블클릭해서 파일을 고르세요.
if not defined CI pause
exit /b 0

:no64
echo [오류] 64비트 Windows 에서만 만들 수 있습니다.
if not defined CI pause
exit /b 1

:nopy
echo [오류] 파이썬을 자동으로 설치하지 못했습니다.
echo        https://www.python.org 에서 직접 설치한 뒤 다시 실행해 주세요.
echo        설치할 때 "Add python.exe to PATH" 를 꼭 체크하세요.
if not defined CI pause
exit /b 1

:fail
echo [오류] 만드는 도중 문제가 생겼습니다. 위 메시지를 확인해 주세요.
if not defined CI pause
exit /b 1
