# -*- mode: python ; coding: utf-8 -*-
# hwp_worker — onedir 빌드: resources/hwp_worker/ 에 hwp_worker.exe + _internal/ 이 그대로 들어간다
# (onefile은 실행마다 약 1.25초 압축 풀기 + 취소(taskkill) 때 _MEI 폴더가 TEMP에 남았다, 2026-12).
# hiddenimports가 기준 목록이다(build_hwp_worker.bat은 이 spec으로 빌드). numpy는 ps_stitch가 쓰므로 둔다.
# excludes: 안 쓰는 MFC UI(Pythonwin/win32ui), yaml, tkinter, ssl.


a = Analysis(
    ['hwp_worker.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['pythoncom', 'pywintypes', 'win32timezone', 'win32com', 'win32com.client', 'worker', 'hwp_pagemap', 'hwp_pageapi', 'hwp_rotation', 'hwp_merge', 'hwp_link', 'hwp_cellfill', 'win32com.client.dynamic', 'win32api', 'hwp_cover', 'hwp_topdf', 'win32clipboard', 'win32con', 'win32print', 'win32gui', 'ps_stitch', 'pypdfium2', 'pypdfium2_raw', 'toc_check', 'toc_doc', 'toc_text', 'toc_pages', 'toc_hwp5', 'toc_hwpx', 'toc_blocks', 'toc_find', 'toc_align', 'toc_both'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['win32ui', 'win32uiole', 'dde', 'pywin.framework', 'pywin.dialogs', 'yaml', 'tkinter', '_tkinter', 'ssl', '_ssl', 'PIL.ImageTk', 'PIL.ImageQt'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='hwp_worker',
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
    name='hwp_worker',
)
