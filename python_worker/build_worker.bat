@echo off
REM image_worker (이미지 변환) 빌드 — image_worker.spec(onedir)으로 만들어
REM resources\image_worker\ 에 image_worker.exe + _internal\ 을 통째로 넣는다.
cd /d "%~dp0"
python -m pip install pyinstaller pillow -q
python -m PyInstaller --noconfirm --distpath dist image_worker.spec
if errorlevel 1 (
    echo [오류] PyInstaller 빌드 실패
    exit /b 1
)
if exist "..\resources\image_worker" rmdir /S /Q "..\resources\image_worker"
xcopy /E /I /Q /Y "dist\image_worker" "..\resources\image_worker"
echo [완료] resources\image_worker\ 준비됨
