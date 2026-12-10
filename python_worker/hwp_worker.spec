# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['hwp_worker.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['pythoncom', 'pywintypes', 'win32timezone', 'win32com', 'win32com.client', 'worker', 'hwp_pagemap', 'hwp_pageapi', 'hwp_rotation', 'hwp_merge', 'hwp_link', 'hwp_cellfill', 'win32com.client.dynamic', 'win32api', 'hwp_cover', 'hwp_topdf', 'win32clipboard', 'win32con', 'win32print', 'win32gui', 'ps_stitch', 'pypdfium2', 'pypdfium2_raw'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='hwp_worker',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
