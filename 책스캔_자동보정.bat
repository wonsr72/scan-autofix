@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title 책스캔 자동보정 (파이썬 스크립트로 실행)

rem exe 가 있으면 exe 로 실행
if exist "%~dp0책스캔_자동보정.exe" (
    "%~dp0책스캔_자동보정.exe" %*
    exit /b
)

set "PY="
py -3 -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>nul && set "PY=python"
if not defined PY goto :nopy

set PYTHONUTF8=1
rem 실행 전에 환경 점검을 하고, 없는 부품은 자동으로 설치합니다
%PY% "%~dp0app_main.py" %*
exit /b

:nopy
echo [안내] 파이썬이 없습니다. "exe_만들기.bat" 를 실행하면 파이썬 설치와 exe 만들기를 자동으로 합니다.
pause
exit /b 1
