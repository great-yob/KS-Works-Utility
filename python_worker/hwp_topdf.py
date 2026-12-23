# -*- coding: utf-8 -*-
"""PDF 변환 — 한글 문서(.hwp/.hwpx)를 Adobe PDF 프린터로 인쇄해 같은 폴더에 PDF를 만듭니다.

KS-AutoCover의 topdf.py(완성 표지 → PDF, 2026-11-30 ~ 12-02 한글 2010 + Acrobat X 실측)를 옮겨 왔습니다.
사람이 손으로 하던 순서 그대로입니다:
  1. 숨긴 한글(우리 인스턴스 — 사용자가 연 한글은 건드리지 않음)로 문서를 엽니다.
  2. 문서 첫 구역의 용지 크기로 Windows 용지(FORM) 하나를 맞춥니다(처음엔 추가, 이후엔 크기만 바꿈 —
     용지 목록이 늘지 않음). 가로 문서는 HPrint PrinterPaperSize = 그 용지 번호(PrinterPaperWidth/Length 0),
     세로 문서는 PrinterPaperWidth/Length = 문서 크기 — 드라이버가 그 크기를 다른 용지로 바꾸면 가로 방식.
     이유와 실측은 paper_plan. 만든 PDF의 판형은 다시 확인합니다(paper_mismatch).
  3. Adobe PDF 프린터로 **파일로 인쇄**(PostScript, 작업 폴더)하고, Acrobat Distiller COM이 프린터 기본
     설정이 가리키는 .joboptions(경성인쇄용 등)로 PDF를 만듭니다(_Distiller — 다음 문서를 인쇄하는 동안
     함께). v1.4.1까지는 Adobe PDF 포트로 인쇄하고 PDF 경로를 PrinterJobControl 레지스트리에 넣었는데,
     그사이 사용자가 직접 한 Adobe PDF 인쇄가 그 경로를 가져가는 일이 실제로 있었다(_Distiller 참고).
  3-1. 1차 PDF에서 **찢어진 그림**(한글이 큰 그림을 약 3 MiB씩 띠로 나눠 보내고, Distiller가 그 띠를 다시
     붙이지 못한 것)만 PS에서 한 장으로 합치고, **그러데이션 띠**(256개 사각형 — 뷰어에서 띠 사이에 줄이 보임)를
     그림 한 장으로 바꿔 다시 변환합니다(ps_stitch, _Distiller._stitch). 세 버전 모두 같은 3 MiB 규칙으로
     나눠 보내므로(2026-12-16 실측 — 다른 것은 어떤 그림을 나누는가뿐) 모든 버전에서 합니다.
     찢어지지 않은 그림은 건드리지 않고, 합친 PDF가 확인을 통과하지 못하면 1차 PDF를 그대로 씁니다.
  4. 같은 이름 PDF는 덮어쓰지 않고 `이름 (1).pdf`, `이름 (2).pdf` …
  진행: 문서를 열면 쪽 수(pages), 인쇄하는 동안 대기열로 보낸 쪽 수(printing), 인쇄가 끝나면 printed.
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
  * **한글 2022의 HFT 글꼴**: 기본으로는 글자를 1200 dpi 가로줄 수만 개로 그려 느리고(4쪽 100 s) 줄무늬로
    찢기므로, 2022로 인쇄하는 동안 그 프린터의 'HFT를 다른 방법으로 인쇄'를 켭니다(HftMode — 14 s). 그렇게 온
    투명 비트맵 글자는 ps_stitch._xors가 바로잡습니다. 되돌리기·비정상 종료 대비는 FontMode와 같습니다.
  * **한글 2010 + 2022에서 저장한 HWPX**: 2010은 그림 자르기(imgClip)의 right·top을 바꿔 읽어 잘라 쓴 그림이
    빈칸이 되므로, 그 값을 2010 순서로 바꾼 사본을 열어 인쇄합니다(hwpx_for_2010).
  * 진행은 NDJSON 이벤트로, 취소는 작업 폴더의 취소 표시 파일로 받습니다 — 강제 종료하면 인쇄 기본 설정을
    되돌릴 기회가 없습니다(서버는 한참 기다린 뒤에만 강제 종료).
  * **변환할 쪽 선택**(job "range" = {"from", "to"}) — 한글 인쇄의 '일부분'(HPrint Range 4 + RangeCustom)
    그대로라 **쪽번호**(새 번호로 시작이 반영된 번호) 기준이고, 같은 번호가 여러 곳이면 버전마다 고르는 쪽이
    다릅니다(PAGE_RANGE 참고). PDF 이름은 `(3-5p) 이름.pdf` / `(3p) 이름.pdf`.

명령:
  hwp_worker.exe --pdf-info <job.json>   {}                                         → pdfInfo
  hwp_worker.exe --pdf      <job.json>   {"files", "version", "font", "cancelFile", "range"?}
                                         → engine/fontMode/pages/printing/printed/range/stitching/stitch/file/done
  hwp_worker.exe --pdf-cleanup <job.json> {"files"}  강제 종료 뒤 정리(트루타입 옵션 되돌림 + 예전 방식의 경로 항목) → cleanup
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
from hwp_pageapi import SECURITY_MODULE_NAME, _install_dir, _keep_hidden, ensure_security_module

PRINTER = "Adobe PDF"
FORM = "KS-Works-Utility PDF"           # 이 프로그램이 쓰는 사용자 정의 용지 하나
EXTENSIONS = (".hwp", ".hwpx")
WORKERS = 3                             # 숨긴 한글 인스턴스 최대 수
# 버전별 최대 수. 2022는 여럿을 함께 띄우면 인쇄 호출이 들쭉날쭉 멈춘다(2026-12-09 실측, 표지 1쪽 6장:
# 하나면 장당 1.2~3.6초·합계 20초, 셋이면 한 장이 12~70초 걸려 합계 31~87초 — 굴림/바탕 문서에서도,
# TrueType 윤곽선 모드에서도 같음). 2007·2010은 셋이어도 장당 1~1.7초로 고르다.
WORKERS_BY_MAJOR = {12: 1}
RETRIES = 1                             # Distiller가 PDF를 못 만든 문서를 다시 인쇄하는 횟수

# 고를 수 있는 한글 (id → 실행 파일 주 버전). 순서 = 화면 순서.
VERSIONS = (("2010", 8), ("2007", 7), ("2022", 12))

# 그림 조각 합치기(ps_stitch)는 모든 버전에서 한다. 2010은 큰 그림 모두, 2007은 색 적은 그림(팔레트·CMYK·
# 그림 효과 회색조), 2022도 큰 그림 상당수를 같은 3 MiB 띠로 나눠 보내 PDF에서 찢어졌다(2026-12-16 실측 —
# 2010만 확인하던 v1.5.1까지는 2007·2022 결과가 찢어진 채 나갔다). 1차 PDF에 의심되는 쪽이 없으면 PS는 읽지 않는다.
STITCH_SUFFIX = "-stitch"               # 작업 폴더의 합친 PS·PDF 이름 꼬리
PRE_SUFFIX = "-pre"                     # 1차 변환 전에 HFT 글자를 바꾼 PS(_Distiller._unxor)

# 멈춤 = STALL_TIMEOUT 동안 진척이 전혀 없음(파일당 제한 시간이 아님 — 그림 많은 문서는 몇 분씩 인쇄한다).
STALL_TIMEOUT = 60                      # 초
STALL_CPU = 0.2                         # 일한 것으로 치는 CPU 초
STALL_IO = 256 * 1024                   # 일한 것으로 치는 읽기·쓰기 바이트
STALL_POLL = 1.0
LAUNCH_TIMEOUT = 60                     # 한글 띄우기(파일과 무관)
CANCEL_GRACE = 15                       # 취소: 인쇄 중인 것은 이만큼 기다려 줌
POLL = 0.1
PROGRESS_POLL = 0.25                    # 인쇄 중인 쪽 수를 알리는 간격
SPOOL_DRAIN = 60                        # 인쇄가 끝난 뒤 대기열 작업이 PS 파일로 다 나갈 때까지(초)

# 변환할 쪽 선택 = 한글 인쇄의 '일부분': HPrint Range 4 + RangeCustom("3-5" / "3"). 2026-12-21 실측(구역마다 쪽
# 번호를 새로 시작하는 문서 — 표지부 1~4, 목차 i~ii, 본문 1~166):
#   * 번호는 실제 몇 번째 쪽이 아니라 **쪽번호**(새 번호로 시작 반영). 거꾸로 준 "5-3"은 3~5, 문서 끝을 넘는
#     "16-25"는 있는 쪽까지. 세 버전 같음. 커서 위치와 무관.
#   * 같은 번호가 여러 곳이면 버전마다 다르다 — 2010·2007은 그 번호인 쪽 **모두**("3-5" → 표지부 3·4 + 본문
#     3~5 = 5쪽), 2022는 **쪽번호가 찍힌 쪽만**("3-5" → 본문 3~5, "1" → 목차 i 하나: 번호를 감춘 장 간지·
#     번호 매기기가 없는 표지 구역은 번호가 같아도 빠진다). 한글의 인쇄 창과 똑같이 하려고 그대로 둔다 —
#     PDF 쪽 수가 입력한 쪽 수와 다르면 range 이벤트로 알린다.
#   * 그 번호인 쪽이 없으면 한글은 Execute에 성공(True)을 돌려주고 **인쇄 작업도 PS도 만들지 않는다**
#     (2010·2007 — 60초를 기다려도 없음) → EMPTY_GRACE 동안 새 작업도 PS도 없으면 쪽이 없는 것(end_job).
#   * 쪽번호가 PageCount보다 큰 문서도 있으므로(장마다 나눈 원고: 101쪽부터) 쪽 수로 미리 거르지 않는다.
PAGE_RANGE_CUSTOM = 4                   # HPrint Range: 0 = 문서 전체, 4 = 일부분(RangeCustom)
EMPTY_GRACE = 3.0                       # 인쇄 호출이 돌아온 뒤 작업도 PS도 없으면 인쇄한 쪽이 없는 것(초)

JOB_KEY = r"Software\Adobe\Acrobat Distiller\PrinterJobControl"
SETTINGS_KEY = r"Software\Adobe\Acrobat Distiller\AdobePDFSettings"

HANGUL_PROGRESS = "인쇄 중"             # 한글의 '인쇄 중입니다.' (HNC_DIALOG)
# forceopen: 읽기 전용 질문 없음 · versionwarning:false: '상위 버전에서 작성한 문서입니다' 창 없음
OPEN_ARG = "forceopen:true;versionwarning:false"
MB_OK_IDOK = 0x1                        # SetMessageBoxMode: 확인만 있는 창은 스스로 확인

UM_PER_UNIT = 25400 / 7200              # HWPUNIT(1/7200 inch) → 마이크로미터

# 트루타입 글꼴 다운로드 옵션 (화면 id → PrintTicket 옵션)
FONT_OPTIONS = {"auto": "psk:Automatic", "outline": "psk:DownloadAsOutlineFont"}
FONT_LABELS = {"psk:Automatic": "자동", "psk:DownloadAsOutlineFont": "윤곽선",
               "psk:DownloadAsRasterFont": "비트맵", "psk:DownloadAsNativeTrueTypeFont": "원시 트루타입"}
TT_FEATURE = "psk:PageTrueTypeFontMode"
DEVMODE_BACKUP = "adobe-pdf-devmode.json"

# 한글 2022 '프린터 별 고급 선택 사항'(인쇄 › 고급 › 프린터 별 고급 선택 사항)이 저장되는 곳: 프린터 이름 값(DWORD)
HFT_FLAGS_KEY = r"Software\Hnc\Shared\{major}.0\Print Setting\Flags"
HFT_OTHER_WAY = 0x8                     # 'HFT를 다른 방법으로 인쇄' (HftMode)
HFT_BACKUP = "hwp-hft-flags.json"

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
        self.ps = None              # 한글이 인쇄한 PostScript(작업 폴더)
        self.pre = None             # 1차 변환에 쓴, 글자를 미리 바꾼 PS(ps_stitch.unxor — 2022 HFT) 또는 None
        self.tries = 0
        self.paper = None           # 첫 구역 용지 (폭, 높이) HWPUNIT — 만든 PDF의 판형 확인용
        self.pages = 0              # 문서 쪽 수(한글 PageCount, 모르면 0) — 쪽 선택이면 인쇄할(한 뒤엔 인쇄한) 쪽 수
        self.sent = -1              # 인쇄 대기열로 보낸 쪽 수(마지막으로 알린 값)
        self.numbers = []           # PDF 한 장마다의 한글 쪽번호(_page_numbers) — 로그의 쪽 병기용, 모르면 빈 목록
        self.range_noted = False    # 쪽 선택: 입력과 다른 쪽 수를 알렸다(다시 인쇄해도 한 번만)

    @property
    def done(self) -> bool:
        return self.out is not None or bool(self.error)


def parse_range(value):
    """job의 "range"({"from", "to"}) → (처음, 끝) 쪽번호, 없으면 None. 잘못된 값은 ValueError."""
    if not value:
        return None
    first = int(value.get("from"))
    last = int(value.get("to") or first)
    if first < 1 or last < 1:
        raise ValueError("쪽번호는 1 이상이어야 합니다")
    return (first, last) if first <= last else (last, first)


def range_text(page_range) -> str:
    """사람이 읽는 쪽번호 범위: "3~5" / "3"."""
    first, last = page_range
    return str(first) if first == last else f"{first}~{last}"


def range_prefix(page_range) -> str:
    """쪽 선택 PDF 이름의 머리: "(3-5p) " / "(3p) ", 문서 전체면 ""."""
    if not page_range:
        return ""
    first, last = page_range
    return f"({first}p) " if first == last else f"({first}-{last}p) "


def ps_pages(path: str):
    """한글이 인쇄한 PS의 쪽 수 — Adobe PDF 드라이버가 끝에 쓰는 `%%Pages: N`(DSC 트레일러). 못 읽으면 None."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 4096))
            tail = f.read()
    except OSError:
        return None
    found = re.findall(rb"%%Pages:\s*(\d+)", tail)
    return int(found[-1]) if found else None


def pdf_path(src: str, taken: set, prefix: str = "") -> str:
    """src 옆의 PDF 이름: `이름.pdf`, 있으면(또는 같은 묶음의 다른 파일이 골랐으면) `이름 (1).pdf` …
    prefix는 이름 앞에 붙는다(쪽 선택: `(3-5p) 이름.pdf`)."""
    folder, name = os.path.split(os.path.splitext(src)[0])
    base = os.path.join(folder, prefix + name)
    path, n = base + ".pdf", 0
    while os.path.exists(path) or os.path.normcase(path) in taken:
        n += 1
        path = f"{base} ({n}).pdf"
    taken.add(os.path.normcase(path))
    return path


def form_size_um(width_units: int, height_units: int):
    """이 크기(HWPUNIT, 폭 × 높이 순서 그대로)의 용지: 마이크로미터, 0.1mm 단위."""
    return (round(width_units * UM_PER_UNIT / 100) * 100, round(height_units * UM_PER_UNIT / 100) * 100)


def pdf_page_sizes(path: str) -> set:
    """PDF 쪽 크기들(pt, 짧은 변 × 긴 변). 못 읽으면(객체 스트림으로 압축 등) 빈 집합."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return set()
    sizes = set()
    for m in re.finditer(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]", data):
        try:
            x0, y0, x1, y1 = (float(v) for v in m.groups())
        except ValueError:
            continue
        sizes.add(tuple(sorted((round(abs(x1 - x0), 2), round(abs(y1 - y0), 2)))))
    return sizes


def paper_mismatch(path: str, width_units: int, height_units: int) -> str:
    """만든 PDF의 판형이 문서 첫 구역 용지와 다르면 그 설명, 같거나 못 읽으면 "".
    Distiller는 사용자 정의 크기를 정수 pt로 반올림한다(441mm = 1250.08pt → 1250) — 1pt(0.35mm)까지는 같다고 봄."""
    want = sorted((width_units / 100, height_units / 100))        # HWPUNIT → pt (1pt = 100)
    sizes = pdf_page_sizes(path)
    if not sizes or any(abs(a - want[0]) <= 1.0 and abs(b - want[1]) <= 1.0 for a, b in sizes):
        return ""
    got = min(sizes, key=lambda s: abs(s[0] - want[0]) + abs(s[1] - want[1]))
    wide = width_units > height_units                               # 문서 방향(폭 × 높이)대로 적는다

    def mm(a_pt, b_pt):
        a, b = sorted((a_pt * 25.4 / 72, b_pt * 25.4 / 72), reverse=wide)
        return "×".join(f"{v:.1f}".rstrip("0").rstrip(".") for v in (a, b))
    return f"판형이 다르게 나왔습니다 — 문서 {mm(*want)}mm → PDF {mm(*got)}mm"


def pdf_finished(path: str) -> bool:
    """다 만든 PDF다: %%EOF로 끝난다. Distiller의 PDF는 선형화(빠른 웹 보기)되어 앞쪽(~800바이트)에도
    %%EOF가 있으므로 '끝 근처에 있다'가 아니라 '그것으로 끝난다'를 본다."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size < 64:
                return False
            f.seek(max(0, size - 64))
            return f.read().rstrip().endswith(b"%%EOF")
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

def has_distiller() -> bool:
    """Acrobat Distiller의 COM(PdfDistiller.PdfDistiller)이 등록돼 있다."""
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "PdfDistiller.PdfDistiller"))
        return True
    except OSError:
        return False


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


def _driver_paper_um(width_units: int, height_units: int):
    """한글이 PrinterPaperWidth/Length로 넘기는 것과 같은 DEVMODE(폭·길이만, 세로)를 Adobe PDF 드라이버에
    주면 실제로 어떤 크기의 용지가 되는지(마이크로미터, 폭 × 길이). 인쇄하지 않고 DC만 만들어 물어본다.
    못 물어보면 None."""
    import win32con
    import win32gui
    import win32print
    try:
        h = win32print.OpenPrinter(PRINTER)
        try:
            dm = None
            try:
                dm = win32print.GetPrinter(h, 9)["pDevMode"]      # 한글이 인쇄를 시작하는 사용자 기본 설정
            except Exception:
                pass
            if dm is None:
                dm = win32print.GetPrinter(h, 2)["pDevMode"]
        finally:
            win32print.ClosePrinter(h)
        dm.PaperWidth = round(width_units * 254 / 7200)            # 0.1mm
        dm.PaperLength = round(height_units * 254 / 7200)
        dm.Orientation = win32con.DMORIENT_PORTRAIT
        dm.Fields = (dm.Fields & ~(win32con.DM_PAPERSIZE | win32con.DM_FORMNAME)) | (
            win32con.DM_PAPERWIDTH | win32con.DM_PAPERLENGTH | win32con.DM_ORIENTATION)
        hdc = win32gui.CreateDC("WINSPOOL", PRINTER, dm)
        try:
            dpi_x = win32print.GetDeviceCaps(hdc, win32con.LOGPIXELSX)
            dpi_y = win32print.GetDeviceCaps(hdc, win32con.LOGPIXELSY)
            w = win32print.GetDeviceCaps(hdc, win32con.PHYSICALWIDTH)
            l = win32print.GetDeviceCaps(hdc, win32con.PHYSICALHEIGHT)
        finally:
            win32gui.DeleteDC(hdc)
        if dpi_x <= 0 or dpi_y <= 0:
            return None
        return round(w * 25400 / dpi_x), round(l * 25400 / dpi_y)
    except Exception:
        return None


def paper_plan(width_units: int, height_units: int):
    """FORM을 맞추고, 이 문서를 정확한 판형으로 찍을 HPrint 값을 돌려줍니다:
    (PrinterPaperWidth, PrinterPaperLength, PrinterPaperSize).

    실측(2026-12-10, 한글 2010 + Adobe PDF, 441×313mm 표지가 440×313mm PDF로 나온 사고):
      * PrinterPaperWidth/Length를 주면 한글은 DEVMODE에 **폭·길이만** 넣고(PrinterPaperSize 번호는 버림)
        방향은 문서대로 정한다. 드라이버는 그 폭·길이를 용지 목록 **앞에서부터** 훑어 ±1mm 안의 첫 용지로
        바꾼다 — 우리 용지(맨 뒤)가 정확해도 KS-AutoCover가 남긴 313×440 용지가 먼저 잡혔다(445 → 446도).
      * 0으로 두면 한글은 PrinterPaperSize 번호(= 우리 용지)를 그대로 넘기고 방향은 **늘 가로**로 한다.
        가로 방향의 논리 쪽은 (용지 길이 × 용지 폭)이므로 용지를 (문서 높이 × 문서 폭)으로 만들면 정확하다.
    가로 문서는 늘 두 번째 방법 — 기존 결과(세로 용지 + /Rotate 90)와 렌더링까지 같다. 세로 문서는 기존 방법이
    /Rotate 없는 PDF를 주므로 그대로 쓰되, 드라이버가 다른 용지로 바꿀 때(또는 물어보지 못할 때)만
    (_driver_paper_um) 두 번째 방법(가로 용지 + /Rotate 90, 보이는 판형은 정확)으로 찍는다.
    인쇄 차례를 쥔 동안에만 부른다(_set_form)."""
    if width_units <= height_units:
        form = form_size_um(width_units, height_units)
        index = _set_form(*form)                    # 드라이버가 훑는 목록에 정확한 용지가 있는 상태로 물어본다
        got = _driver_paper_um(width_units, height_units)
        if got is not None and abs(got[0] - form[0]) <= 300 and abs(got[1] - form[1]) <= 300:
            return width_units, height_units, index
        # 다른 용지로 바뀌거나 물어보지 못함 → 판형이 확실한 쪽
    return 0, 0, _set_form(*form_size_um(height_units, width_units))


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


_NO_ALPHA = re.compile(rb"/(PDFX1a|PDFX3|PDFA1)")


def transparency_settings(settings, folder: str):
    """투명(ps_stitch._dithers)을 넣은 PS를 변환할 .joboptions → (경로, "") 또는 (None, 못 쓰는 이유).
    Distiller는 AllowTransparency가 true일 때만 투명 pdfmark를 받고(false면 작업을 멈춤), PS 안의
    setdistillerparams로는 켜지지 않는다(2026-12-16 실측 — 쪽 중간·파일 맨 앞 모두 거부). 그래서 그 값만 true로
    바꾼 사본을 작업 폴더에 둔다 — 나머지(호환성 1.4, 압축, 색 …)는 사용자 설정 그대로. 투명을 허용하지 않는
    규격(호환성 1.3 이하, PDF/X-1a·X-3, PDF/A-1)이면 바꾸지 않는다(무늬 그대로). X-4는 이미 true."""
    if not settings:
        return None, "PDF 설정(.joboptions)을 찾지 못해 투명도를 넣을 수 없음"
    try:
        with open(settings, "rb") as f:
            data = f.read()
    except OSError as e:
        return None, f"PDF 설정을 읽지 못함 — {e}"
    m = re.search(rb"/CompatibilityLevel\s+([\d.]+)", data)
    try:
        level = float(m.group(1)) if m else 0.0
    except ValueError:
        level = 0.0
    cc = re.search(rb"/CheckCompliance\s*\[([^\]]*)\]", data)
    name = os.path.splitext(os.path.basename(settings))[0]
    if level < 1.4 or (cc and _NO_ALPHA.search(cc.group(1))) or re.search(rb"/PDFX(1a|3)Check\s+true", data):
        return None, f"PDF 설정({name})이 투명을 허용하지 않음"
    if re.search(rb"/AllowTransparency\s+true", data):
        return settings, ""
    new, n = re.subn(rb"/AllowTransparency\s+false", b"/AllowTransparency true", data, count=1)
    if not n:
        new, n = re.subn(rb"<<", b"<<\r\n  /AllowTransparency true", data, count=1)
    if not n:
        return None, f"PDF 설정({name})을 바꿀 수 없음"
    path = os.path.join(folder, "alpha-" + os.path.basename(settings))
    try:
        with open(path, "wb") as f:
            f.write(new)
    except OSError as e:
        return None, f"PDF 설정 사본을 만들지 못함 — {e}"
    return path, ""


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


class HftMode:
    """with 블록 동안 한글 2022의 Adobe PDF '프린터 별 고급 선택 사항' 중 'HFT를 다른 방법으로 인쇄'를 켜고,
    끝나면 원래대로 되돌립니다(값이 없었으면 지움). 2026-12-16 실측(425체계 보고서 4쪽, 한글 2022):
      * 끔(기본): HFT 글꼴(한양신명조·한양중고딕 …)을 1200 dpi 가로줄 수만 개로 그린다(ps_stitch._strokes) —
        인쇄 80 s · 전체 100 s, PDF에서 글자가 줄무늬로 찢기고 뷰어에서 굵게 번진다(사용자 신고).
      * 켬: 글자 덩어리마다 투명 비트맵 세 장 — 인쇄 1.6 s · 전체 14 s. 다만 PostScript에 ROP가 없어 그림이
        불투명하게 덮인다(색 바탕 위 흰 글자 → 흰 네모) → ps_stitch._xors가 색 마스크로 바로잡는다.
        결과 모양·굵기는 2010(HFT를 Type 1 글꼴로 보냄)과 같다(pdfium 432 dpi·Acrobat 200% 비교).
      * 다른 비트(1·2·4·16)는 이 문서에서 PS가 바이트 수까지 같았다(인쇄 시간도 그대로).
    2022는 이 값을 **인쇄할 때마다** 읽는다(띄운 뒤에 바꿔도 적용 — 실측) — 그래서 이 블록 동안 사용자가 직접
    2022로 Adobe PDF에 인쇄해도 켜진 채다(FontMode와 같은 사정). 끝낼 때 되써넣지는 않는다(실측).
    2010·2007은 HFT를 글꼴로 보내므로 바꾸지 않는다. 바꾸지 못해도 변환은 한다(줄 방식 — 느리지만
    _strokes가 글자를 바로잡음). 되돌리지 못하고 끝난 경우를 위해 FontMode처럼 바꾸기 전 값을 파일로 남긴다."""

    def __init__(self, major):
        self.key = HFT_FLAGS_KEY.format(major=major) if major == 12 else None
        self.before = None          # 원래 값(없었으면 None)
        self.applied = None
        self.changed = False
        self.on = False             # 이 블록 동안 켜져 있음(우리가 켰거나 이미 켜져 있었음)
        self.message = ""
        self.restore_failed = False

    @staticmethod
    def _backup_path() -> str:
        return os.path.join(_install_dir(), HFT_BACKUP)

    @staticmethod
    def _restore(key: str, before, applied) -> bool:
        """값이 아직 우리가 넣은 그대로일 때만 원래대로(사용자가 그사이 바꿨으면 그대로 둔다)."""
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE)
        except FileNotFoundError:
            return True
        with k:
            try:
                now, typ = winreg.QueryValueEx(k, PRINTER)
            except FileNotFoundError:
                return True
            if typ != winreg.REG_DWORD or now != applied:
                return True
            if before is None:
                winreg.DeleteValue(k, PRINTER)
            else:
                winreg.SetValueEx(k, PRINTER, 0, winreg.REG_DWORD, before)
        return True

    @staticmethod
    def recover():
        """지난번에 되돌리지 못하고 끝났다면 되돌린다."""
        path = HftMode._backup_path()
        if not os.path.isfile(path):
            return
        try:
            with open(path, encoding="utf-8") as fp:
                saved = json.load(fp)
            HftMode._restore(saved["key"], saved.get("before"), saved["applied"])
            os.remove(path)
        except Exception:
            pass

    def __enter__(self):
        HftMode.recover()
        if self.key is None:
            return self
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.key, 0,
                                    winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
                try:
                    before, typ = winreg.QueryValueEx(k, PRINTER)
                except FileNotFoundError:
                    before, typ = None, winreg.REG_DWORD
                if typ != winreg.REG_DWORD:
                    raise OSError("설정 값 형식이 다릅니다")
                if before is not None and before & HFT_OTHER_WAY:
                    self.on = True
                    return self                     # 사용자가 이미 켜 둠
                applied = (before or 0) | HFT_OTHER_WAY
                os.makedirs(_install_dir(), exist_ok=True)
                with open(self._backup_path(), "w", encoding="utf-8") as fp:
                    json.dump({"key": self.key, "before": before, "applied": applied}, fp)
                winreg.SetValueEx(k, PRINTER, 0, winreg.REG_DWORD, applied)
                self.before, self.applied, self.changed = before, applied, True
                self.on = True
        except Exception as e:
            self.message = str(e) or type(e).__name__
            try:
                os.remove(self._backup_path())
            except OSError:
                pass
        return self

    def __exit__(self, *exc):
        if self.changed:
            try:
                self._restore(self.key, self.before, self.applied)
                os.remove(self._backup_path())
            except Exception:
                self.restore_failed = True
        return False


# ─────────────────────────────────────────
# Acrobat이 PDF 경로를 찾는 곳 — 예전 방식(v1.4.1까지)이 남긴 항목 정리용(pdf_cleanup)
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


# ─────────────────────────────────────────
# PostScript → PDF (Acrobat Distiller COM)
# ─────────────────────────────────────────

def _short_path(path: str) -> str:
    """ASCII가 아닌 경로는 8.3 짧은 이름으로(있으면) — 한글·Distiller가 받는 경로를 안전하게."""
    if path.isascii():
        return path
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
    return buf.value if 0 < n < len(buf) else path


def make_work_dir(cancel_file: str) -> str:
    """PS·임시 PDF를 둘 폴더: 서버가 준 작업 폴더(취소 표시 파일이 있는 곳) 안, 없으면 새 임시 폴더."""
    import tempfile
    base = os.path.dirname(cancel_file) if cancel_file else ""
    if base and os.path.isdir(base):
        path = os.path.join(base, "ps")
        os.makedirs(path, exist_ok=True)
    else:
        path = tempfile.mkdtemp(prefix="ksw-pdf-")
    return _short_path(path)


def _remove(path: str):
    try:
        os.remove(path)
    except OSError:
        pass


# ─────────────────────────────────────────
# 한글 2010이 HWPX 그림 자르기를 거꾸로 읽는 것 (2026-12-16 실측)
# ─────────────────────────────────────────
# HWPX의 <hp:imgClip left right top bottom>을 2010은 이진 순서(left, top, right, bottom)대로 앞에서부터 채워
# 쓰고 읽는다 — right 자리에 top, top 자리에 right. 2022는 이름대로 쓴다. 그래서 2022에서 저장한 HWPX를 2010으로
# 인쇄하면 잘라 쓴 그림이 통째로 빈칸이 된다(위쪽을 2217 자른 BRICS 지도: 2010 left=0 right=2217 top=53580 →
# 빈칸). 자르지 않은 그림은 2010이 어긋난 값(오른쪽 ≤ 왼쪽)을 '안 자름'으로 보아 멀쩡했다. 확인한 것:
#  · 같은 문서를 2022가 .hwp로 저장 → 2010 인쇄 정상 / 2010이 HWPX를 열어 .hwp로 저장 → 빈칸(읽을 때 이미 틀림)
#  · 2010이 저장한 HWPX: 같은 그림이 left=0 right=2217 top=53580 bottom=43090 (자르지 않은 그림은 0 0 W H),
#    imgDim 없음 · version.xml appVersion "8, 5, 8, …" xmlVersion 1.1 (2022는 "12, 0, 0, …" 1.5)
#  · 원본 HWPX에서 잘라 쓴 그림의 imgClip만 right·top을 맞바꿔 2010으로 인쇄 → 2022 .hwp를 2010이 인쇄한 PDF와
#    4쪽 모두 픽셀까지 같음. cellMargin·inMargin·outMargin 같은 다른 네 값 요소는 두 버전이 똑같이 쓴다.
# 그래서 2010으로 HWPX를 열 때, 2010(주 버전 ≤ 8)이 쓴 파일이 아니고 잘라 쓴 그림이 있으면, 그 imgClip의 right·top을
# 바꾼 사본을 작업 폴더에 (같은 파일 이름 — 인쇄 작업을 이름으로 찾는다) 만들어 그것을 연다.
_IMG_CLIP = re.compile(rb"<(?:[\w.-]+:)?imgClip\b([^>]*)>")
_CLIP_ATTR = re.compile(rb'\b(left|right|top|bottom)="(-?\d+)"')
_IMG_DIM = re.compile(rb'<(?:[\w.-]+:)?imgDim\b[^>]*?\bdimwidth="(\d+)"[^>]*?\bdimheight="(\d+)"')
_APP_VERSION = re.compile(rb'\bappVersion="\s*(\d+)')


def clips_for_2010(xml: bytes):
    """section XML에서 잘라 쓴 그림(이름대로 읽은 imgClip ≠ 원본 크기 imgDim)의 right·top을 맞바꾼 것과 그 수."""
    count = 0

    def fix(m):
        nonlocal count
        v = dict(_CLIP_ATTR.findall(m.group(1)))
        if len(v) < 4:
            return m.group(0)
        # 같은 그림의 imgDim은 inMargin 하나 뒤(2022) — 다음 그림 것을 잡지 않게 가까이서만
        dim = _IMG_DIM.search(xml, m.end(), m.end() + 600)
        if dim and _IMG_CLIP.search(xml, m.end(), dim.start()):
            dim = None
        if dim is None:                             # 원본 크기를 모름: 바꿔서 달라지면 바꾼다(2010식 '안 자름'도 됨)
            crop = v[b"right"] != v[b"top"]
        else:
            crop = (v[b"left"], v[b"top"], v[b"right"], v[b"bottom"]) != (b"0", b"0", dim.group(1), dim.group(2))
        if not crop:
            return m.group(0)
        count += 1
        swap = {b"right": v[b"top"], b"top": v[b"right"]}
        attrs = _CLIP_ATTR.sub(lambda a: a.group(1) + b'="' + swap.get(a.group(1), a.group(2)) + b'"', m.group(1))
        return m.group(0)[:m.start(1) - m.start(0)] + attrs + m.group(0)[m.end(1) - m.start(0):]

    return _IMG_CLIP.sub(fix, xml), count


def hwpx_for_2010(src: str, folder: str):
    """2010으로 열 HWPX의 imgClip을 2010 읽는 순서로 바꾼 사본 경로 — 필요 없거나 못 만들면 None(원본을 연다)."""
    import shutil
    import zipfile
    try:
        if not zipfile.is_zipfile(src):
            return None
        with zipfile.ZipFile(src) as z:
            names = z.namelist()
            if "version.xml" in names:
                app = _APP_VERSION.search(z.read("version.xml"))
                if app and int(app.group(1)) <= 8:
                    return None                     # 2010(이하)이 쓴 파일 — 이미 2010 순서
            patched = {}
            for n in names:
                if n.startswith("Contents/section") and n.endswith(".xml"):
                    xml, count = clips_for_2010(z.read(n))
                    if count:
                        patched[n] = xml
            if not patched:
                return None
            os.makedirs(folder, exist_ok=True)
            out = os.path.join(folder, os.path.basename(src))
            with zipfile.ZipFile(out, "w") as w:
                for info in z.infolist():          # mimetype(무압축)이 맨 앞 — 순서·압축 방식 그대로
                    zi = zipfile.ZipInfo(info.filename, info.date_time)
                    zi.compress_type = info.compress_type
                    zi.external_attr = info.external_attr
                    if info.filename in patched:
                        w.writestr(zi, patched[info.filename])
                    else:
                        with z.open(info) as s, w.open(zi, "w", force_zip64=info.file_size > 0x7FFF0000) as d:
                            shutil.copyfileobj(s, d, 1 << 20)
        return out
    except Exception:
        return None


def distiller_error(log_path: str) -> str:
    """Distiller .log의 첫 오류 줄(없으면 "")."""
    try:
        with open(log_path, "rb") as f:
            text = f.read(64 * 1024).decode("cp949", "replace")
    except OSError:
        return ""
    for line in text.splitlines():
        line = line.strip()
        if line and ("Error" in line or "error" in line or "오류" in line) and "ProductName" not in line:
            return line[:200]
    return ""


def place_pdf(tmp: str, target: str, taken: set) -> str:
    """다 만든 임시 PDF를 원본 옆 target으로 옮긴다 — 그사이 같은 이름이 생겼으면 덮어쓰지 않고 다음 이름.
    다른 드라이브면 같은 폴더에 숨은 이름으로 복사한 뒤 이름을 바꿔, 반쯤 복사된 PDF가 보이지 않게 한다.
    옮긴 경로를 돌려준다."""
    import shutil
    folder = os.path.dirname(target)
    same_drive = os.path.splitdrive(os.path.abspath(tmp))[0].lower() == os.path.splitdrive(folder)[0].lower()
    part = None
    if not same_drive:
        part = os.path.join(folder, f".~{os.getpid()}-{os.path.basename(tmp)}.part")
        shutil.copyfile(tmp, part)
    src = part or tmp
    try:
        for _ in range(100):
            try:
                os.rename(src, target)               # 있으면 실패(덮어쓰지 않음)
                break
            except FileExistsError:
                target = pdf_path(os.path.splitext(target)[0] + ".hwp", taken)
        else:
            raise PdfError("PDF 이름을 정하지 못했습니다")
    finally:
        if part:
            _remove(part)
    if part:
        _remove(tmp)
    return target


class _Distiller(threading.Thread):
    """인쇄가 끝난 PS를 차례로 PDF로 — 다음 문서를 인쇄하는 동안 함께 돈다.

    예전에는 한글이 Adobe PDF 프린터의 포트로 인쇄하고 PDF 경로를 Acrobat의 PrinterJobControl 레지스트리에
    `splwow64.exe:<사용자>`로 넣었다. 32비트 한글의 인쇄는 모두 splwow64.exe를 거치므로, 변환하는 동안
    사용자가 직접 한글에서 Adobe PDF로 인쇄하면 그 작업이 우리 경로를 가져가 PDF가 서로 바뀌었다
    (2026-12-10 실제로 일어남 — 항목은 한글이 쪽을 보내는 내내, 긴 문서는 수십 초 남아 있다).
    이제 한글은 파일로 인쇄하고(PS, 같은 드라이버·같은 DEVMODE) Distiller COM(PdfDistiller.FileToPDF)이
    joboptions와 함께 변환한다 — 레지스트리를 쓰지 않아 사용자의 인쇄와 섞일 수 없다. 실측(한글 2010,
    A4 86쪽 · 표지 · 195×263 112쪽): 예전 방식의 PDF와 쪽 크기·회전·글꼴·문서 정보가 같고 모든 쪽의
    렌더링이 픽셀 단위로 같다. PS는 큼(A4 86쪽 45MB) — 변환 즉시 지운다."""

    def __init__(self, batch):
        super().__init__(daemon=True)
        self.batch = batch
        self.queue = deque()
        self.current = None
        self.stopping = False

    def add(self, r):                              # batch.cv를 쥔 채로
        self.queue.append(r)
        self.batch.cv.notify_all()

    def stop(self):                                # batch.cv를 쥔 채로
        self.stopping = True
        self.batch.cv.notify_all()

    def run(self):
        import pythoncom
        import win32com.client.dynamic
        pythoncom.CoInitialize()
        dist = None
        b = self.batch
        try:
            while True:
                with b.cv:
                    while not self.queue and not self.stopping:
                        b.cv.wait(POLL)
                    if not self.queue:
                        return
                    r = self.queue.popleft()
                    if r.done:
                        self._clean(r)
                        continue
                    self.current = r
                pdf = os.path.splitext(r.ps)[0] + ".pdf"
                ok, error = False, ""
                r.pre = self._unxor(r) if b.hft else None
                try:
                    if dist is None:
                        dist = win32com.client.dynamic.Dispatch("PdfDistiller.PdfDistiller")
                        try:
                            dist.bShowWindow = 0
                        except Exception:
                            pass
                    ok = dist.FileToPDF(r.pre or r.ps, pdf, b.settings or "") == 1 and pdf_finished(pdf)
                    if not ok and r.pre:            # 바꾼 PS가 원인일 수도 — 원래 PS로 한 번 더
                        _remove(r.pre)
                        r.pre = None
                        _remove(pdf)
                        ok = dist.FileToPDF(r.ps, pdf, b.settings or "") == 1 and pdf_finished(pdf)
                except Exception as e:
                    dist = None
                    error = f"Acrobat Distiller를 쓸 수 없습니다 — {type(e).__name__}"
                if not ok and not error:
                    error = distiller_error(os.path.splitext(pdf)[0] + ".log") or "Acrobat Distiller가 PDF를 만들지 못했습니다"
                out, wrong = None, ""
                if ok:
                    pdf = self._stitch(dist, r, pdf)
                if ok:
                    # 판형 확인 — 드라이버가 다른 용지로 바꾼 PDF를 성공으로 넘기지 않는다(paper_plan).
                    # 다르면 PDF는 원본 옆에 남기되 실패로 알린다.
                    wrong = paper_mismatch(pdf, *r.paper) if r.paper else ""
                    try:
                        with b.taken_lock:
                            out = place_pdf(pdf, r.target, b.taken)
                    except Exception as e:
                        ok, error = False, f"PDF를 원본 옆에 저장하지 못했습니다 — {e}"
                with b.cv:
                    self.current = None
                    b.distilled(r, out if ok else None, error, wrong)
                self._clean(r)
        finally:
            dist = None
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    STITCH_TRIES = 3                    # 확인에 실패한 그림을 빼고 다시 합치는 횟수(첫 시도 포함)

    def _unxor(self, r):
        """2022 HFT 빠른 방식의 투명 비트맵 글자를 1차 변환 전에 색 마스크로(ps_stitch.unxor) → 바꾼 PS 경로
        또는 None(바꿀 것 없음·오류 — 원래 PS로). 바꾸는 동안 Distiller 멈춤 감시가 걸리지 않게 신호를 준다."""
        b = self.batch
        out = os.path.splitext(r.ps)[0] + PRE_SUFFIX + ".ps"

        def beat():
            b.dist_since = time.monotonic()
        try:
            import ps_stitch
            done, _left = ps_stitch.unxor(r.ps, out, beat)
        except Exception:
            done = 0
        beat()
        if done:
            return out
        _remove(out)
        return None

    def _stitch(self, dist, r, pdf: str) -> str:
        """한글이 띠로 나눠 보내 PDF에서 찢어진 그림만 PS에서 한 장으로 합쳐 다시 변환한다(ps_stitch).
        찢어진 그림이 없으면 아무것도 하지 않는다. 실패는 그림 단위로 건너뛴다(2026-12-14 — 예전엔 한 장이
        확인에 실패하면 그 문서의 합친 그림 전체를 버렸다: 194쪽 문서에서 멀쩡한 18장까지):
          * 합치다 오류가 난 그림 → 그 그림만 빼고 계속.
          * 확인에서 문제가 된 그림 → 그 그림을 빼고 다시 합쳐 다시 변환(STITCH_TRIES번까지).
          * Distiller가 합친 PS를 변환하지 못함 → JPEG 없이 한 번 더, 그래도 안 되면 1차 PDF.
          * 문서 전체 문제(쪽 수가 바뀜, 합치지 않은 쪽이 바뀜)나 그 밖의 오류 → 1차 PDF.
        빠진 그림은 1차 PDF 그대로(찢어진 채) 남고 파일은 늘 만들어진다."""
        b = self.batch
        base = os.path.splitext(r.ps)[0]
        out_ps, out_pdf = base + STITCH_SUFFIX + ".ps", base + STITCH_SUFFIX + ".pdf"

        def beat():                                 # 합치는 동안 Distiller 멈춤 감시가 걸리지 않게
            b.dist_since = time.monotonic()

        last = [0.0, ""]

        def step(what, done=0, total=0, pics=None, pics_total=None):
            # 화면: 찾는 중 n/N쪽 → 합치는 중(합친 그림 n / 찢어진 그림 N개) → 다시 변환 → 확인
            now = time.monotonic()
            if what == last[1] and done not in (0, total) and now - last[0] < 0.3:
                return
            last[0], last[1] = now, what
            extra = {} if pics_total is None else {"pics": pics, "picsTotal": pics_total}
            emit("stitching", index=r.index, step=what, done=done, total=total, **extra)

        skipped = {}                                # key → (쪽 0부터, 이유) — 찢어진 채로 둔 그림
        alpha_keys = set()                          # 투명 무늬(ps_stitch._dithers)의 key — 그림과 따로 알린다
        glyph_keys = set()                          # 2022의 HFT 글자(줄 _strokes · 투명 비트맵 _xors)의 key — 이것도 따로
        merged, result, fatal, jpeg = [], pdf, "", True
        try:
            import ps_stitch
            if b.alpha is None:                     # 투명을 넣을 PDF 설정 — 묶음에 한 번
                b.alpha = transparency_settings(b.settings, b.work_dir)
            alpha_opts, alpha_off = b.alpha
            try:                                    # 투명 그러데이션의 투명도는 PS에 없다 — 문서에서
                veils = ps_stitch.doc_gradients(r.src)
            except Exception:
                veils = []
            tries = 0
            while tries < self.STITCH_TRIES:
                tries += 1
                failed = []
                merged = ps_stitch.stitch(r.pre or r.ps, pdf, out_ps, beat, step, jpeg=jpeg,
                                          skip=set(skipped), failed=failed, alpha=alpha_off, veils=veils)
                for f in failed:
                    skipped[f["key"]] = (f["page"], f["reason"])
                    if f.get("alpha"):
                        alpha_keys.add(f["key"])
                    if f.get("glyph"):
                        glyph_keys.add(f["key"])
                alpha_keys.update(t["key"] for t in merged if t.get("alpha"))
                glyph_keys.update(t["key"] for t in merged if t.get("stroke") or t.get("xor"))
                if not merged:
                    break                           # 합칠 것이 없음(처음부터 없거나 모두 건너뜀)
                beat()
                step("distill")
                _remove(out_pdf)
                with_alpha = any(t.get("alpha") for t in merged)
                opts = alpha_opts if with_alpha else (b.settings or "")
                if not (dist.FileToPDF(out_ps, out_pdf, opts) == 1 and pdf_finished(out_pdf)):
                    why = distiller_error(base + STITCH_SUFFIX + ".log") or "Acrobat Distiller가 PDF를 만들지 못했습니다"
                    if with_alpha:                  # 투명이 원인일 수도 — 투명 없이 한 번 더(무늬는 그대로)
                        alpha_off = f"Distiller가 투명도를 받지 않음 ({why.strip('%[] ')})"
                        tries -= 1
                        continue
                    if jpeg:                        # JPEG 설정 바꾸기가 원인일 수도 — 없이 한 번 더
                        jpeg = False
                        continue
                    fatal = why
                    break
                beat()
                step("verify")
                fatal, bad = ps_stitch.check(pdf, out_pdf, merged)
                if fatal:
                    break
                if not bad:
                    result = out_pdf
                    break
                pages_of = {t["key"]: t["page"] for t in merged}
                for key, why in bad.items():
                    skipped[key] = (pages_of.get(key, key[0]), why)
            else:
                fatal = fatal or "다시 합쳐도 확인에 실패"
        except Exception as e:
            fatal = f"{type(e).__name__}: {e}"
        if result == pdf:                           # 1차 PDF 그대로 — 찢어진 그림 모두 그대로 남음
            for t in merged:
                skipped.setdefault(t["key"], (t["page"], ""))
            merged = []
        if not merged and not skipped and not fatal:
            return pdf                              # 찢어진 그림 없음
        grads = sum(1 for t in merged if t.get("grad"))      # 그러데이션 띠·동심원을 그림 한 장으로 바꾼 것
        alphas = sum(1 for t in merged if t.get("alpha"))    # 바둑판 무늬를 진짜 투명으로 바꾼 것
        glyphs = sum(1 for t in merged if t.get("stroke"))   # 줄로 그린 글자 덩어리를 경로 하나로 바꾼 것
        hft = sum(1 for t in merged if t.get("xor"))         # 투명 비트맵 글자(HftMode가 고른 방식) — 알리지 않음
        groups, pieces = len(merged) - grads - alphas - glyphs - hft, sum(t["pieces"] for t in merged)
        torn = {k: v for k, v in skipped.items() if k not in alpha_keys and k not in glyph_keys}
        flat = {k: v for k, v in skipped.items() if k in alpha_keys}
        lines = {k: v for k, v in skipped.items() if k in glyph_keys}

        def why(left):
            reasons = []
            for _, w in left.values():
                if w and w not in reasons:
                    reasons.append(w)
            return fatal or "; ".join(reasons[:3])

        # PDF 쪽 → 한글 쪽번호. 장수가 다르면(2022의 쪽 선택은 쪽번호가 찍힌 쪽만 인쇄) 짝을 모르므로 싣지 않는다.
        told = {t["page"] for t in merged} | {pg for pg, _ in skipped.values()}
        known = r.numbers if len(r.numbers) == (ps_pages(r.ps) or r.pages) else []
        emit("stitch", index=r.index, hangulPages={pg + 1: known[pg] for pg in sorted(told) if pg < len(known)},
             ok=bool(merged) and not fatal, groups=groups, grads=grads, alphas=alphas,
             pieces=pieces, pages=sorted({t["page"] + 1 for t in merged}),
             jpeg=sum(1 for t in merged if t.get("jpeg")),
             skipped=len(torn), skippedPages=sorted({pg + 1 for pg, _ in torn.values()}),
             message=why(torn) if torn or not flat else "",
             alphaSkipped=len(flat), alphaPages=sorted({pg + 1 for pg, _ in flat.values()}),
             alphaMessage=why(flat) if flat else "",
             glyphs=glyphs, glyphPages=sorted({t["page"] + 1 for t in merged if t.get("stroke")}),
             glyphSkipped=len(lines))
        return result

    @staticmethod
    def _clean(r):
        base = os.path.splitext(r.ps)[0]
        for b in (base, base + STITCH_SUFFIX, base + PRE_SUFFIX):
            for ext in (".ps", ".log", ".pdf"):
                _remove(b + ext)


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
    """Adobe PDF 인쇄 작업: id → (지금까지 보낸 쪽 수, 문서 이름)."""
    import win32print
    try:
        h = win32print.OpenPrinter(PRINTER)
        try:
            return {j["JobId"]: (j["TotalPages"], j["pDocument"] or "") for j in win32print.EnumJobs(h, 0, 999, 1)}
        finally:
            win32print.ClosePrinter(h)
    except Exception:
        return {}


def our_job(jobs: dict, before: set, src: str):
    """jobs 가운데 우리 인쇄 작업의 id — 인쇄 차례를 잡은 뒤 새로 생긴 작업 중 이름이 문서 파일 이름인 것
    (한글은 파일로 인쇄할 때 작업 이름을 파일 이름으로 단다 — 실측 2010 'a4.hwp'). 사용자가 그사이 직접
    인쇄한 작업도 같은 대기열에 들어오므로 '새로 생긴 작업'만으로 정하지 않는다. 없으면 None."""
    name = os.path.basename(src).casefold()
    stem = os.path.splitext(name)[0]
    mine = [j for j, (_n, doc) in jobs.items()
            if j not in before and doc.casefold() in (name, stem)]
    return min(mine) if mine else None


def ps_closed(path: str) -> bool:
    """인쇄가 PS 파일을 다 썼다: 있고, 쓰려고 연 곳이 없다(쓰기 공유를 막고 열어 봄 — 우리 작업 폴더의
    우리 파일이라 다른 프로그램에 영향 없음)."""
    if not os.path.isfile(path):
        return False
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = wt.HANDLE
    h = k32.CreateFileW(path, 0x80000000, 0x1, None, 3, 0, None)      # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING
    if h == wt.HANDLE(-1).value or not h:
        return False
    k32.CloseHandle(h)
    return True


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
    띄우므로 건드리지 않고, 혹시 걸려도 settle이 돌려줌). Adobe의 'Adobe PDF 작성 중' 창은 이제 사용자가 직접
    인쇄할 때만 뜨므로(우리는 파일로 인쇄 → _Distiller) 숨기지 않는다. 다른 프로그램 창의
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
            if title.startswith(HANGUL_PROGRESS) and pid in self.batch.pids:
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


def _page_count(hwp) -> int:
    """연 문서의 쪽 수(진행 표시용). 못 읽으면 0."""
    try:
        return max(0, int(hwp.PageCount))
    except Exception:
        return 0


PAGE_SCAN_LIMIT = 10                    # s — 쪽번호를 읽는 시간 상한(숨긴 창 실측: 쪽당 2 ms)


def _page_numbers(hwp, pid) -> list:
    """연 문서의 쪽마다 한글 쪽번호: [첫째 쪽의 번호, 둘째 쪽의 번호, …]. 끝까지 읽지 못하면 빈 목록.

    로그가 한글 쪽과 PDF 쪽을 함께 보여 주려면 둘의 대응표가 필요하다('새 번호로 시작'·구역 때문에
    문서마다 다르다). 캐럿을 한 쪽씩 넘기며 상태 줄의 쪽번호를 읽는다 — 2010·2022 모두 466쪽 1초 안팎.
    2010은 창이 보이면 쪽마다 다시 그려 30배 느리므로(182쪽 11.7 s → 0.4 s) 숨기고, 읽는 사이 다시
    뜨는 창도 숨긴다."""
    try:
        total = int(hwp.PageCount)
        info = hwp.XHwpDocuments.Active_XHwpDocument.XHwpDocumentInfo
        deadline = time.monotonic() + PAGE_SCAN_LIMIT
        numbers = []
        hwp.SetPos(0, 0, 0)
        while True:
            if int(info.CurrentPage) != len(numbers) or time.monotonic() > deadline:
                return []
            if len(numbers) % 10 == 0:
                _keep_hidden(hwp, pid)
            numbers.append(int(hwp.KeyIndicator()[3]))
            if len(numbers) >= total:
                return numbers
            hwp.HAction.Run("MovePageDown")
    except Exception:
        return []


class _Worker:
    """숨긴 한글 하나 — 묶음의 파일을 하나씩 가져가 변환."""

    def __init__(self, batch):
        self.batch = batch
        self.busy = False
        self.launching = False
        self.since = 0.0
        self.sample = None
        self.jobs_before = set()
        self.job_id = None                  # 지금 인쇄 중인 우리 작업(our_job)
        self.pid = None
        self.current = None
        self.abandoned = False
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
        copy = None
        if self.batch.engine.get("major") == 8:          # .hwp라도 내용이 HWPX(zip)일 수 있다
            copy = hwpx_for_2010(r.src, os.path.join(self.batch.work_dir, f"x{r.index}-{r.tries}"))
        try:
            self._print(hwp, r, copy or r.src)
        finally:
            if copy:
                _remove(copy)
                try:
                    os.rmdir(os.path.dirname(copy))
                except OSError:
                    pass

    def _print(self, hwp, r: Result, path: str):
        self._busy()
        if not hwp.Open(path, "", OPEN_ARG):
            raise PdfError("한글이 파일을 열지 못했습니다")

        act = hwp.CreateAction("PageSetup")
        ps = act.CreateSet()
        act.GetDefault(ps)
        page = ps.Item("PageDef")
        page_w, page_h = int(page.Item("PaperWidth")), int(page.Item("PaperHeight"))
        # PaperWidth/Height는 용지 자체(세로로 놓은 크기)이고 방향은 Landscape(1 = 가로)가 따로 정한다:
        # 196×266 + 가로 = 보이는 쪽 266×196. 무시하면 세로 판형으로 찍혀 오른쪽이 잘린다(2026-12-16 실제 사고).
        if int(page.Item("Landscape") or 0):
            page_w, page_h = page_h, page_w
        r.paper = (page_w, page_h)
        self.batch.opened(self, r, _page_count(hwp))

        page_range = self.batch.range
        pr = hwp.HParameterSet.HPrint
        hwp.HAction.GetDefault("Print", pr.HSet)
        pr.PrinterName = PRINTER
        if page_range:                                  # 한글 인쇄의 '일부분' — 쪽번호 기준(PAGE_RANGE 참고)
            first, last = page_range
            pr.Range = PAGE_RANGE_CUSTOM
            pr.RangeCustom = str(first) if first == last else f"{first}-{last}"
        else:
            pr.Range = 0
        pr.NumCopy = 1
        # 파일로 인쇄(PostScript) — PDF는 _Distiller가 만든다. Adobe PDF 포트·PrinterJobControl을 거치지
        # 않으므로 사용자가 그사이 직접 하는 Adobe PDF 인쇄와 섞이지 않는다.
        r.ps = os.path.join(self.batch.work_dir, f"{r.index}-{r.tries}.ps")
        _remove(r.ps)
        pr.PrintToFile = 1
        pr.FileName = r.ps

        self._idle()
        self.batch.claim_job(self, r)
        try:
            self._busy()
            pr.PrinterPaperWidth, pr.PrinterPaperLength, pr.PrinterPaperSize = paper_plan(page_w, page_h)
            ok = hwp.HAction.Execute("Print", pr.HSet)
        finally:
            self._idle()
            drained = self.batch.end_job(self, r)
        if not ok:
            raise PdfError("한글에서 인쇄하지 못했습니다")
        printed = None
        if page_range:
            printed = ps_pages(r.ps) if drained else None
            if drained is None or printed == 0:         # 그 쪽번호인 쪽이 없다 — 한글은 아무것도 인쇄하지 않음
                r.pages = 0                             # opened가 알린 어림값(입력한 쪽 수)을 거둔다
                emit("pages", index=r.index, pages=0)
                hint = " (한글 2022는 쪽번호가 찍힌 쪽만)" if self.batch.engine.get("major") == 12 else ""
                raise PdfError(f"한글 쪽번호 {range_text(page_range)}인 쪽이 없습니다{hint}")
        if not drained:
            raise PdfError("인쇄 작업이 끝나지 않았습니다")
        if not os.path.isfile(r.ps) or os.path.getsize(r.ps) == 0:
            raise PdfError("한글이 인쇄 파일을 만들지 못했습니다")
        self._busy()
        numbers = _page_numbers(hwp, self.pid)          # 인쇄 차례는 이미 넘겼다 — 다음 문서를 막지 않는다
        if page_range:                                  # PDF에는 그 쪽번호인 쪽만 문서 순서대로 들어 있다
            numbers = [n for n in numbers if page_range[0] <= n <= page_range[1]]
        r.numbers = numbers
        self._idle()
        self.batch.printed(self, r, printed)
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

    def __init__(self, results: list, engine: dict, cancel: threading.Event, cancel_file: str, settings,
                 work_dir: str, taken: set):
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
        self.settings = settings                # .joboptions (경성인쇄용 등) — Distiller에 그대로
        self.alpha = None                       # (투명을 넣은 PS용 .joboptions 또는 None, 못 쓰는 이유) — 처음 쓸 때
        self.work_dir = work_dir                # PS·임시 PDF
        self.taken = taken                      # 이 묶음이 고른 PDF 이름(place_pdf가 이어 씀)
        self.taken_lock = threading.Lock()
        self.distiller = _Distiller(self)
        self.hft = False                        # convert_many가 정함(HftMode.on)
        self.range = None                       # 변환할 쪽번호 (처음, 끝) — None이면 문서 전체(convert_many가 정함)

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
             out=r.out or "", size=size, error=r.error, pages=r.pages, done=self.reported, total=self.total)

    def distilled(self, r: Result, out, error: str, wrong: str):
        """_Distiller가 한 문서를 끝냈다(out = 원본 옆으로 옮긴 PDF, 못 만들었으면 None)."""
        self.dist_since = time.monotonic()
        if r.done:                              # 그사이 취소·멈춤으로 이미 알림
            return
        if out is None:
            self._rejected(r, error)
        elif wrong:
            r.error = f"{wrong} ({os.path.basename(out)}은 쓰지 마세요)"
            self._report(r)
        else:
            r.out = out
            self._report(r)

    def _progress(self):
        """인쇄 중인 문서가 대기열로 보낸 쪽 수 — 한글의 '인쇄 중' 창 대신(그 창은 숨김). 실측: 86쪽
        문서에서 대기열 작업의 TotalPages가 한글이 쪽을 보낼 때마다 1 → 86으로 오르고, 그 시간이
        변환의 대부분(38초 중 36초)이며 Distiller는 그 뒤 1~2초."""
        w = self.job_owner
        r = w.current if w is not None and not w.abandoned else None
        if r is None or r.done or r.printed is not None:
            return
        jobs = _jobs()
        if w.job_id is None:
            w.job_id = our_job(jobs, w.jobs_before, r.src)
        sent = jobs[w.job_id][0] if w.job_id in jobs else 0
        if r.pages:
            sent = min(sent, r.pages)
        if sent > r.sent:
            r.sent = sent
            emit("printing", index=r.index, page=sent, pages=r.pages)

    def _fail(self, r: Result, message: str):
        if not r.done:
            r.error = message
            self._report(r)

    def _check(self, worker):
        if worker.abandoned:
            raise _Abandoned

    def _release_job(self):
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
            if w.job_id is None and w.current is not None:
                w.job_id = our_job(_jobs(), w.jobs_before, w.current.src)
            if w.job_id is not None:
                _delete_jobs({w.job_id})            # 우리 것만 — 사용자가 직접 보낸 인쇄는 건드리지 않는다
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
            if ours and w.job_id is None and w.current is not None:
                w.job_id = our_job(jobs, w.jobs_before, w.current.src)
            sample["pages"] = jobs.get(w.job_id, (0, ""))[0] if ours else 0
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

    def _rejected(self, r: Result, error: str):
        """PDF를 못 만들었다 — 한 번 더 인쇄하고, 그래도 안 되면 실패."""
        if r.tries < RETRIES and not self.cancel.is_set():
            r.tries += 1
            r.printed = None
            r.sent = -1
            self.queue.appendleft(r)
            if not any(w.thread.is_alive() and not w.abandoned for w in self.workers):
                self._start()
        else:
            self._fail(r, f"Adobe PDF 변환 오류 — {error}")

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

    def opened(self, worker, r: Result, pages: int):
        with self.cv:
            self._check(worker)
            if self.range:
                # 인쇄할 쪽 수는 인쇄해 봐야 안다(같은 쪽번호가 여러 곳일 수 있음) — 그때까지는 입력한 쪽 수로
                first, last = self.range
                pages = min(last - first + 1, pages) if pages else last - first + 1
            r.pages = pages
            emit("pages", index=r.index, pages=pages)

    def printed(self, worker, r: Result, pages=None):
        """한글이 인쇄를 마쳤다. pages = 쪽 선택일 때 실제로 인쇄한 쪽 수(PS의 %%Pages), 모르면 None."""
        with self.cv:
            self._check(worker)
            r.printed = self.dist_since = time.monotonic()
            if self.range and pages:
                first, last = self.range
                asked = last - first + 1
                if pages != asked and not r.range_noted:
                    r.range_noted = True
                    emit("range", index=r.index, pages=pages, asked=asked, text=range_text(self.range))
                if pages != r.pages:
                    r.pages = pages
                    emit("pages", index=r.index, pages=pages)
            if r.pages and r.sent < r.pages:
                r.sent = r.pages
                emit("printing", index=r.index, page=r.pages, pages=r.pages)
            emit("printed", index=r.index)
            self.distiller.add(r)

    def claim_job(self, worker, r: Result):
        with self.cv:
            while True:
                self._check(worker)
                if self.cancel.is_set():
                    raise PdfError("취소되었습니다")
                if self.job_owner is None:
                    break
                self.cv.wait(POLL)
            worker.jobs_before = set(_jobs())
            worker.job_id = None
            self.job_owner = worker
            r.sent = 0
            emit("printing", index=r.index, page=0, pages=r.pages)

    def end_job(self, worker, r: Result):
        """인쇄 호출이 돌아왔다 — PS 파일이 다 쓰일 때까지(ps_closed, 우리 대기열 작업도 끝남) 기다렸다가 인쇄
        차례를 놓는다(다음 문서가 용지 FORM을 바꾸기 전에). 다 쓰였으면 True. 끝나지 않으면 우리 작업만
        대기열에서 지운다(False). 쪽 선택에서 한글이 아무것도 인쇄하지 않았으면 None — 그 쪽번호인 쪽이
        없으면 한글은 성공을 돌려주고 작업을 만들지 않는다(PAGE_RANGE). 새 작업도 PS도 없을 때만 그렇게 본다:
        작업이 잠깐 생겼다 끝났으면 PS가 남고, 사용자가 그사이 보낸 인쇄가 있으면 원래대로 기다린다."""
        start = time.monotonic()
        until = start + SPOOL_DRAIN
        while True:
            with self.cv:
                self._check(worker)
                if self.job_owner is not worker:
                    return True
                jobs = _jobs()
                if worker.job_id is None:
                    worker.job_id = our_job(jobs, worker.jobs_before, r.src)
                queued = worker.job_id in jobs
                if (not queued and ps_closed(r.ps)) or time.monotonic() > until:
                    if queued:
                        _delete_jobs({worker.job_id})
                    self._release_job()
                    return not queued and ps_closed(r.ps)
                if (self.range and time.monotonic() - start > EMPTY_GRACE
                        and not set(jobs) - worker.jobs_before and not os.path.exists(r.ps)):
                    self._release_job()
                    return None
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
        self.distiller.start()
        try:
            self._watch()
        finally:
            with self.cv:
                self.distiller.stop()
            if self.distiller.current is None:
                self.distiller.join(5)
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
            next_stall = next_progress = 0.0
            try:
                while True:
                    now = time.monotonic()
                    if self.cancel_file and not self.cancel.is_set() and os.path.exists(self.cancel_file):
                        self.cancel.set()
                    if now >= next_stall:
                        next_stall = now + STALL_POLL
                        self._check_stalls(now)
                    if now >= next_progress:
                        next_progress = now + PROGRESS_POLL
                        self._progress()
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
                            # 인쇄는 끝났지만 Distiller가 아직 만드는 PDF는 마저 기다린다(취소 유예 안에서)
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


def convert_many(files: list, engine: dict, cancel_file: str = "", hft: bool = False, page_range=None) -> list:
    """page_range = 변환할 쪽번호 (처음, 끝) — 모든 문서에 같이, None이면 문서 전체."""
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
            elif info["format"] == "hwpx" and engine["id"] == "2007":
                # 2007은 HWPX를 모른다 — 열라고 하면 ZIP 바이트를 글자로 읽어 수백 쪽짜리 깨진 PDF가 나온다
                # (2026-12-16 실측: 3쪽 문서가 623쪽). 이름이 .hwp여도 내용이 HWPX면 같다.
                r.error = "한글 2007은 HWPX 문서를 열 수 없습니다 (2010 · 2022로 변환하세요)"
        results.append(r)
    for r in results:
        if not r.error:
            r.target = pdf_path(r.src, taken, range_prefix(page_range))
    try:
        settings = pdf_settings()
    except Exception:
        settings = None
    work_dir = make_work_dir(cancel_file)
    batch = _Batch(results, engine, threading.Event(), cancel_file, settings, work_dir, taken)
    batch.hft = hft                             # 2022 HFT 빠른 방식이 켜짐 — 1차 변환 전에 글자를 바꾼다
    batch.range = page_range
    try:
        batch.run()
    finally:
        if not cancel_file:                     # 스스로 만든 임시 폴더(서버 작업 폴더는 서버가 지움)
            import shutil
            shutil.rmtree(work_dir, ignore_errors=True)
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
    try:
        page_range = parse_range(job.get("range"))
    except (TypeError, ValueError, AttributeError):
        emit("error", error="변환할 쪽번호가 올바르지 않습니다")
        return 1
    version = str(job.get("version") or "2010")
    engine = next((v for v in hangul_versions() if v["id"] == version), None)
    if engine is None or not engine["installed"]:
        emit("error", error=f"이 PC에 한글 {version}이(가) 없습니다")
        return 1
    if not has_printer():
        emit("error", error="Adobe PDF 프린터가 없습니다 (Acrobat이 설치된 PC에서만 변환할 수 있습니다)")
        return 1
    if not has_distiller():
        emit("error", error="Acrobat Distiller가 없습니다 (Acrobat Pro/Standard가 설치된 PC에서만 변환할 수 있습니다)")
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
            with HftMode(engine["major"]) as hm:
                if hm.message:
                    emit("warn", message=f"한글 2022 HFT 인쇄 방식을 바꾸지 못함 — 느리게 변환 ({hm.message})")
                results = convert_many(files, engine, cancel_file, hft=hm.on, page_range=page_range)
            if hm.restore_failed:
                emit("warn", message="한글 2022 HFT 인쇄 설정을 원래대로 되돌리지 못함 — 다음 변환 때 되돌림")
    if fm.restore_failed:
        emit("warn", message="Adobe PDF 트루타입 옵션을 원래대로 되돌리지 못함 — 다음 변환 때 되돌림")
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

    지금은 그런 항목을 쓰지 않는다(_Distiller). v1.4.1까지의 방식이 강제 종료로 남긴 것을 위해 둔다.
    지우는 것은 그때 쓰던 이름(`<프로그램>:<사용자>` 하위 키와 프로그램 전체 경로 값)뿐이고,
    그중에서도 변환한 문서가 있던 폴더의 .pdf를 가리키는 것만이다. 같은 키에 Acrobat이 쌓아 두는
    다른 값(작업 번호 ↔ PDF 경로 기록 등)은 건드리지 않는다."""
    FontMode.recover()
    HftMode.recover()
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
