# -*- coding: utf-8 -*-
"""PDF 변환 — 한글 문서(.hwp/.hwpx)를 Adobe PDF 프린터로 인쇄해 같은 폴더에 PDF를 만듭니다.

KS-AutoCover의 topdf.py(완성 표지 → PDF, 2026-11-30 ~ 12-02 한글 2010 + Acrobat X 실측)를 옮겨 왔습니다.
사람이 손으로 하던 순서 그대로입니다:
  1. 숨긴 한글(우리 인스턴스 — 사용자가 연 한글은 건드리지 않음)로 문서를 엽니다.
  2. 문서 첫 구역의 용지 크기로 Windows 용지(FORM) 하나를 맞춥니다(처음엔 추가, 이후엔 크기만 바꿈 —
     용지 목록이 늘지 않음). HPrint의 PrinterPaperSize = 그 용지 번호, PrinterPaperWidth/Length = 같은
     용지(짧은 변 × 긴 변) — 0으로 두면 한글이 모든 쪽을 가로로 찍어 A4 세로 문서가 잘렸다(실측).
  3. Adobe PDF로 인쇄합니다. PDF 경로는 미리 Acrobat의 PrinterJobControl 레지스트리에 넣어 저장 창이
     뜨지 않게 합니다 — 하위 키 `<인쇄 프로그램>:<사용자>`(PDFMaker 방식: OutFile, ViewPrintOutput=0,
     AddDocInfo=1, JobOptions=프린터 기본 설정이 가리키는 .joboptions)와 문서화된 값(프로그램 전체 경로).
     32비트 한글의 인쇄는 splwow64.exe를 거치므로 그 이름으로도 넣습니다.
  4. 같은 이름 PDF는 덮어쓰지 않고 `이름 (1).pdf`, `이름 (2).pdf` …
여러 파일은 한글을 최대 WORKERS개(2022는 하나 — WORKERS_BY_MAJOR) 띄워 함께 열되 **인쇄는 한 번에 하나**(겹치면 30개에 1개꼴로 PostScript가
깨져 PDF가 안 나왔다). 파일당 제한 시간은 없고, STALL_TIMEOUT 동안 **아무 진척이 없을 때만** 멈춘 것으로
봅니다(한글·드라이버·Distiller의 CPU/IO, 인쇄 작업의 쪽 수). 한글의 '인쇄 중입니다.' 창은 숨깁니다(_Hider).

여기서 더한 것:
  * **한글 버전 선택**(2010 기본 · 2007 · 2022) — 버전마다 줄 배치·글꼴 처리가 달라 결과 PDF가 다르므로
    사용자가 고릅니다. COM에 등록된 버전이면 Dispatch, 아니면 그 버전의 Hwp.exe를 '-Automation'으로
    직접 띄워 ROT로 붙습니다(합본기 hwp_merge._attach_newer — 형식 라이브러리 잠깐 덮어쓰기 포함).
  * **트루타입 글꼴 다운로드 옵션**(자동 / 윤곽선) — Adobe PDF 문서 속성 → 용지/품질 → 고급 → 문서
    옵션 → 포스트스크립트 옵션의 그 항목. 결과 글자 굵기 등이 달라지는 중요한 옵션입니다. 한글은 인쇄할
    때 프린터의 **사용자 기본 설정**(DEVMODE, 사용자·프린터별, 관리자 권한 불필요)에서 시작하므로, 변환하는
    동안만 그 설정을 바꾸고 끝나면 원래 바이트 그대로 되돌립니다(FontMode). 바꾸는 방법은 드라이버 자신의
    PrintTicket 변환(psk:PageTrueTypeFontMode) — 실측(Adobe PDF Converter): '자동'은 DEVMODE가 바이트
    단위로 그대로, '윤곽선'은 드라이버 영역 1바이트만 바뀐다(경성인쇄용 등 다른 설정은 그대로).
    되돌리지 못하고 끝난 경우(강제 종료 등)를 위해 바꾸기 전 값을 파일로 남겨 두고, 다음 변환이 시작할 때
    설정이 우리가 바꾼 그대로면 되돌립니다.
  * 진행은 NDJSON 이벤트로, 취소는 작업 폴더의 취소 표시 파일로 받습니다 — 강제 종료하면 레지스트리 항목과
    인쇄 기본 설정을 되돌릴 기회가 없습니다(서버는 한참 기다린 뒤에만 강제 종료).

명령:
  hwp_worker.exe --pdf-info <job.json>   {}                                         → pdfInfo
  hwp_worker.exe --pdf      <job.json>   {"files", "version", "font", "cancelFile"} → engine/fontMode/file/done
  hwp_worker.exe --pdf-cleanup <job.json> {"files"}  강제 종료 뒤 정리(트루타입 옵션 되돌림 + 남은 경로 항목) → cleanup
"""

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import sys
import threading
import time
import winreg
from collections import deque

from hwp_merge import (_attach_newer, created_pid, _exe_major, _installed_hangul_exes, _registered_hangul_exe,
                       inspect_file)
from hwp_pageapi import SECURITY_MODULE_NAME, _install_dir, ensure_security_module

PRINTER = "Adobe PDF"
FORM = "KS-Works-Utility PDF"           # 이 프로그램이 쓰는 사용자 정의 용지 하나
EXTENSIONS = (".hwp", ".hwpx")
WORKERS = 3                             # 숨긴 한글 인스턴스 최대 수
# 버전별 최대 수. 2022는 여럿을 함께 띄우면 인쇄 호출이 들쭉날쭉 멈춘다(2026-12-09 실측, 표지 1쪽 6장:
# 하나면 장당 1.2~3.6초·합계 20초, 셋이면 한 장이 12~70초 걸려 합계 31~87초 — 굴림/바탕 문서에서도,
# TrueType 윤곽선 모드에서도 같음). 2007·2010은 셋이어도 장당 1~1.7초로 고르다.
WORKERS_BY_MAJOR = {12: 1}
RETRIES = 1                             # Distiller가 거부한 작업을 다시 인쇄하는 횟수

# 고를 수 있는 한글 (id → 실행 파일 주 버전). 순서 = 화면 순서.
VERSIONS = (("2010", 8), ("2007", 7), ("2022", 12))

# 멈춤 = STALL_TIMEOUT 동안 진척이 전혀 없음(파일당 제한 시간이 아님 — 그림 많은 문서는 몇 분씩 인쇄한다).
STALL_TIMEOUT = 60                      # 초
STALL_CPU = 0.2                         # 일한 것으로 치는 CPU 초
STALL_IO = 256 * 1024                   # 일한 것으로 치는 읽기·쓰기 바이트
STALL_POLL = 1.0
LAUNCH_TIMEOUT = 60                     # 한글 띄우기(파일과 무관)
CANCEL_GRACE = 15                       # 취소: 인쇄 중인 것은 이만큼 기다려 줌
POLL = 0.1
PDF_POLL = 0.3
TAKE_GRACE = 3                          # 인쇄 뒤 Acrobat이 경로를 가져갈 때까지

JOB_KEY = r"Software\Adobe\Acrobat Distiller\PrinterJobControl"
SETTINGS_KEY = r"Software\Adobe\Acrobat Distiller\AdobePDFSettings"

HANGUL_PROGRESS = "인쇄 중"             # 한글의 '인쇄 중입니다.' (HNC_DIALOG)
# forceopen: 읽기 전용 질문 없음 · versionwarning:false: '상위 버전에서 작성한 문서입니다' 창 없음
OPEN_ARG = "forceopen:true;versionwarning:false"
MB_OK_IDOK = 0x1                        # SetMessageBoxMode: 확인만 있는 창은 스스로 확인
ADOBE_PROGRESS = ("Adobe PDF 작성 중", "Creating Adobe PDF")

UM_PER_UNIT = 25400 / 7200              # HWPUNIT(1/7200 inch) → 마이크로미터

# 트루타입 글꼴 다운로드 옵션 (화면 id → PrintTicket 옵션)
FONT_OPTIONS = {"auto": "psk:Automatic", "outline": "psk:DownloadAsOutlineFont"}
FONT_LABELS = {"psk:Automatic": "자동", "psk:DownloadAsOutlineFont": "윤곽선",
               "psk:DownloadAsRasterFont": "비트맵", "psk:DownloadAsNativeTrueTypeFont": "원시 트루타입"}
TT_FEATURE = "psk:PageTrueTypeFontMode"
DEVMODE_BACKUP = "adobe-pdf-devmode.json"

_out_lock = threading.Lock()


def emit(event: str, **fields):
    line = json.dumps({"event": event, **fields}, ensure_ascii=False).encode("utf-8") + b"\n"
    with _out_lock:
        sys.stdout.buffer.write(line)
        sys.stdout.buffer.flush()


class PdfError(Exception):
    """사용자에게 그대로 보이는 실패 이유 — 짧게."""


class Result:
    def __init__(self, index: int, src: str):
        self.index = index
        self.src = src
        self.out = None             # 다 만들어진 PDF
        self.error = ""
        self.target = None          # 고른 PDF 이름
        self.printed = None         # 한글이 인쇄를 마친 때(monotonic)
        self.claimed = 0.0          # 인쇄를 시작한 때(벽시계 — Distiller .log 비교용)
        self.tries = 0

    @property
    def done(self) -> bool:
        return self.out is not None or bool(self.error)


def pdf_path(src: str, taken: set) -> str:
    """src 옆의 PDF 이름: `이름.pdf`, 있으면(또는 같은 묶음의 다른 파일이 골랐으면) `이름 (1).pdf` …"""
    base = os.path.splitext(src)[0]
    path, n = base + ".pdf", 0
    while os.path.exists(path) or os.path.normcase(path) in taken:
        n += 1
        path = f"{base} ({n}).pdf"
    taken.add(os.path.normcase(path))
    return path


def form_size_um(width_units: int, height_units: int):
    """이 쪽 크기(HWPUNIT)에 맞는 용지: 짧은 변 × 긴 변, 마이크로미터, 0.1mm 단위."""
    a, b = sorted((width_units, height_units))
    return (round(a * UM_PER_UNIT / 100) * 100, round(b * UM_PER_UNIT / 100) * 100)


def pdf_finished(path: str) -> bool:
    """Adobe가 다 썼다: %%EOF로 끝난다."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size < 64:
                return False
            f.seek(max(0, size - 1024))
            return b"%%EOF" in f.read()
    except OSError:
        return False


def distiller_failed(pdf: str, since: float) -> bool:
    """Distiller가 거부했다: 옆에 `이름.log`가 'No PDF file produced'로 남음(since 이전 log는 남의 것)."""
    log = os.path.splitext(pdf)[0] + ".log"
    try:
        if os.stat(log).st_mtime < since - 2:
            return False
        with open(log, "rb") as f:
            return b"No PDF file produced" in f.read(64 * 1024)
    except OSError:
        return False


# ─────────────────────────────────────────
# 한글 버전
# ─────────────────────────────────────────

def hangul_versions() -> list:
    """고를 수 있는 한글마다 설치 여부·실행 파일·COM 등록 여부."""
    registered = _registered_hangul_exe()
    reg_major = _exe_major(registered)
    found = {}
    for exe in sorted(_installed_hangul_exes()):
        found.setdefault(_exe_major(exe), exe)
    if reg_major:
        found[reg_major] = registered
    return [{"id": vid, "major": major, "installed": major in found, "exe": found.get(major, ""),
             "registered": bool(reg_major) and major == reg_major}
            for vid, major in VERSIONS]


# ─────────────────────────────────────────
# 프린터 · 용지
# ─────────────────────────────────────────

def has_printer() -> bool:
    import win32print
    try:
        names = [p["pPrinterName"] for p in win32print.EnumPrinters(
            win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS, None, 4)]
    except Exception:
        return False
    return PRINTER in names


def _set_form(width_um: int, height_um: int) -> int:
    """FORM을 이 크기로(처음엔 추가) 하고 HPrint PrinterPaperSize에 넣을 번호를 돌려줍니다.
    인쇄 차례(claim_job)를 쥔 동안에만 부르므로 다른 인쇄가 이 용지를 쓰고 있지 않습니다."""
    import win32print
    form = {"Flags": 0, "Name": FORM, "Size": {"cx": width_um, "cy": height_um},
            "ImageableArea": {"left": 0, "top": 0, "right": width_um, "bottom": height_um}}
    h = win32print.OpenPrinter(PRINTER)
    try:
        names = [f["Name"] for f in win32print.EnumForms(h)]
        if FORM in names:
            win32print.SetForm(h, FORM, form)
        else:
            win32print.AddForm(h, form)
        names = [f["Name"] for f in win32print.EnumForms(h)]
    finally:
        win32print.ClosePrinter(h)
    return names.index(FORM) + 1


# ─────────────────────────────────────────
# PDF 설정(.joboptions — 경성인쇄용 등)
# ─────────────────────────────────────────

def _settings_files() -> dict:
    """이름 → .joboptions. 사용자 것(%APPDATA%\\Adobe\\Adobe PDF\\Settings)이 공용보다 먼저."""
    from pathlib import Path
    dirs = [Path(os.environ.get("APPDATA") or Path.home()) / "Adobe" / "Adobe PDF" / "Settings"]
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SETTINGS_KEY) as k:
            shared, _ = winreg.QueryValueEx(k, "")
            if shared:
                dirs.append(Path(shared))
    except OSError:
        pass
    dirs.append(Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "Adobe" / "Adobe PDF" / "Settings")
    files = {}
    for d in dirs:
        try:
            for f in d.iterdir():
                if f.suffix.lower() == ".joboptions":
                    files.setdefault(f.stem, str(f))
        except OSError:
            pass
    return files


def settings_name(driver_data: bytes, names):
    """DEVMODE 드라이버 영역이 가리키는 설정 이름: NUL로 끝나는 온전한 UTF-16 문자열 중 가장 앞의 것."""
    best = None
    for name in names:
        pattern = (name + "\0").encode("utf-16-le")
        i = driver_data.find(pattern)
        while i >= 0:
            if i % 2 == 0 and (i == 0 or int.from_bytes(driver_data[i - 2:i], "little") < 0x20):
                if best is None or i < best[0]:
                    best = (i, name)
                break
            i = driver_data.find(pattern, i + 1)
    return best[1] if best else None


def pdf_settings():
    """손으로 인쇄할 때 쓰이는 .joboptions — Adobe PDF 프린터 기본 설정(사용자 → 프린터)이 가리키는 것.
    PDFMaker 항목을 쓰면 Distiller가 이것을 무시하고 자기 기본값(Standard: PDF 1.5, 그림 150ppi)을
    쓰므로 JobOptions로 직접 알려 준다(KS-AutoCover 2026-12-02)."""
    import win32print
    files = _settings_files()
    if not files:
        return None
    try:
        h = win32print.OpenPrinter(PRINTER)
    except Exception:
        return None
    try:
        for level in (9, 8):
            try:
                dm = win32print.GetPrinter(h, level)["pDevMode"]
            except Exception:
                dm = None
            if dm is not None:
                name = settings_name(bytes(dm.DriverData), files)
                return files[name] if name else None
    finally:
        win32print.ClosePrinter(h)
    return None


# ─────────────────────────────────────────
# 트루타입 글꼴 다운로드 옵션 (사용자 인쇄 기본 설정)
# ─────────────────────────────────────────

_winspool = ctypes.WinDLL("winspool.drv")
_winspool.OpenPrinterW.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.HANDLE), ctypes.c_void_p]
_winspool.GetPrinterW.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]
_winspool.SetPrinterW.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD]
_winspool.ClosePrinter.argtypes = [wt.HANDLE]
_HRESULT = ctypes.c_long


class _Printer:
    def __init__(self):
        self.h = wt.HANDLE()
        if not _winspool.OpenPrinterW(PRINTER, ctypes.byref(self.h), None):
            raise OSError("Adobe PDF 프린터를 열 수 없습니다")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        _winspool.ClosePrinter(self.h)
        return False

    def devmode(self, level: int):
        """PRINTER_INFO_8/9의 DEVMODE 원본 바이트(없으면 None). 9 = 사용자 기본, 8 = 프린터 기본."""
        need = wt.DWORD()
        _winspool.GetPrinterW(self.h, level, None, 0, ctypes.byref(need))
        if not need.value:
            return None
        buf = ctypes.create_string_buffer(need.value)
        if not _winspool.GetPrinterW(self.h, level, buf, need, ctypes.byref(need)):
            return None
        p = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        if not p:
            return None
        size = ctypes.c_ushort.from_address(p + 68).value          # dmSize
        extra = ctypes.c_ushort.from_address(p + 70).value         # dmDriverExtra
        return ctypes.string_at(p, size + extra)

    def set_user_devmode(self, data) -> bool:
        """사용자 기본 설정(PRINTER_INFO_9)을 이 DEVMODE로. None이면 사용자 기본을 지움(프린터 기본으로)."""
        buf = ctypes.create_string_buffer(data, len(data)) if data else None
        info = ctypes.c_void_p(ctypes.addressof(buf) if buf is not None else None)   # PRINTER_INFO_9
        return bool(_winspool.SetPrinterW(self.h, 9, ctypes.byref(info), 0))


class _Stream:
    """CreateStreamOnHGlobal로 만든 IStream(vtable을 ctypes로 직접 부름)."""

    def __init__(self):
        self.p = ctypes.c_void_p()
        hr = ctypes.windll.ole32.CreateStreamOnHGlobal(None, True, ctypes.byref(self.p))
        if hr != 0:
            raise OSError(f"CreateStreamOnHGlobal {hr & 0xFFFFFFFF:#x}")

    def _fn(self, index, restype, *argtypes):
        vtbl = ctypes.cast(self.p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])

    def write(self, data: bytes):
        n = wt.ULONG()
        hr = self._fn(4, _HRESULT, ctypes.c_char_p, wt.ULONG, ctypes.POINTER(wt.ULONG))(
            self.p, data, len(data), ctypes.byref(n))
        if hr != 0:
            raise OSError("IStream.Write")

    def seek(self, pos: int, origin: int = 0) -> int:
        new = ctypes.c_ulonglong()
        hr = self._fn(5, _HRESULT, ctypes.c_longlong, wt.DWORD, ctypes.POINTER(ctypes.c_ulonglong))(
            self.p, pos, origin, ctypes.byref(new))
        if hr != 0:
            raise OSError("IStream.Seek")
        return new.value

    def read_all(self) -> bytes:
        size = self.seek(0, 2)
        self.seek(0)
        buf = ctypes.create_string_buffer(max(size, 1))
        n = wt.ULONG()
        hr = self._fn(3, _HRESULT, ctypes.c_void_p, wt.ULONG, ctypes.POINTER(wt.ULONG))(
            self.p, buf, size, ctypes.byref(n))
        if hr != 0:
            raise OSError("IStream.Read")
        return buf.raw[:n.value]

    def release(self):
        if self.p:
            self._fn(2, wt.ULONG)(self.p)
            self.p = ctypes.c_void_p()


class _TicketProvider:
    """드라이버의 PrintTicket 변환기(prntvpt.dll). DEVMODE ↔ PrintTicket XML."""

    def __init__(self):
        self.dll = ctypes.WinDLL("prntvpt.dll")
        self.h = wt.HANDLE()
        hr = self.dll.PTOpenProvider(ctypes.c_wchar_p(PRINTER), 1, ctypes.byref(self.h))
        if hr != 0:
            raise OSError(f"PTOpenProvider {hr & 0xFFFFFFFF:#x}")

    def close(self):
        if self.h:
            self.dll.PTCloseProvider(self.h)
            self.h = wt.HANDLE()

    def ticket(self, devmode: bytes) -> str:
        s = _Stream()
        try:
            buf = ctypes.create_string_buffer(devmode, len(devmode))
            hr = self.dll.PTConvertDevModeToPrintTicket(self.h, len(devmode), buf, 2, s.p)   # kPTJobScope
            if hr != 0:
                raise OSError(f"PTConvertDevModeToPrintTicket {hr & 0xFFFFFFFF:#x}")
            return s.read_all().decode("utf-8")
        finally:
            s.release()

    def devmode(self, ticket: str) -> bytes:
        s = _Stream()
        try:
            s.write(ticket.encode("utf-8"))
            s.seek(0)
            cb, pdm, err = wt.ULONG(), ctypes.c_void_p(), ctypes.c_void_p()
            # kUserDefaultDevmode(0): 사용자 기본 위에 PrintTicket을 얹는다
            hr = self.dll.PTConvertPrintTicketToDevMode(self.h, s.p, 0, 2, ctypes.byref(cb),
                                                        ctypes.byref(pdm), ctypes.byref(err))
            if hr != 0:
                message = ctypes.wstring_at(err.value) if err.value else ""
                if err.value:
                    ctypes.windll.oleaut32.SysFreeString(err)
                raise OSError(f"PTConvertPrintTicketToDevMode {hr & 0xFFFFFFFF:#x} {message}".strip())
            try:
                return ctypes.string_at(pdm, cb.value)
            finally:
                self.dll.PTReleaseMemory(pdm)
        finally:
            s.release()


_TT_OPTION = re.compile(r'(<psf:Feature name="' + re.escape(TT_FEATURE) + r'">\s*<psf:Option name=")([^"]+)(")')


def tt_option(ticket: str):
    m = _TT_OPTION.search(ticket)
    return m.group(2) if m else None


class FontMode:
    """with 블록 동안 Adobe PDF 사용자 기본 설정의 트루타입 글꼴 다운로드 옵션을 바꾸고, 끝나면 원래
    DEVMODE 바이트로 되돌립니다.

    ok=False면 원하는 값을 넣지 못했고 지금 설정도 다르다 — 변환하지 않는다(message에 이유)."""

    def __init__(self, font: str):
        self.want = FONT_OPTIONS.get(font, FONT_OPTIONS["auto"])
        self.ok = False
        self.changed = False
        self.before = None          # 원래 옵션(PrintTicket 이름)
        self.message = ""
        self.original = None        # 원래 사용자 DEVMODE(없으면 None)
        self.applied = None
        self.restore_failed = False

    @staticmethod
    def _backup_path() -> str:
        return os.path.join(_install_dir(), DEVMODE_BACKUP)

    @staticmethod
    def recover():
        """지난번에 되돌리지 못하고 끝났다면, 설정이 그때 우리가 바꾼 그대로일 때만 되돌린다."""
        path = FontMode._backup_path()
        if not os.path.isfile(path):
            return
        try:
            with open(path, encoding="utf-8") as fp:
                saved = json.load(fp)
            original = base64.b64decode(saved["original"]) if saved.get("original") else None
            applied = base64.b64decode(saved["applied"])
            with _Printer() as pr:
                if pr.devmode(9) == applied:
                    pr.set_user_devmode(original)
            os.remove(path)
        except Exception:
            pass

    def __enter__(self):
        FontMode.recover()
        provider = None
        try:
            with _Printer() as pr:
                self.original = pr.devmode(9)
                base = self.original or pr.devmode(8)
                if base is None:
                    raise OSError("프린터 설정을 읽을 수 없습니다")
                provider = _TicketProvider()
                ticket = provider.ticket(base)
                self.before = tt_option(ticket)
                if self.before is None:
                    raise OSError("이 프린터 드라이버에 트루타입 글꼴 다운로드 옵션이 없습니다")
                if self.before == self.want:
                    self.ok = True
                    return self
                new = provider.devmode(_TT_OPTION.sub(lambda m: m.group(1) + self.want + m.group(3), ticket, 1))
                if tt_option(provider.ticket(new)) != self.want:
                    raise OSError("드라이버가 옵션을 받아들이지 않았습니다")
                os.makedirs(_install_dir(), exist_ok=True)
                with open(self._backup_path(), "w", encoding="utf-8") as fp:
                    json.dump({"original": base64.b64encode(self.original).decode() if self.original else None,
                               "applied": base64.b64encode(new).decode()}, fp)
                if not pr.set_user_devmode(new):
                    raise OSError("인쇄 기본 설정을 바꿀 수 없습니다")
                self.applied = new
                self.changed = self.ok = True
        except Exception as e:
            self.message = str(e) or type(e).__name__
            self._remove_backup()
        finally:
            if provider is not None:
                provider.close()
        return self

    def _remove_backup(self):
        try:
            os.remove(self._backup_path())
        except OSError:
            pass

    def __exit__(self, *exc):
        if self.changed:
            try:
                with _Printer() as pr:
                    if pr.set_user_devmode(self.original) or self.original is None:
                        self._remove_backup()
                    else:
                        self.restore_failed = True
            except Exception:
                self.restore_failed = True
        return False


# ─────────────────────────────────────────
# Acrobat이 PDF 경로를 찾는 곳
# ─────────────────────────────────────────

def _user_name() -> str:
    try:
        return os.getlogin()
    except OSError:
        return os.environ.get("USERNAME", "")


def job_names(hwp_exe, user: str):
    """Acrobat이 PDF 경로를 찾는 하위 키(`<프로그램>:<사용자>`)와 값(프로그램 전체 경로).
    프로그램 = 인쇄하는 쪽: 32비트 한글은 splwow64.exe, 64비트 한글은 Hwp.exe 자신."""
    programs = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "splwow64.exe")]
    if hwp_exe:
        programs.append(hwp_exe)
    return [f"{os.path.basename(p)}:{user}" for p in programs], programs


def _set_job(names, out: str, settings=None):
    keys, values = names
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, JOB_KEY) as k:
        for n in keys:
            with winreg.CreateKey(k, n) as s:
                winreg.SetValueEx(s, "OutFile", 0, winreg.REG_SZ, out)
                winreg.SetValueEx(s, "ViewPrintOutput", 0, winreg.REG_DWORD, 0)
                winreg.SetValueEx(s, "AddDocInfo", 0, winreg.REG_DWORD, 1)
                if settings:
                    winreg.SetValueEx(s, "JobOptions", 0, winreg.REG_SZ, settings)
        for n in values:
            winreg.SetValueEx(k, n, 0, winreg.REG_SZ, out)


def _job_taken(names) -> bool:
    """Acrobat이 경로를 가져갔다: 항목 하나가 사라졌다."""
    keys, values = names
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, JOB_KEY) as k:
            for n in keys:
                try:
                    with winreg.OpenKey(k, n) as s:
                        winreg.QueryValueEx(s, "OutFile")
                except OSError:
                    return True
            for n in values:
                try:
                    winreg.QueryValueEx(k, n)
                except OSError:
                    return True
    except OSError:
        return True
    return False


def _clear_job(names):
    """Acrobat이 쓰지 않은 항목을 지운다 — 남겨 두면 사용자의 다음 인쇄가 이 PDF로 간다."""
    keys, values = names
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, JOB_KEY, 0,
                            winreg.KEY_SET_VALUE | winreg.KEY_ENUMERATE_SUB_KEYS) as k:
            for n in keys:
                try:
                    winreg.DeleteKey(k, n)
                except OSError:
                    pass
            for n in values:
                try:
                    winreg.DeleteValue(k, n)
                except OSError:
                    pass
    except OSError:
        pass


# ─────────────────────────────────────────
# 프로세스 (우리 한글만 종료)
# ─────────────────────────────────────────

def _processes() -> dict:
    """{PID: (실행 파일 이름 소문자, 부모 PID)}"""
    class ENTRY(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)), ("th32ModuleID", wt.DWORD),
                    ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    out = {}
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == wt.HANDLE(-1).value:
        return out
    try:
        e = ENTRY()
        e.dwSize = ctypes.sizeof(ENTRY)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[int(e.th32ProcessID)] = (e.szExeFile.lower(), int(e.th32ParentProcessID))
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def _pids(exe: str) -> set:
    return {pid for pid, (name, _p) in _processes().items() if name == exe}


def _process_path(pid: int):
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = wt.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
    finally:
        k32.CloseHandle(h)
    return None


def _kill(pid: int):
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = wt.HANDLE
    h = k32.OpenProcess(0x0001, False, pid)
    if h:
        k32.TerminateProcess(h, 0)
        k32.CloseHandle(h)


class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in
                ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]


def _work(pids) -> dict:
    """프로세스마다 지금까지 쓴 CPU 초와 읽고 쓴 바이트."""
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = wt.HANDLE
    out = {}
    for pid in pids:
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            continue
        try:
            c, e, kt, ut = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
            io = _IoCounters()
            if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
                continue
            k32.GetProcessIoCounters(h, ctypes.byref(io))
            ticks = (kt.dwHighDateTime << 32 | kt.dwLowDateTime) + (ut.dwHighDateTime << 32 | ut.dwLowDateTime)
            out[pid] = (ticks / 1e7, io.ReadBytes + io.WriteBytes)
        finally:
            k32.CloseHandle(h)
    return out


def worked(before: dict, now: dict) -> bool:
    for pid, (cpu, io) in now.items():
        if pid not in before:
            return True
        cpu0, io0 = before[pid]
        if cpu - cpu0 >= STALL_CPU or io - io0 >= STALL_IO:
            return True
    return False


def _delete_jobs(ids):
    """종료시킨 한글이 반쯤 보낸 인쇄 작업을 Adobe PDF 대기열에서 지운다."""
    import win32print
    try:
        h = win32print.OpenPrinter(PRINTER)
        try:
            for j in ids:
                try:
                    win32print.SetJob(h, j, 0, None, win32print.JOB_CONTROL_DELETE)
                except Exception:
                    pass
        finally:
            win32print.ClosePrinter(h)
    except Exception:
        pass


def _jobs() -> dict:
    """Adobe PDF 인쇄 작업: id → 지금까지 보낸 쪽 수."""
    import win32print
    try:
        h = win32print.OpenPrinter(PRINTER)
        try:
            return {j["JobId"]: j["TotalPages"] for j in win32print.EnumJobs(h, 0, 999, 1)}
        finally:
            win32print.ClosePrinter(h)
    except Exception:
        return {}


# ─────────────────────────────────────────
# 진행 창 숨기기
# ─────────────────────────────────────────

_WINEVENTPROC = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW, EVENT_OBJECT_NAMECHANGE = 0x8000, 0x8002, 0x800C
EVENT_OBJECT_DESTROY = 0x8001


def _user32():
    u = ctypes.WinDLL("user32")
    u.SetWinEventHook.restype = wt.HANDLE
    u.SetWinEventHook.argtypes = [wt.DWORD, wt.DWORD, wt.HMODULE, _WINEVENTPROC, wt.DWORD, wt.DWORD, wt.DWORD]
    u.UnhookWinEvent.argtypes = [wt.HANDLE]
    u.GetAncestor.restype = wt.HWND
    u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    u.InternalGetWindowText.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.GetWindowLongW.restype = wt.LONG
    u.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    u.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, wt.LONG]
    u.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.DWORD, wt.BYTE, wt.DWORD]
    u.ShowWindowAsync.argtypes = [wt.HWND, ctypes.c_int]
    u.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    u.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
    u.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    return u


class _Hider(threading.Thread):
    """묶음이 도는 동안 사용자 눈에 스쳐 지나갈 창을 감춘다(KS-AutoCover 2026-12-02 실측):
    우리 한글의 '인쇄 중입니다.' 창, 띄우는 동안 잠깐 뜨는 우리 한글의 본 창(launching 동안 새로 뜬
    Hwp.exe 중 이 일꾼이나 svchost(COM)가 띄운 것만 투명하게 — 사용자가 그사이 연 한글은 explorer 등이
    띄우므로 건드리지 않고, 혹시 걸려도 settle이 돌려줌), Adobe의 'Adobe PDF 작성 중'. 다른 프로그램 창의
    스타일을 바꾸는 일은 그 프로그램을 기다리므로 따로 스레드에서 한다."""

    def __init__(self, batch):
        super().__init__(daemon=True)
        self.batch = batch
        self.tid = 0
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self.faded = {}
        self.is_hwp = {}

    def run(self):
        u = self.u = _user32()
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self.callback = _WINEVENTPROC(self._event)
        flags = 0x0000 | 0x0002                                  # WINEVENT_OUTOFCONTEXT | SKIPOWNPROCESS
        hooks = [u.SetWinEventHook(EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW, None, self.callback, 0, 0, flags),
                 u.SetWinEventHook(EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_NAMECHANGE, None, self.callback, 0, 0, flags)]
        self.ready.set()
        try:
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        finally:
            for h in hooks:
                if h:
                    u.UnhookWinEvent(h)

    def _event(self, _hook, event, hwnd, id_object, id_child, _thread, _time):
        try:
            if event == EVENT_OBJECT_DESTROY or id_object != 0 or id_child != 0 or not hwnd:
                return
            u = self.u
            if u.GetAncestor(hwnd, 2) != hwnd:
                return
            pid = wt.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pid = pid.value
            launching = self.batch.launching
            if launching is not None and pid not in launching and self._launched_by_us(pid):
                self._fade(hwnd, pid)
                return
            buf = ctypes.create_unicode_buffer(128)
            u.InternalGetWindowText(hwnd, buf, 128)
            title = buf.value
            if title.startswith(ADOBE_PROGRESS) or (
                    title.startswith(HANGUL_PROGRESS) and pid in self.batch.pids):
                self._fade(hwnd, pid)
                if event == EVENT_OBJECT_SHOW:
                    u.ShowWindowAsync(hwnd, 0)
        except Exception:
            pass

    def _launched_by_us(self, pid: int) -> bool:
        """새 Hwp.exe가 우리가 띄운 것일 수 있는가 — 부모가 이 일꾼(-Automation 직접 실행)이나
        svchost.exe(COM이 띄운 등록 한글)."""
        if pid not in self.is_hwp:
            procs = _processes()
            name, parent = procs.get(pid, ("", 0))
            self.is_hwp[pid] = name == "hwp.exe" and (
                parent == os.getpid() or procs.get(parent, ("", 0))[0] == "svchost.exe")
        return self.is_hwp[pid]

    def _fade(self, hwnd: int, pid: int):
        with self.lock:
            if hwnd in self.faded:
                return
            ex = self.u.GetWindowLongW(hwnd, -20)
            self.faded[hwnd] = (pid, ex)
        threading.Thread(target=self._fade_now, args=(hwnd, ex), daemon=True).start()

    def _fade_now(self, hwnd: int, ex: int):
        try:
            if not ex & 0x00080000:
                self.u.SetWindowLongW(hwnd, -20, ex | 0x00080000 | 0x00000020)
            self.u.SetLayeredWindowAttributes(hwnd, 0, 0, 0x2)
            with self.lock:
                given_back = hwnd not in self.faded
            if given_back:
                self._restore(hwnd, ex)
        except Exception:
            pass

    def _restore(self, hwnd: int, ex: int):
        if not ex & 0x00080000:
            self.u.SetWindowLongW(hwnd, -20, ex)
        else:
            self.u.SetLayeredWindowAttributes(hwnd, 0, 255, 0x2)

    def settle(self, ours):
        with self.lock:
            back = [(h, ex) for h, (pid, ex) in self.faded.items() if pid != ours and pid not in self.batch.pids]
            for h, _ex in back:
                del self.faded[h]
        for h, ex in back:
            self._restore(h, ex)

    def stop(self):
        if self.tid:
            self.u.PostThreadMessageW(self.tid, 0x0012, 0, 0)    # WM_QUIT
        self.join(2)


# ─────────────────────────────────────────
# 변환
# ─────────────────────────────────────────

class _Abandoned(Exception):
    """감시가 이 일꾼을 포기했다(한글을 종료함)."""


class _Worker:
    """숨긴 한글 하나 — 묶음의 파일을 하나씩 가져가 변환."""

    def __init__(self, batch):
        self.batch = batch
        self.busy = False
        self.launching = False
        self.since = 0.0
        self.sample = None
        self.jobs_before = set()
        self.pid = None
        self.current = None
        self.abandoned = False
        self.names = job_names(None, batch.user)
        self.thread = threading.Thread(target=self.run, daemon=True)

    def _busy(self, launching: bool = False):
        self.launching = launching
        self.since = time.monotonic()
        self.sample = None
        self.busy = True

    def _idle(self):
        self.busy = False

    def run(self):
        import pythoncom
        pythoncom.CoInitialize()
        hwp = None
        try:
            while True:
                r = self.batch.take(self)
                if r is None:
                    break
                try:
                    if hwp is None:
                        hwp = self._launch()
                    self._convert(hwp, r)
                except PdfError as e:
                    self.batch.failed(self, r, str(e))
                    hwp = self._tidy(hwp)
                except _Abandoned:
                    raise
                except Exception as e:
                    if self.abandoned:
                        raise _Abandoned
                    self.batch.failed(self, r, f"한글 오류 — {type(e).__name__}")
                    hwp = self._close(hwp)
                finally:
                    self._idle()
        except _Abandoned:
            pass
        finally:
            if self.abandoned:
                if self.pid:
                    _kill(self.pid)
            else:
                self._close(hwp)
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    def _launch(self):
        import win32com.client.dynamic
        b = self.batch
        engine = b.engine
        name = f"한글 {engine['id']}"
        if not b.launch_lock.acquire(timeout=LAUNCH_TIMEOUT):
            raise PdfError(f"{name}을(를) 실행할 수 없습니다")
        try:
            self._busy(launching=True)
            before = _pids("hwp.exe")
            b.launching = frozenset(before)
            try:
                if engine["registered"]:
                    hwp = win32com.client.dynamic.Dispatch("HWPFrame.HwpObject")
                    self.pid = created_pid(hwp, _pids("hwp.exe") - before)
                else:
                    # 등록되지 않은 버전: 그 Hwp.exe를 직접 띄워 ROT로 붙는다(형식 라이브러리 잠깐 덮어쓰기 포함)
                    hwp, proc = _attach_newer(engine["exe"], LAUNCH_TIMEOUT)
                    self.pid = proc.pid
            except Exception:
                raise PdfError(f"{name}을(를) 실행할 수 없습니다")
            if self.pid:
                b.pids.add(self.pid)
                emit("hwpPid", pid=self.pid, exe=_process_path(self.pid) or "")
            try:
                hwp.XHwpWindows.Item(0).Visible = False
            except Exception:
                pass
        finally:
            b.launching = None
            if b.hider is not None:
                b.hider.settle(self.pid)
            b.launch_lock.release()
        self.names = job_names(_process_path(self.pid) if self.pid else None, b.user)
        try:
            hwp.RegisterModule("FilePathCheckDLL", SECURITY_MODULE_NAME)
        except Exception:
            pass
        try:
            hwp.SetMessageBoxMode(MB_OK_IDOK)
        except Exception:
            pass
        return hwp

    def _convert(self, hwp, r: Result):
        self._busy()
        if not hwp.Open(r.src, "", OPEN_ARG):
            raise PdfError("한글이 파일을 열지 못했습니다")

        act = hwp.CreateAction("PageSetup")
        ps = act.CreateSet()
        act.GetDefault(ps)
        page = ps.Item("PageDef")
        page_w, page_h = int(page.Item("PaperWidth")), int(page.Item("PaperHeight"))

        pr = hwp.HParameterSet.HPrint
        hwp.HAction.GetDefault("Print", pr.HSet)
        pr.PrinterName = PRINTER
        pr.PrinterPaperWidth, pr.PrinterPaperLength = sorted((page_w, page_h))
        pr.Range = 0
        pr.NumCopy = 1
        pr.PrintToFile = 0

        self._idle()
        self.batch.claim_job(self, r)
        try:
            self._busy()
            pr.PrinterPaperSize = _set_form(*form_size_um(page_w, page_h))
            ok = hwp.HAction.Execute("Print", pr.HSet)
        finally:
            self._idle()
            taken = self.batch.end_job(self)
        if not ok:
            raise PdfError("한글에서 인쇄하지 못했습니다")
        if not taken:
            raise PdfError("Adobe PDF가 인쇄를 받지 않았습니다")
        self.batch.printed(self, r)
        self._busy()
        hwp.Clear(1)

    def _tidy(self, hwp):
        if hwp is None:
            return None
        try:
            self._busy()
            hwp.Clear(1)
            return hwp
        except Exception:
            if self.abandoned:
                raise _Abandoned
            return self._close(hwp)

    def _close(self, hwp):
        if hwp is not None:
            self._busy()
            try:
                hwp.Clear(1)
                hwp.Quit()
            except Exception:
                pass
            self._idle()
        if self.pid:
            # 직접 띄운 2022는 Quit 해도 끝나지 않는다(합본기 실측) — 잠깐 기다렸다가 우리 PID만 종료
            for _ in range(40):
                if self.pid not in _pids("hwp.exe"):
                    break
                time.sleep(0.05)
            else:
                _kill(self.pid)
        self.pid = None
        return None


class _Batch:
    """한 번에 받은 파일들: 일꾼이 가져가는 대기열, 인쇄 차례(한 번에 하나), 감시."""

    def __init__(self, results: list, engine: dict, cancel: threading.Event, cancel_file: str, settings):
        self.results = results
        self.engine = engine
        self.total = len(results)
        self.reported = 0
        self.cancel = cancel
        self.cancel_file = cancel_file
        self.queue = deque(r for r in results if not r.done)
        self.cv = threading.Condition()
        self.launch_lock = threading.Lock()
        self.workers = []
        self.pids = set()
        self.launching = None
        self.hider = None
        self.job_owner = None
        self.dist_since = time.monotonic()
        self.dist_sample = {}
        self.cancel_at = None
        self.user = _user_name()
        self.settings = settings

    # ── self.cv를 쥔 채로 ──

    def _report(self, r: Result):
        self.reported += 1
        size = 0
        if r.out:
            try:
                size = os.path.getsize(r.out)
            except OSError:
                pass
        emit("file", index=r.index, src=r.src, name=os.path.basename(r.src), ok=r.out is not None,
             out=r.out or "", size=size, error=r.error, done=self.reported, total=self.total)

    def _fail(self, r: Result, message: str):
        if not r.done:
            r.error = message
            self._report(r)

    def _check(self, worker):
        if worker.abandoned:
            raise _Abandoned

    def _release_job(self):
        _clear_job(self.job_owner.names)
        self.job_owner = None
        self.cv.notify_all()

    def _start(self):
        w = _Worker(self)
        self.workers.append(w)
        w.thread.start()

    def _abandon(self, w, message: str):
        w.abandoned = True
        if w.pid:
            _kill(w.pid)
        if self.job_owner is w:
            _delete_jobs(set(_jobs()) - w.jobs_before)
            self._release_job()
        if w.current is not None:
            self._fail(w.current, message)
        if self.queue and not self.cancel.is_set():
            self._start()

    def _check_stalls(self, now: float):
        printing = self.job_owner is not None and not self.job_owner.abandoned
        jobs = _jobs() if printing else {}
        driver = _pids("splwow64.exe") if printing else set()
        for w in list(self.workers):
            if w.abandoned or not w.busy:
                continue
            if w.launching or not w.pid:
                if now - w.since > LAUNCH_TIMEOUT:
                    self._abandon(w, f"한글 {self.engine['id']}을(를) 실행할 수 없습니다")
                continue
            ours = self.job_owner is w
            sample = _work({w.pid} | (driver if ours else set()))
            sample["pages"] = sorted((j, n) for j, n in jobs.items() if j not in w.jobs_before) if ours else []
            before = w.sample
            if before is None or sample["pages"] != before["pages"] or worked(
                    {k: v for k, v in before.items() if k != "pages"},
                    {k: v for k, v in sample.items() if k != "pages"}):
                w.sample, w.since = sample, now
            elif now - w.since > STALL_TIMEOUT:
                self._abandon(w, f"한글이 멈췄습니다 ({STALL_TIMEOUT}초 동안 진행 없음)")
        waiting = [r for r in self.results if r.printed is not None and not r.done]
        if waiting:
            sample = _work(_pids("acrodist.exe"))
            if worked(self.dist_sample, sample):
                self.dist_since = now
            self.dist_sample = sample
            if now - self.dist_since > STALL_TIMEOUT:
                for r in waiting:
                    self._fail(r, f"PDF 변환이 멈췄습니다 ({STALL_TIMEOUT}초 동안 진행 없음)")

    def _rejected(self, r: Result):
        if r.tries < RETRIES and not self.cancel.is_set():
            r.tries += 1
            r.printed = None
            try:
                os.remove(os.path.splitext(r.target)[0] + ".log")
            except OSError:
                pass
            self.queue.appendleft(r)
        else:
            self._fail(r, "Adobe PDF 변환 오류 — .log 파일 참고")

    # ── 일꾼이 부름 ──

    def take(self, worker):
        with self.cv:
            self._check(worker)
            worker.current = None
            if self.cancel.is_set() or not self.queue:
                return None
            worker.current = self.queue.popleft()
            return worker.current

    def failed(self, worker, r: Result, message: str):
        with self.cv:
            self._check(worker)
            self._fail(r, message)

    def printed(self, worker, r: Result):
        with self.cv:
            self._check(worker)
            r.printed = self.dist_since = time.monotonic()

    def claim_job(self, worker, r: Result):
        with self.cv:
            while True:
                self._check(worker)
                if self.cancel.is_set():
                    raise PdfError("취소되었습니다")
                if self.job_owner is None:
                    break
                self.cv.wait(POLL)
            r.claimed = time.time()
            worker.jobs_before = set(_jobs())
            _set_job(worker.names, r.target, self.settings)
            self.job_owner = worker

    def end_job(self, worker) -> bool:
        until = time.monotonic() + TAKE_GRACE
        while True:
            with self.cv:
                self._check(worker)
                if self.job_owner is not worker:
                    return True
                if _job_taken(worker.names):
                    self._release_job()
                    return True
                if time.monotonic() > until:
                    self._release_job()
                    return False
            time.sleep(POLL)

    # ── 감시 (부른 스레드에서) ──

    def run(self):
        with self.cv:
            for r in self.results:
                if r.done:
                    self._report(r)
            if not self.queue:
                return
        hider = self.hider = _Hider(self)
        hider.start()
        hider.ready.wait(2)
        try:
            self._watch()
        finally:
            until = time.monotonic() + 20
            for w in self.workers:
                if not w.abandoned:
                    w.thread.join(max(0.1, until - time.monotonic()))
                    if w.thread.is_alive() and w.pid:
                        _kill(w.pid)
            hider.stop()

    def _watch(self):
        with self.cv:
            for _ in range(min(WORKERS_BY_MAJOR.get(self.engine.get("major"), WORKERS), len(self.queue))):
                self._start()
            next_pdf = next_stall = 0.0
            try:
                while True:
                    now = time.monotonic()
                    if self.cancel_file and not self.cancel.is_set() and os.path.exists(self.cancel_file):
                        self.cancel.set()
                    if now >= next_stall:
                        next_stall = now + STALL_POLL
                        self._check_stalls(now)
                    if now >= next_pdf:
                        next_pdf = now + PDF_POLL
                        for r in self.results:
                            if r.printed is None or r.done:
                                continue
                            if pdf_finished(r.target):
                                r.out = r.target
                                self.dist_since = now
                                self._report(r)
                            elif distiller_failed(r.target, r.claimed):
                                self._rejected(r)
                    live = [w for w in self.workers if not w.abandoned and w.thread.is_alive()]
                    for w in self.workers:
                        if not w.thread.is_alive() and w.current is not None:
                            self._fail(w.current, "PDF 실패")
                            w.current = None
                    if self.cancel.is_set():
                        while self.queue:
                            self._fail(self.queue.popleft(), "취소되었습니다")
                        if self.cancel_at is None:
                            self.cancel_at = now
                        elif now - self.cancel_at > CANCEL_GRACE:
                            for w in live:
                                self._abandon(w, "취소되었습니다")
                            live = []
                        if not live:
                            # 인쇄는 끝났지만 Distiller가 아직 쓰는 중인 PDF는 마저 기다린다(취소 유예 안에서)
                            pending = [r for r in self.results if r.printed is not None and not r.done]
                            if not pending or now - self.cancel_at > CANCEL_GRACE:
                                for r in pending:
                                    self._fail(r, "취소되었습니다")
                                break
                    elif all(r.done for r in self.results):
                        break
                    elif self.queue and not live:
                        self._start()
                    self.cv.wait(POLL)
            finally:
                if self.job_owner is not None:
                    self._release_job()


def convert_many(files: list, engine: dict, cancel_file: str = "") -> list:
    results, seen, taken = [], set(), set()
    for f in files:
        src = os.path.abspath(str(f))
        key = os.path.normcase(src)
        if key in seen:
            continue
        seen.add(key)
        r = Result(len(results), src)
        if os.path.splitext(src)[1].lower() not in EXTENSIONS:
            r.error = "한글(.hwp · .hwpx) 파일이 아닙니다"
        elif not os.path.isfile(src):
            r.error = "파일이 없습니다"
        else:
            info = inspect_file(src)            # 손상·암호 문서는 한글을 멈추게 한다 — 미리 거른다
            if info["status"] != "ok":
                r.error = info["message"]
        results.append(r)
    for r in results:
        if not r.error:
            r.target = pdf_path(r.src, taken)
    try:
        settings = pdf_settings()
    except Exception:
        settings = None
    batch = _Batch(results, engine, threading.Event(), cancel_file, settings)
    batch.run()
    with batch.cv:                              # 결과 줄 없이 끝난 파일이 없게
        for r in results:
            if not r.done:
                batch._fail(r, "취소되었습니다" if batch.cancel.is_set() else "완료되지 않았습니다")
    return results


# ─────────────────────────────────────────
# 명령
# ─────────────────────────────────────────

def pdf_info() -> int:
    emit("pdfInfo", versions=hangul_versions(), printer=has_printer())
    return 0


def run_pdf(job: dict) -> int:
    files = [str(p) for p in job.get("files") or []]
    if not files:
        emit("error", error="변환할 문서가 없습니다")
        return 1
    version = str(job.get("version") or "2010")
    engine = next((v for v in hangul_versions() if v["id"] == version), None)
    if engine is None or not engine["installed"]:
        emit("error", error=f"이 PC에 한글 {version}이(가) 없습니다")
        return 1
    if not has_printer():
        emit("error", error="Adobe PDF 프린터가 없습니다 (Acrobat이 설치된 PC에서만 변환할 수 있습니다)")
        return 1
    emit("engine", version=version, major=engine["major"], exe=engine["exe"], registered=engine["registered"])
    ensure_security_module()
    font = str(job.get("font") or "auto")
    cancel_file = str(job.get("cancelFile") or "")
    me = os.getpid()
    results = []
    with FontMode(font) as fm:
        emit("fontMode", mode=font, want=FONT_LABELS.get(fm.want, fm.want),
             before=FONT_LABELS.get(fm.before or "", fm.before or ""),
             changed=fm.changed, ok=fm.ok, message=fm.message)
        if fm.ok:
            results = convert_many(files, engine, cancel_file)
    if fm.restore_failed:
        emit("warn", message="Adobe PDF 인쇄 기본 설정(트루타입 옵션)을 되돌리지 못했습니다 — 다음 변환 때 다시 되돌립니다")
    # 우리가 직접 띄운 한글이 남았으면 정리(사용자가 연 한글은 부모가 이 프로세스가 아니다)
    for pid, (name, parent) in _processes().items():
        if name == "hwp.exe" and parent == me:
            _kill(pid)
    if not fm.ok:
        emit("error", error=f"트루타입 글꼴 옵션을 '{FONT_LABELS.get(fm.want)}'(으)로 맞추지 못해 변환하지 않았습니다 — {fm.message}")
        return 1
    made = sum(1 for r in results if r.out)
    failed = len(results) - made
    cancelled = bool(cancel_file) and os.path.exists(cancel_file)
    emit("done", made=made, failed=failed, total=len(results), cancelled=cancelled)
    return 0 if failed == 0 else 1


def pdf_cleanup(job: dict) -> int:
    """변환 워커를 강제로 끝낸 뒤(취소가 유예 안에 안 끝남): 바꿔 둔 트루타입 옵션을 되돌리고,
    Acrobat이 가져가지 않은 PDF 경로 항목을 지운다 — 남겨 두면 사용자의 다음 인쇄가 그 PDF로 간다.

    지우는 것은 _set_job이 쓰는 이름(`<프로그램>:<사용자>` 하위 키와 프로그램 전체 경로 값)뿐이고,
    그중에서도 변환한 문서가 있던 폴더의 .pdf를 가리키는 것만이다. 같은 키에 Acrobat이 쌓아 두는
    다른 값(작업 번호 ↔ PDF 경로 기록 등)은 건드리지 않는다."""
    FontMode.recover()
    folders = {os.path.normcase(os.path.dirname(os.path.abspath(str(f)))) for f in job.get("files") or []}

    def ours(value) -> bool:
        return (isinstance(value, str) and value.lower().endswith(".pdf")
                and os.path.normcase(os.path.dirname(value)) in folders)

    exes = {None, _registered_hangul_exe(), *_installed_hangul_exes()}
    keys, values = set(), set()
    for exe in exes:
        k, v = job_names(exe, _user_name())
        keys.update(k)
        values.update(v)
    removed = 0
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, JOB_KEY, 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            for n in keys:
                try:
                    with winreg.OpenKey(k, n) as s:
                        out, _ = winreg.QueryValueEx(s, "OutFile")
                    if ours(out):
                        winreg.DeleteKey(k, n)
                        removed += 1
                except OSError:
                    pass
            for n in values:
                try:
                    data, _ = winreg.QueryValueEx(k, n)
                    if ours(data):
                        winreg.DeleteValue(k, n)
                        removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    emit("cleanup", removed=removed)
    return 0


def main(mode: str, job_path: str) -> int:
    try:
        with open(job_path, encoding="utf-8") as fp:
            job = json.load(fp)
    except Exception as e:
        emit("error", error=f"작업 정보를 읽지 못했습니다: {e}")
        return 1
    if mode == "--pdf-info":
        return pdf_info()
    if mode == "--pdf":
        return run_pdf(job)
    if mode == "--pdf-cleanup":
        return pdf_cleanup(job)
    emit("error", error=f"알 수 없는 명령입니다: {mode}")
    return 1
