@echo off
REM ──────────────────────────────────────────
REM  HWP Worker 빌드 — hwp_worker.spec(onedir)으로 만들어
REM  resources\hwp_worker\ 에 hwp_worker.exe + _internal\ 을 통째로 넣는다.
REM ──────────────────────────────────────────
REM hidden import 목록의 기준은 hwp_worker.spec 이다(여기에 다시 적지 않는다).
REM 함수 안에서 지연 import 되는 모듈(win32timezone, hwp_merge, hwp_cover, hwp_topdf, ps_stitch,
REM pypdfium2 …)은 PyInstaller 정적 분석이 놓칠 수 있어 spec에 명시돼 있다. 특히 win32timezone이
REM 빠지면 빌드는 되지만 스캔이 0개로 나온다. 새 모듈을 지연 import 하면 spec에 먼저 추가할 것.
REM   pypdfium2 5.15.2 필요: python -m pip install pypdfium2==5.15.2

cd /d "%~dp0"

echo [1/2] PyInstaller로 hwp_worker 빌드 중...
python -m PyInstaller --noconfirm --distpath dist hwp_worker.spec
if errorlevel 1 (
    echo [오류] PyInstaller 빌드 실패
    exit /b 1
)

echo [2/2] resources\hwp_worker\ 교체...
if exist "..\resources\hwp_worker" rmdir /S /Q "..\resources\hwp_worker"
xcopy /E /I /Q /Y "dist\hwp_worker" "..\resources\hwp_worker"

echo [완료] resources\hwp_worker\ 준비됨
