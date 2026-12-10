@echo off
REM ──────────────────────────────────────────
REM  HWP Worker 빌드 스크립트
REM  PyInstaller로 hwp_worker.py → hwp_worker.exe 빌드 후
REM  resources/hwp_worker/ 에 복사합니다.
REM ──────────────────────────────────────────

cd /d "%~dp0"

echo [1/3] PyInstaller로 hwp_worker.exe 빌드 중...
REM pythoncom/pywintypes(=COM, StgOpenStorage/EnumElements)와 sibling 모듈 worker는
REM 함수 안에서 지연 import되어 PyInstaller 정적 분석이 놓칠 수 있으므로 명시한다.
REM 특히 win32timezone: IStorage 열거 시 enum.Next()가 STATSTG의 시간 필드를 변환하며
REM win32timezone를 지연 import하는데, 이게 빠지면 빌드는 되지만 런타임에 열거가 실패해
REM 스캔이 0개로 나오고 변환도 0개가 된다(앱에서 "이미지 0개"의 실제 원인이었음).
REM hwp_pagemap(그림별 쪽 번호 계산)은 최상위 import라 정적 분석에 잡히지만,
REM 빠지면 로그의 쪽 칩만 조용히 사라지므로 함께 명시해 둔다.
REM hwp_rotation(회전 그림 바로 세우기)도 같은 이유 — 빠지면 회전이 조용히 그대로 남는다.
REM hwp_merge(한글 합본기)는 --merge 명령에서만 지연 import된다 — 빠지면 합치기만 실패한다.
REM win32com.client.dynamic도 합본기가 지연 import한다(gencache 없이 한글을 띄움).
REM hwp_link(연결 그림으로 꺼내기)는 가드된 import — 빠지면 --link만 조용히 건너뛴다.
REM hwp_cellfill(셀 배경그림 꺼내기)도 가드된 import — 빠지면 --cell-fill이 오류 줄만 남긴다.
REM hwp_cover(표지 제작)·hwp_topdf(PDF 변환)는 --cover-*/--pdf* 명령에서만 지연 import된다.
REM win32clipboard·win32con(표지를 클립보드에 올림)과 win32print·win32gui(Adobe PDF 프린터·용지)도 그 안에서만 쓴다.
REM ps_stitch·pypdfium2(PDF 변환 — 한글 2010의 찢어진 그림 합치기, PDF 판독)도 함수 안에서만 import한다.
REM   pypdfium2 5.15.2 필요: python -m pip install pypdfium2==5.15.2 (pdfium.dll은 PyInstaller 훅이 챙김)
pyinstaller --onefile --name hwp_worker --distpath dist ^
    --hidden-import pythoncom ^
    --hidden-import pywintypes ^
    --hidden-import win32timezone ^
    --hidden-import win32com ^
    --hidden-import win32com.client ^
    --hidden-import worker ^
    --hidden-import hwp_pagemap ^
    --hidden-import hwp_pageapi ^
    --hidden-import hwp_rotation ^
    --hidden-import hwp_merge ^
    --hidden-import hwp_link ^
    --hidden-import hwp_cellfill ^
    --hidden-import win32com.client.dynamic ^
    --hidden-import win32api ^
    --hidden-import hwp_cover ^
    --hidden-import hwp_topdf ^
    --hidden-import win32clipboard ^
    --hidden-import win32con ^
    --hidden-import win32print ^
    --hidden-import win32gui ^
    --hidden-import ps_stitch ^
    --hidden-import pypdfium2 ^
    --hidden-import pypdfium2_raw ^
    hwp_worker.py

if errorlevel 1 (
    echo [오류] PyInstaller 빌드 실패
    exit /b 1
)

echo [2/3] resources/hwp_worker/ 폴더 생성...
if not exist "..\resources\hwp_worker" mkdir "..\resources\hwp_worker"

echo [3/3] exe 복사 중...
copy /Y "dist\hwp_worker.exe" "..\resources\hwp_worker\hwp_worker.exe"

echo [완료] resources\hwp_worker\hwp_worker.exe 준비됨
