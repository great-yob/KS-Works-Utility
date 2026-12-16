# -*- mode: python ; coding: utf-8 -*-
# image_worker (이미지 변환, worker.py) — onedir 빌드: resources/image_worker/ 에
# image_worker.exe + _internal/ 이 그대로 들어간다. onefile은 실행할 때마다 압축을 임시 폴더에
# 풀어(약 1초) 느렸고, 강제 종료되면 _MEI 폴더가 남았다(2026-12).
# excludes: Pillow가 선택적으로 import하는 numpy/yaml 등이 딸려 들어와 있었다(코드는 안 씀).

a = Analysis(
    ['worker.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'yaml', 'tkinter', '_tkinter', 'ssl', '_ssl', 'PIL.ImageTk', 'PIL.ImageQt'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='image_worker',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='image_worker',
)
