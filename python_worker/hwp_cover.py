# -*- coding: utf-8 -*-
"""표지 제작 — 책등(세네카) 폭에 맞춘 무선제본 표지 한글 파일을 만듭니다.

KS-AutoCover(cover.py, 2026-11-13 한글 2010 실측)의 로직을 그대로 옮겨 왔습니다. 한글은 띄우지
않습니다 — 표지 원본(resources/cover/templates/*.hwp)의 본문 레코드에서 고정 길이 숫자만 바꿉니다.

원본은 HWP 5.0 문서(OLE 복합 파일)이고 `BodyText/Section0` 스트림은 raw-deflate 레코드 목록입니다.
원본마다 한 쪽에 7열 표 하나가 있고 가운데(3번) 열이 책등(10mm = 2834 HWPUNIT, 한글이 내림하므로
`mm_to_units`도 내림)입니다. 책등을 바꾸면 같은 차이를 다음에 더합니다(모두 고정 길이라 제자리에서
고치고 다시 직렬화하지 않음 — 책등 10mm면 원본과 바이트 단위로 같음):
  1. 편집 용지 폭(PAGE_DEF)
  2. 표 폭(CTRL_HEADER 'tbl ', 오프셋 16)
  3. 책등 열 모든 셀의 두 너비(LIST_HEADER, 오프셋 16·34)
  4. 쪽 문단과 가로쓰기 책등 셀의 줄 너비 캐시(PARA_LINE_SEG, 36바이트 항목마다 오프셋 28).
     세로쓰기 셀(속성 0~2비트 ≠ 0)은 줄이 셀 높이 방향이라 그대로 둡니다.
스트림은 압축 크기가 바뀌므로 Windows 자체 복합 파일 구현(pythoncom StgOpenStorage → CreateStream)으로
다시 씁니다. 스트림은 Stat 대신 끝까지 읽습니다(Stat은 시간 필드 때문에 win32timezone을 끌어옴).

클립보드: KS-AutoCover와 같이 파일을 **잘라내기**(Preferred DropEffect = 이동)로 올립니다. 그래서
탐색기에서 Ctrl+V 하면 파일이 작업 폴더에서 옮겨 가고, 파일이 사라진 것으로 붙여넣기를 알아챕니다
(서버 api-modules/cover.ts). 이 워커는 곧 끝나지만 클립보드에 넘긴 데이터는 시스템이 가지므로 남습니다.
붙여넣기 감시용으로 파일 경로를 담은 사용자 형식(COVER_CLIP_FORMAT)도 함께 올립니다.

원고 넣기(파일 드래그): 원고 한글 파일의 첫 쪽을 앞면에 넣습니다 — 아래 "원고 1쪽 → 앞면 글상자" 참고.

명령:
  hwp_worker.exe --cover-info  <job.json>  {"templates": [경로, ...]}                        → coverInfo
  hwp_worker.exe --cover-probe <job.json>  {"path"}                                          → coverProbe
  hwp_worker.exe --cover-make  <job.json>  {"template", "spine", "output", "clipboard",
                                            "manuscript"(선택), "workDir"(선택)}             → coverMade
"""

import json
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import time
import zipfile
import zlib

COVER_CLIP_FORMAT = "KS-Works-Utility Cover"     # 클립보드의 표지 표시(서버가 이 형식으로 확인)

# 1 HWPUNIT = 1/7200 inch. 한글은 10mm를 2834로(내림) 저장한다.
UNITS_PER_INCH = 7200
MAX_SPINE_MM = 999


def mm_to_units(mm: int) -> int:
    return mm * UNITS_PER_INCH * 10 // 254


def units_to_mm(units: int) -> float:
    return units * 25.4 / UNITS_PER_INCH


# ─────────────────────────────────────────
# HWP 레코드
# ─────────────────────────────────────────

TAG_PARA_LINE_SEG = 69
TAG_CTRL_HEADER = 71
TAG_LIST_HEADER = 72
TAG_PAGE_DEF = 73
TAG_TABLE = 77
CTRL_TABLE = b" lbt"            # 'tbl '를 저장된 그대로(리틀 엔디언)

TBL_WIDTH = 16                  # CTRL_HEADER 'tbl ': id, attr, y, x, width, height …
CELL_FLAGS, CELL_COL = 4, 8
CELL_WIDTH, CELL_TEXT_WIDTH = 16, 34     # 셀의 LIST_HEADER
CELL_MIN_LEN = 38
SEG_LEN, SEG_WIDTH = 36, 28     # PARA_LINE_SEG: 줄마다 36바이트
SEG_SLACK = 16                  # 줄 너비 캐시 = 셀(쪽) 폭 − 반올림 몇 단위
VERTICAL_TEXT = 0x7             # LIST_HEADER 속성 0~2비트: 0 = 가로쓰기

FILE_COMPRESSED, FILE_ENCRYPTED = 0x1, 0x2
SIGNATURE = b"HWP Document File"

STGM_READ, STGM_READWRITE = 0x0, 0x2
STGM_SHARE_EXCLUSIVE, STGM_SHARE_DENY_WRITE = 0x10, 0x20
STGM_CREATE = 0x1000
BODY, SECTION = "BodyText", "Section0"


class TemplateError(Exception):
    """이 프로그램이 고칠 수 있는 표지 원본이 아닙니다(메시지는 그대로 사용자에게 보임)."""


class Layout:
    """구역 스트림 안에서 고칠 숫자들의 위치(바이트 오프셋)와 지금 값."""

    def __init__(self, page_w, page_h, spine_w, page_w_at, table_w_at, cell_w_at, seg_w_at):
        self.page_w, self.page_h, self.spine_w = page_w, page_h, spine_w
        self.page_w_at, self.table_w_at = page_w_at, table_w_at
        self.cell_w_at, self.seg_w_at = tuple(cell_w_at), tuple(seg_w_at)

    @property
    def base_mm(self) -> int:
        """책등을 뺀 편집 용지 폭(mm, 210-297이면 436)."""
        return round(units_to_mm(self.page_w - self.spine_w))

    @property
    def height_mm(self) -> int:
        return round(units_to_mm(self.page_h))

    @property
    def spine_mm(self) -> int:
        return round(units_to_mm(self.spine_w))


def _records(data: bytes):
    """레코드마다 (태그, 수준, 본문 시작, 크기)."""
    pos, end = 0, len(data)
    while pos < end:
        if pos + 4 > end:
            raise TemplateError("레코드가 잘렸습니다")
        (head,) = struct.unpack_from("<I", data, pos)
        pos += 4
        tag, level, size = head & 0x3FF, (head >> 10) & 0x3FF, head >> 20
        if size == 0xFFF:
            (size,) = struct.unpack_from("<I", data, pos)
            pos += 4
        if pos + size > end:
            raise TemplateError("레코드가 잘렸습니다")
        yield tag, level, pos, size
        pos += size


def _u32(data: bytes, at: int) -> int:
    return struct.unpack_from("<I", data, at)[0]


def _seg_widths(size: int, at: int) -> list:
    return [at + i + SEG_WIDTH for i in range(0, size - SEG_LEN + 1, SEG_LEN)]


def find_layout(section: bytes) -> Layout:
    """구역에서 편집 용지, 표, 책등 열을 찾습니다."""
    page_at = table_at = None
    table_level = cols = -1
    page_segs = []
    cells = []
    for tag, level, at, size in _records(section):
        if tag == TAG_PAGE_DEF and page_at is None and size >= 8:
            page_at = at
        elif tag == TAG_CTRL_HEADER and level == 1 and section[at:at + 4] == CTRL_TABLE:
            if table_at is not None:
                raise TemplateError("표가 2개 이상입니다")
            table_at, table_level = at, level
        elif tag == TAG_TABLE and level == table_level + 1 and cols < 0:
            cols = struct.unpack_from("<H", section, at + 6)[0]
        elif tag == TAG_LIST_HEADER and table_at is not None and level == table_level + 1 \
                and size >= CELL_MIN_LEN:
            col, _row, colspan = struct.unpack_from("<3H", section, at + CELL_COL)
            cells.append({
                "at": at, "col": col, "colspan": colspan,
                "width": _u32(section, at + CELL_WIDTH),
                "vertical": bool(_u32(section, at + CELL_FLAGS) & VERTICAL_TEXT),
                "segs": [],
            })
        elif tag == TAG_PARA_LINE_SEG:
            if level == 1 and not cells:
                page_segs += _seg_widths(size, at)
            elif cells and level == table_level + 2:
                cells[-1]["segs"] += _seg_widths(size, at)
    if page_at is None:
        raise TemplateError("편집 용지 정보를 찾을 수 없습니다")
    if table_at is None or cols < 0:
        raise TemplateError("표를 찾을 수 없습니다")
    if cols % 2 == 0:
        raise TemplateError(f"표의 열이 {cols}개 — 가운데 책등 열을 정할 수 없습니다")

    spine_col = cols // 2
    on_spine = [c for c in cells if c["col"] <= spine_col < c["col"] + c["colspan"]]
    widths = {c["width"] for c in on_spine if c["colspan"] == 1}
    if len(widths) != 1:
        raise TemplateError("책등 열의 셀 너비가 서로 다릅니다" if widths else "책등 열을 찾을 수 없습니다")
    spine_w = widths.pop()
    page_w = _u32(section, page_at)

    cell_w_at = []
    seg_w_at = [a for a in page_segs if page_w - SEG_SLACK <= _u32(section, a) <= page_w]
    for c in on_spine:
        cell_w_at += [c["at"] + CELL_WIDTH, c["at"] + CELL_TEXT_WIDTH]
        if not c["vertical"]:
            seg_w_at += [a for a in c["segs"]
                         if c["width"] - SEG_SLACK <= _u32(section, a) <= c["width"]]
    return Layout(page_w=page_w, page_h=_u32(section, page_at + 4), spine_w=spine_w,
                  page_w_at=page_at, table_w_at=table_at + TBL_WIDTH,
                  cell_w_at=cell_w_at, seg_w_at=seg_w_at)


def resize_spine(section: bytes, spine: int) -> bytes:
    """책등 열을 spine mm로 넓히고(좁히고) 쪽·표·줄 너비 캐시도 같은 만큼 바꾼 구역."""
    if spine < 1:
        raise ValueError("책등은 1mm 이상이어야 합니다")
    lay = find_layout(section)
    delta = mm_to_units(spine) - lay.spine_w
    out = bytearray(section)
    for at in (lay.page_w_at, lay.table_w_at, *lay.cell_w_at, *lay.seg_w_at):
        struct.pack_into("<I", out, at, max(1, _u32(section, at) + delta))
    return bytes(out)


# ─────────────────────────────────────────
# 복합 파일
# ─────────────────────────────────────────

def _read_all(stream) -> bytes:
    chunks = []
    while True:
        chunk = stream.Read(65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def read_section(path: str):
    """(BodyText/Section0의 레코드, 압축 저장 여부)."""
    import pythoncom
    name = os.path.basename(path)
    stg = body = None
    try:
        stg = pythoncom.StgOpenStorage(path, None, STGM_READ | STGM_SHARE_DENY_WRITE, None, 0)
        header = _read_all(stg.OpenStream("FileHeader", None, STGM_READ | STGM_SHARE_EXCLUSIVE, 0))
        body = stg.OpenStorage(BODY, None, STGM_READ | STGM_SHARE_EXCLUSIVE, None, 0)
        raw = _read_all(body.OpenStream(SECTION, None, STGM_READ | STGM_SHARE_EXCLUSIVE, 0))
    except pythoncom.com_error as e:
        raise TemplateError(f"한글 파일을 읽을 수 없습니다: {name} ({e.strerror})") from e
    finally:
        body = stg = None                       # 파일 닫기
    if not header.startswith(SIGNATURE) or len(header) < 40:
        raise TemplateError(f"한글(HWP 5.0) 파일이 아닙니다: {name}")
    flags = _u32(header, 36)
    if flags & FILE_ENCRYPTED:
        raise TemplateError(f"암호가 걸린 파일입니다: {name}")
    compressed = bool(flags & FILE_COMPRESSED)
    try:
        return (zlib.decompress(raw, -15) if compressed else raw), compressed
    except zlib.error as e:
        raise TemplateError(f"본문을 풀 수 없습니다: {name}") from e


def _write_section(path: str, section: bytes, compressed: bool) -> None:
    import pythoncom
    if compressed:
        packer = zlib.compressobj(9, zlib.DEFLATED, -15)
        section = packer.compress(section) + packer.flush()
    mode = STGM_READWRITE | STGM_SHARE_EXCLUSIVE
    stg = body = stream = None
    try:
        stg = pythoncom.StgOpenStorage(path, None, mode, None, 0)
        body = stg.OpenStorage(BODY, None, mode, None, 0)
        stream = body.CreateStream(SECTION, mode | STGM_CREATE, 0, 0)    # 예전 스트림을 갈아 끼움
        stream.Write(section)
    finally:
        stream = body = stg = None              # 기록하고 파일 닫기


def read_docinfo(path: str) -> bytes:
    """DocInfo 레코드(압축이면 푼 것)."""
    import pythoncom
    stg = None
    try:
        stg = pythoncom.StgOpenStorage(path, None, STGM_READ | STGM_SHARE_DENY_WRITE, None, 0)
        header = _read_all(stg.OpenStream("FileHeader", None, STGM_READ | STGM_SHARE_EXCLUSIVE, 0))
        raw = _read_all(stg.OpenStream("DocInfo", None, STGM_READ | STGM_SHARE_EXCLUSIVE, 0))
    except pythoncom.com_error as e:
        raise TemplateError(f"한글 파일을 읽을 수 없습니다: {os.path.basename(path)} ({e.strerror})") from e
    finally:
        stg = None
    return zlib.decompress(raw, -15) if _u32(header, 36) & FILE_COMPRESSED else raw


def template_layout(path: str) -> Layout:
    return find_layout(read_section(path)[0])


def make_cover(template: str, out: str, spine: int) -> str:
    """template을 out으로 복사하고 책등을 spine mm로. 실패하면 만들다 만 파일을 남기지 않습니다."""
    if not 1 <= spine <= MAX_SPINE_MM:
        raise ValueError(f"책등 {spine}mm는 만들 수 없습니다")
    section, compressed = read_section(template)
    resized = resize_spine(section, spine)
    shutil.copyfile(template, out)
    try:
        _write_section(out, resized, compressed)
    except BaseException:
        try:
            os.remove(out)
        except OSError:
            pass
        raise
    return out


# ─────────────────────────────────────────
# 클립보드 (잘라내기로 올림)
# ─────────────────────────────────────────

def put_on_clipboard(path: str) -> None:
    """파일을 탐색기 '잘라내기'와 같은 형태로 클립보드에 올립니다.

    CF_HDROP(파일 목록) + Preferred DropEffect = 2(이동) + 표지 표시(COVER_CLIP_FORMAT, 경로).
    다른 프로그램이 클립보드를 잠깐 쥐고 있을 수 있어 몇 번 다시 시도합니다."""
    import pywintypes
    import win32clipboard
    import win32con

    path = os.path.abspath(path)
    # DROPFILES: pFiles(=20), pt.x, pt.y, fNC, fWide(=1) + 이중 NUL로 끝나는 UTF-16 목록
    drop = struct.pack("<IiiII", 20, 0, 0, 0, 1) + (path + "\0\0").encode("utf-16-le")
    effect = win32clipboard.RegisterClipboardFormat("Preferred DropEffect")
    mark = win32clipboard.RegisterClipboardFormat(COVER_CLIP_FORMAT)
    for attempt in range(40):
        try:
            win32clipboard.OpenClipboard()
            break
        except pywintypes.error:
            if attempt == 39:
                raise RuntimeError("다른 프로그램이 클립보드를 쓰고 있습니다")
            time.sleep(0.05)
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_HDROP, drop)
        win32clipboard.SetClipboardData(effect, struct.pack("<I", 2))       # DROPEFFECT_MOVE
        win32clipboard.SetClipboardData(mark, path.encode("utf-16-le"))
    finally:
        win32clipboard.CloseClipboard()


# ─────────────────────────────────────────
# 원고 1쪽 → 앞면 글상자
# ─────────────────────────────────────────
#
# 사용자가 손으로 하던 일(샘플 '표지생성 1페이지 샘플', 한글 2010): 원고 첫 쪽 내용을 통째로
# 글상자에 넣고, 그 글상자를 표지 앞면 셀에 글자처럼 취급으로 넣는다. 글상자 = 원고 용지 크기,
# 선·채우기 없음, 안 여백 = 원고의 용지 여백(위 = 위쪽 + 머리말, 아래 = 아래쪽 + 꼬리말), 세로 위
# 정렬. 원고와 조금도 달라지면 안 된다(글자·문단 모양, 간격, 모든 항목의 위치).
#
#  1. 빈 글상자는 바이너리로 앞면 셀에 넣는다(샘플의 레코드에서 크기·여백만 바꿈).
#  2. 숨긴 한글로 원고 사본을 열어 물리 2쪽 시작부터 끝까지 지우고 저장 → 1쪽만 남은 문서.
#     2쪽 시작은 문단을 넘기며 XHwpDocumentInfo.CurrentPage로 찾는다(쪽 '찾아가기'는 인쇄 번호라
#     새 번호로 시작이 있으면 엉뚱한 쪽으로 감 — 실측).
#  3. 표지를 열어 글상자 안에 그 문서를 끼워 넣는다(KeepSection 0, 글자·문단 모양·스타일 유지).
#     - 끼워 넣은 문서 끝의 빈 문단(잘라 낸 자리)은 DeleteBack으로 지운다. 그 문단에 쪽 나누기가
#       있으면 첫 DeleteBack은 쪽 나누기만 지운다(실측) — 문단이 줄 때까지 되풀이.
#     - 남는 문단 표시는 글상자의 빈 문단 것이라, 넣기 전에 그 문단에 원고 1쪽 마지막 문단의
#       글자·문단 모양을 입혀 둔다(안 하면 마지막 줄이 1pt·9pt로 바뀌어 글상자가 늘어남 — 실측).
#     - 글상자로 들어온 단·머리말·꼬리말·쪽 번호·감추기·새 번호 컨트롤은 지운다(구역은 한글이
#       뺀다). 사용자가 손으로 만든 샘플과 같다.
#  4. 떠 있는 개체: 글상자 안에서는 한글이 세로 기준을 문단, 가로 기준을 단으로 바꾸고 '본문 영역
#     으로 제한'을 켠다(오프셋은 0이 되거나 그대로). 실측한 규칙으로 원래 자리에 되돌린다:
#     - 세로가 문단: 원래 오프셋·정렬로 되돌린다(문단 위치가 원고와 같으므로 맞음). 가로가 종이·쪽
#       이었으면 단 기준으로 (원래 x − 왼쪽 여백)(음수 가능 — 가로는 제한되지 않음).
#     - 세로가 종이·쪽, 또는 문단인데 원래 본문 밖으로 나가 있던 것: 제한을 끄면 종이 기준이 **표지
#       쪽** 기준이 된다(실측) → 오프셋 = 글상자의 표지 위 위치 + 원래 쪽에서의 위치. 제한이 켜진
#       채로는 세로 음수 오프셋이 본문 위쪽에서 막힌다(실측).
#     원래 쪽에서의 위치: 위/왼쪽 = 기준 + 오프셋, 아래/오른쪽 = 기준 끝 − 크기 − 오프셋, 가운데 =
#     기준 + (기준 길이 − 크기)/2 + 오프셋. 기준: 종이 = 용지, 쪽·단 = 본문(위 = 위쪽 + 머리말),
#     문단 = 본문 위 + 문단 첫 줄 세로 위치 / 본문 왼쪽 + 문단 왼쪽 여백(한글 값 ÷ 2). 모두 쪽
#     그림으로 확인했다.
#  5. 확인: 원고 1쪽 문단과 글상자 안 문단의 줄 배치(세로 위치·높이·기준선·간격·시작·너비)를
#     파일에서 비교한다. 다르면(한글 2010이 새 버전 문서를 다시 배치하는 경우) 깔린 상위 버전
#     한글로 다시 해 보고 더 맞는 쪽을 쓴다.

TAG_BORDER_FILL, TAG_PARA_SHAPE = 20, 25  # DocInfo
TAG_PARA_HEADER, TAG_PARA_TEXT, TAG_PARA_CHAR_SHAPE = 66, 67, 68
TAG_SHAPE_COMPONENT, TAG_SC_RECTANGLE = 76, 79
CELL_HEIGHT, CELL_MARGINS, CELL_BORDER_FILL = 20, 24, 32
CELL_OWN_MARGINS = 0x10000              # LIST_HEADER 속성 16비트: 셀 자체 안 여백
ATTR_TREAT_AS_CHAR = 0x1
SHAPE_RECT = b"cer$"                    # SHAPE_COMPONENT 'rec$'(저장된 그대로)
PARA_SEG_LEN = 36

# 글상자 레코드 — 사용자가 한글 2010으로 만든 샘플 표지의 것(크기·여백만 바꿔 씀).
# CTRL_HEADER 'gso '(60바이트): 글자처럼 취급, 바깥 여백 0, 설명 "사각형입니다."
BOX_CTRL = bytes.fromhex(
    "206f736711234a04000000000000000087e80000dd480100010000000000000000000000bc2e9d4b0000000007"
    "00acc001ac15d685c7c8b2e4b22e00")
# SHAPE_COMPONENT 'rec$'(239바이트): 선 없음(0.12mm), 채우기 없음
BOX_SHAPE = bytes.fromhex(
    "6365722463657224000000000000000000000100e03d0000395f000087e80000dd480100000008010000437400"
    "006ea400000100000000000000f03f000000000000000000000000000000000000000000000000000000000000"
    "f03f00000000000000007b0e5c926b100e40000000000000000000000000000000000000000000000000cc0054"
    "c905a10b400000000000000000000000000000f03f000000000000000000000000000000000000000000000000"
    "000000000000f03f00000000000000000000000021000000400000d100000000000000000000000000b2b2b200"
    "0000000000000000bd2e9d0b0000")
# 셀 문단 본문: 확장 컨트롤 'gso '(8글자) + 문단 끝
BOX_PARA_TEXT = (struct.pack("<H", 0x0B) + b" osg" + b"\0" * 8 + struct.pack("<HH", 0x0B, 0x0D))
BOX_PARA_CHARS, BOX_CTRL_MASK = 9, 0x800

PAPER_TOLERANCE = 283                   # 1mm — 원고 용지와 편집 용지 비교
BOX_SLACK = 28                          # 0.1mm — 글상자가 늘어났나 볼 때
TEMPLATE_SIZE = re.compile(r"(\d+)-(\d+)")


def _rec(tag: int, level: int, body: bytes) -> bytes:
    size = len(body)
    if size >= 0xFFF:
        return struct.pack("<II", tag | level << 10 | 0xFFF << 20, size) + body
    return struct.pack("<I", tag | level << 10 | size << 20) + body


def _align(start: int, span: int, size: int, align: int, offset: int):
    """기준(start, 길이 span) 안에서 정렬 align(0 위·왼쪽, 1 가운데, 2 아래·오른쪽, 3 안쪽,
    4 바깥쪽 — 1쪽은 홀수 쪽이라 안쪽 = 왼쪽)과 오프셋으로 놓인 개체의 시작 위치."""
    if align in (0, 3):
        return start + offset
    if align == 1:
        return start + (span - size) // 2 + offset
    if align in (2, 4):
        return start + span - size - offset
    return None


def template_trim_mm(template: str):
    """편집 용지(원본 이름 '210-297.hwp')의 가로·세로 mm."""
    m = TEMPLATE_SIZE.search(os.path.basename(template))
    return (int(m.group(1)), int(m.group(2))) if m else None


def _fill_type(docinfo: bytes, fill_id: int) -> int:
    """DocInfo 테두리/배경 fill_id(1부터)의 채우기 종류(0 = 없음, 1 색, 2 그림, 4 그러데이션)."""
    n = 0
    for tag, _level, at, size in _records(docinfo):
        if tag == TAG_BORDER_FILL:
            n += 1
            if n == fill_id:
                return _u32(docinfo, at + 32) if size >= 36 else 0
    return 0


def _para_align(docinfo: bytes, shape_id: int):
    """DocInfo의 문단 모양 shape_id: (정렬, 왼쪽 여백, 첫 줄 들여쓰기) — HWPUNIT(파일 값 ÷ 2)."""
    n = 0
    for tag, _level, at, size in _records(docinfo):
        if tag == TAG_PARA_SHAPE:
            if n == shape_id and size >= 16:
                attr, left, _right, indent = struct.unpack_from("<Iiii", docinfo, at)
                return (attr >> 2) & 0x7, left // 2, max(indent, 0) // 2   # 내어쓰기는 첫 줄이 그대로
            n += 1
    return 0, 0, 0


def front_cell(section: bytes, docinfo: bytes = b"") -> dict:
    """앞면 셀(책등 오른쪽 열에서 가장 높은 셀)의 레코드 번호와, 셀 안 글이 들어갈 영역의 표지
    쪽 위 위치(HWPUNIT)."""
    recs = list(_records(section))
    page = tbl = None
    table_level = cols = None
    inner = (0, 0, 0, 0)
    cells = []
    for i, (tag, level, at, size) in enumerate(recs):
        if tag == TAG_PAGE_DEF and page is None and size >= 40:
            page = struct.unpack_from("<10I", section, at)
        elif tag == TAG_CTRL_HEADER and level == 1 and section[at:at + 4] == CTRL_TABLE and tbl is None:
            tbl = struct.unpack_from("<IiiII", section, at + 4)     # 속성, 세로·가로 오프셋, 폭, 높이
            table_level = level
        elif table_level is not None and level == table_level + 1:
            if tag == TAG_TABLE and cols is None:
                cols = struct.unpack_from("<H", section, at + 6)[0]
                inner = struct.unpack_from("<4H", section, at + 10)
            elif tag == TAG_LIST_HEADER and size >= CELL_MIN_LEN:
                col, row, colspan, rowspan = struct.unpack_from("<4H", section, at + CELL_COL)
                cells.append({"index": i, "col": col, "row": row, "colspan": colspan, "rowspan": rowspan,
                              "w": _u32(section, at + CELL_WIDTH), "h": _u32(section, at + CELL_HEIGHT),
                              "prop": _u32(section, at + CELL_FLAGS), "paras": _u32(section, at),
                              "margins": struct.unpack_from("<4H", section, at + CELL_MARGINS)})
    if page is None or tbl is None or not cols or cols % 2 == 0 or not cells:
        raise TemplateError("표지 원본에서 앞면 칸을 찾을 수 없습니다")
    col_w, row_h = {}, {}
    for c in cells:                     # 첫 행·첫 열의 한 칸짜리 셀(병합 셀 너비는 낡은 값일 수 있음)
        if c["colspan"] == 1:
            col_w.setdefault(c["col"], c["w"])
        if c["rowspan"] == 1:
            row_h.setdefault(c["row"], c["h"])
    fronts = [c for c in cells if c["col"] == cols // 2 + 1]
    if not fronts:
        raise TemplateError("표지 원본에서 앞면 칸을 찾을 수 없습니다")
    front = max(fronts, key=lambda c: c["h"])
    attr, ty, tx, tw, th = tbl
    rows = max(c["row"] + c["rowspan"] for c in cells)
    try:
        col_x = sum(col_w[c] for c in range(front["col"]))
        row_y = sum(row_h[r] for r in range(front["row"]))
        width = sum(col_w[c] for c in range(front["col"], front["col"] + front["colspan"]))
    except KeyError:
        raise TemplateError("표지 원본의 열 너비를 알 수 없습니다") from None
    # 병합 셀의 높이 값은 낡았을 수 있다(190-260 앞면 칸: 73919, 실제 75419 — 한글이 그린 위치로
    # 확인) → 표 높이에서 앞면 칸 위·아래 행을 뺀다.
    try:
        height = th - row_y - sum(row_h[r] for r in range(front["row"] + front["rowspan"], rows))
    except KeyError:
        height = front["h"]

    # 표의 쪽 위 위치(종이·쪽 기준만 — 원본은 모두 종이 기준)
    paper_w, paper_h, left, right, top, bottom, header, footer, _gutter, page_attr = page
    if page_attr & 1:                                   # 가로 방향이면 폭·높이가 바뀜
        paper_w, paper_h = paper_h, paper_w
    v_rel, v_align = (attr >> 3) & 0x3, (attr >> 5) & 0x7
    h_rel, h_align = (attr >> 8) & 0x3, (attr >> 10) & 0x7
    if attr & ATTR_TREAT_AS_CHAR or v_rel > 1 or h_rel > 1:
        raise TemplateError("표지 원본의 표 위치를 알 수 없습니다")
    if v_rel == 0:
        table_y = _align(0, paper_h, th, v_align, ty)
    else:
        table_y = _align(top + header, paper_h - top - header - bottom - footer, th, v_align, ty)
    if h_rel == 0:
        table_x = _align(0, paper_w, tw, h_align, tx)
    else:
        table_x = _align(left, paper_w - left - right, tw, h_align, tx)
    if table_x is None or table_y is None:
        raise TemplateError("표지 원본의 표 위치를 알 수 없습니다")

    ml, mr, mt, mb = front["margins"] if front["prop"] & CELL_OWN_MARGINS else inner
    para_align = para_left = para_indent = 0
    filled = False
    if docinfo:
        _tag, _lv, pat, _sz = recs[front["index"] + 1]
        para_align, para_left, para_indent = _para_align(docinfo, struct.unpack_from("<H", section, pat + 8)[0])
        _tag, _lv, cat, csize = recs[front["index"]]
        if csize >= CELL_BORDER_FILL + 2:
            filled = _fill_type(docinfo, struct.unpack_from("<H", section, cat + CELL_BORDER_FILL)[0]) != 0
    return {"index": front["index"], "paras": front["paras"],
            "x": table_x + col_x + ml + para_left + para_indent, "y": table_y + row_y + mt,
            "w": width - ml - mr - para_left - para_indent, "h": height - mt - mb,
            "valign": (front["prop"] >> 5) & 0x3, "align": para_align,
            "paperW": paper_w, "paperH": paper_h, "filled": filled}


def add_text_box(path: str, w: int, h: int, margins) -> dict:
    """표지 파일 path의 앞면 셀에 빈 글상자(w × h, 안 여백 margins = 왼·오른·위·아래)를
    글자처럼 취급으로 넣는다. 돌려주는 값: 글상자 왼쪽 위의 표지 쪽 위 위치 x·y, 표지 용지
    paperW·paperH, 앞면 칸에 채우기가 있는지 filled."""
    section, compressed = read_section(path)
    cell = front_cell(section, read_docinfo(path))
    if w > cell["w"] + PAPER_TOLERANCE or h > cell["h"] + PAPER_TOLERANCE:
        raise TemplateError("원고 용지가 표지 앞면보다 큽니다")
    recs = list(_records(section))
    i = cell["index"]
    if cell["paras"] != 1 or i + 4 > len(recs):
        raise TemplateError("표지 원본의 앞면 칸이 비어 있지 않습니다")
    (t1, pl, p_at, p_size), (t2, _l2, cs_at, cs_size), (t3, _l3, ls_at, ls_size) = recs[i + 1:i + 4]
    after = recs[i + 4][1] if i + 4 < len(recs) else -1
    if (t1, t2, t3) != (TAG_PARA_HEADER, TAG_PARA_CHAR_SHAPE, TAG_PARA_LINE_SEG) or after > pl \
            or _u32(section, p_at) & 0x7FFFFFFF != 1 or ls_size < PARA_SEG_LEN:
        raise TemplateError("표지 원본의 앞면 칸이 비어 있지 않습니다")

    head = bytearray(section[p_at:p_at + p_size])
    struct.pack_into("<II", head, 0, (_u32(head, 0) & 0x80000000) | BOX_PARA_CHARS, BOX_CTRL_MASK)
    seg = bytearray(section[ls_at:ls_at + PARA_SEG_LEN])
    struct.pack_into("<iii", seg, 8, h, h, round(h * 0.85))        # 줄 높이·글자 높이·기준선
    ctrl = bytearray(BOX_CTRL)
    struct.pack_into("<II", ctrl, 16, w, h)
    shape = bytearray(BOX_SHAPE)
    struct.pack_into("<IIII", shape, 20, w, h, w, h)                # 처음·현재 크기
    struct.pack_into("<ii", shape, 42, w // 2, h // 2)              # 회전 중심
    shape[100:148] = struct.pack("<6d", 1, 0, 0, 0, 1, 0)           # 배율 행렬 = 단위
    left, right, top, bottom = (min(int(v), 0xFFFF) for v in margins)
    box_list = struct.pack("<IIHHHHI", 1, 0, left, right, top, bottom, w) + b"\0" * 13
    inner_head = struct.pack("<IIHBBHHHIH", 0x80000001, 0, 0, 0, 0, 1, 0, 1, 0, 0)
    inner_seg = struct.pack("<iiiiiiiiI", 0, 0, 1000, 1000, 850, 600, 0, max(1, w - left - right), 0x60000)
    rect = b"\0" + struct.pack("<8i", 0, 0, w, 0, w, h, 0, h)
    block = (_rec(TAG_PARA_HEADER, pl, bytes(head)) + _rec(TAG_PARA_TEXT, pl + 1, BOX_PARA_TEXT)
             + _rec(TAG_PARA_CHAR_SHAPE, pl + 1, section[cs_at:cs_at + cs_size])
             + _rec(TAG_PARA_LINE_SEG, pl + 1, bytes(seg))
             + _rec(TAG_CTRL_HEADER, pl + 1, bytes(ctrl)) + _rec(TAG_SHAPE_COMPONENT, pl + 2, bytes(shape))
             + _rec(TAG_LIST_HEADER, pl + 3, box_list) + _rec(TAG_PARA_HEADER, pl + 3, inner_head)
             + _rec(TAG_PARA_CHAR_SHAPE, pl + 4, struct.pack("<II", 0, 0))
             + _rec(TAG_PARA_LINE_SEG, pl + 4, inner_seg) + _rec(TAG_SC_RECTANGLE, pl + 3, rect))
    start = p_at - (8 if p_size >= 0xFFF else 4)                    # 레코드 머리부터 갈아 끼움
    _write_section(path, section[:start] + block + section[ls_at + ls_size:], compressed)

    room_w, room_h = cell["w"] - w, cell["h"] - h
    x = cell["x"] + {2: room_w, 3: room_w // 2}.get(cell["align"], 0)
    y = cell["y"] + {1: room_h // 2, 2: room_h}.get(cell["valign"], 0)
    return {"x": x, "y": y, "paperW": cell["paperW"], "paperH": cell["paperH"], "filled": cell["filled"]}


# ── 파일에서 줄 배치 읽기(확인용) ──

def _ole_top_lines(section: bytes) -> list:
    """구역 최상위 문단마다 줄 배치 목록 — 줄 = (세로 위치, 높이, 글자 높이, 기준선, 줄 간격,
    시작, 너비)."""
    paras = []
    for tag, level, at, size in _records(section):
        if tag == TAG_PARA_HEADER and level == 0:
            paras.append([])
        elif tag == TAG_PARA_LINE_SEG and level == 1 and paras:
            paras[-1] += [struct.unpack_from("<7i", section, at + k + 4)
                          for k in range(0, size - PARA_SEG_LEN + 1, PARA_SEG_LEN)]
    return paras


HWPX_SEG_KEYS = ("vertpos", "vertsize", "textheight", "baseline", "spacing", "horzpos", "horzsize")


def _hwpx_top_lines(path: str) -> list:
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as zf:
        root = ET.fromstring(zf.read("Contents/section0.xml"))
    local = lambda el: el.tag.rsplit("}", 1)[-1]
    paras = []
    for p in root:
        if local(p) != "p":
            continue
        lines = []
        for child in p:
            if local(child) == "linesegarray":
                lines += [tuple(int(seg.get(k, 0)) for k in HWPX_SEG_KEYS)
                          for seg in child if local(seg) == "lineseg"]
        paras.append(lines)
    return paras


def manuscript_lines(path: str):
    """원고 첫 구역의 최상위 문단별 줄 배치(못 읽으면 None — 확인만 건너뜀)."""
    try:
        with open(path, "rb") as fp:
            magic = fp.read(4)
        if magic == b"PK\x03\x04":
            return _hwpx_top_lines(path)
        return _ole_top_lines(read_section(path)[0])
    except Exception:
        return None


def box_lines(path: str):
    """표지 파일의 글상자: (안 문단별 줄 배치, 현재 폭, 현재 높이). 없으면 None."""
    section, _ = read_section(path)
    recs = list(_records(section))
    for i, (tag, level, at, size) in enumerate(recs):
        if tag == TAG_SHAPE_COMPONENT and section[at:at + 4] == SHAPE_RECT and i + 1 < len(recs) \
                and recs[i + 1][0] == TAG_LIST_HEADER:
            cur_w, cur_h = struct.unpack_from("<II", section, at + 28)
            lv = recs[i + 1][1]
            paras = []
            for tag2, level2, at2, size2 in recs[i + 2:]:
                if level2 < lv:
                    break
                if tag2 == TAG_PARA_HEADER and level2 == lv:
                    paras.append([])
                elif tag2 == TAG_PARA_LINE_SEG and level2 == lv + 1 and paras:
                    paras[-1] += [struct.unpack_from("<7i", section, at2 + k + 4)
                                  for k in range(0, size2 - PARA_SEG_LEN + 1, PARA_SEG_LEN)]
            return paras, cur_w, cur_h
    return None


def compare_lines(reference, box, count: int, partial: bool) -> dict:
    """원고 1쪽 문단 count개와 글상자 문단의 줄 배치 비교. partial = 마지막 문단이 2쪽으로 이어져
    1쪽 부분만 들어간 경우(그 문단은 앞쪽 줄만 비교)."""
    same, differ = 0, []
    for k in range(count):
        want = reference[k] if k < len(reference) else None
        got = box[k] if k < len(box) else None
        if want is not None and got is not None and partial and k == count - 1:
            want = want[:len(got)]
        if want is not None and want == got:
            same += 1
        else:
            differ.append(k + 1)
    return {"same": same, "total": count, "differ": differ[:20], "extra": max(0, len(box) - count)}


# ── 한글 자동화 ──

PAGE_CONTROLS = frozenset(("secd", "cold", "head", "foot", "pgnp", "pghd", "nwno", "pgct"))
OBJECT_KEYS = ("TreatAsChar", "TextWrap", "VertRelTo", "VertAlign", "VertOffset", "HorzRelTo", "HorzAlign",
               "HorzOffset", "Width", "Height", "FlowWithText", "AllowOverlap")
REL_PAPER, REL_PARA, REL_COLUMN, HORZ_PARA = 0, 2, 2, 3      # 세로 2 = 문단 / 가로 2 = 단, 3 = 문단
WRAP_BEHIND = 2                                                 # TextWrap 2 = 글 뒤로
MS_START_TIMEOUT = 60
MS_OPEN_TIMEOUT = 30
MS_SAVE_TIMEOUT = 60
MS_QUIT_TIMEOUT = 15
MS_SECONDS_PER_MB = 0.5
MS_STEPS = {"start": "한글 실행", "open": "원고 열기", "cut": "1쪽 떼어 내기", "save": "1쪽 저장",
            "cover": "표지 열기", "insert": "글상자에 넣기", "place": "개체 위치 맞추기",
            "saveCover": "표지 저장"}


class _Stop(Exception):
    """사용자에게 그대로 보일 실패."""


def _page_geometry(pd: dict) -> dict:
    """원고 첫 구역의 용지와 본문 영역(HWPUNIT)."""
    w, h = pd["PaperWidth"], pd["PaperHeight"]
    if pd.get("Landscape"):
        w, h = h, w
    gutter, kind = pd.get("GutterLen", 0), pd.get("GutterType", 0)
    left = pd["LeftMargin"] + (gutter if kind in (0, 1) else 0)     # 한쪽·맞쪽(1쪽 = 홀수 = 왼쪽)
    top = pd["TopMargin"] + pd["HeaderLen"] + (gutter if kind == 2 else 0)
    right, bottom = pd["RightMargin"], pd["BottomMargin"] + pd["FooterLen"]
    return {"w": w, "h": h, "left": left, "right": right, "top": top, "bottom": bottom,
            "bodyW": w - left - right, "bodyH": h - top - bottom}


def _anchor(ctrl):
    try:
        a = ctrl.GetAnchorPos(0)
        return int(a.Item("List")), int(a.Item("Para")), int(a.Item("Pos"))
    except Exception:
        return None


def _object_props(ctrl):
    """떠 있는 개체의 위치 속성(글자처럼 취급이거나 위치 속성이 없으면 None)."""
    if ctrl.CtrlID in PAGE_CONTROLS:
        return None
    try:
        p = ctrl.Properties
        props = {k: int(p.Item(k)) for k in OBJECT_KEYS}
    except Exception:
        return None
    return None if props["TreatAsChar"] else props


def _objects_in(hwp, list_id: int, before=None) -> list:
    """list_id 목록에 붙은 떠 있는 개체 [(컨트롤, 문단, 속성)] — 문서 순서. before = (문단, 글자)
    앞에 붙은 것만."""
    out = []
    ctrl = hwp.HeadCtrl
    while ctrl is not None:
        where = _anchor(ctrl)
        if where and where[0] == list_id and (before is None or where[1:] < before):
            props = _object_props(ctrl)
            if props is not None:
                out.append((ctrl, where[1], props))
        ctrl = ctrl.Next
    return out


def _page_controls_in(hwp, list_id: int) -> list:
    """list_id 목록에 붙은 쪽 설정 컨트롤 [(컨트롤, 앵커)] — 문서 순서."""
    out = []
    ctrl = hwp.HeadCtrl
    while ctrl is not None:
        if ctrl.CtrlID in PAGE_CONTROLS:
            where = _anchor(ctrl)
            if where and where[0] == list_id:
                out.append((ctrl, where))
        ctrl = ctrl.Next
    return out


def _page_two_start(hwp):
    """물리 2쪽이 시작하는 (목록, 문단, 글자). 한 쪽짜리면 None. 문단 처음에서 시작하면 글자 = 0."""
    info = hwp.XHwpDocuments.Active_XHwpDocument.XHwpDocumentInfo
    on_page = lambda: int(info.CurrentPage)            # 0부터
    hwp.MovePos(2, 0, 0)
    prev = tuple(hwp.GetPos())
    cut = None
    while hwp.MovePos(10, 0, 0):                        # 다음 문단
        pos = tuple(hwp.GetPos())
        if pos == prev:
            break
        if on_page() >= 1:
            # 캐럿은 문단 첫머리의 구역·단 정의(새 구역으로 시작하는 2쪽: (0,1,16), 실측)나
            # 떠 있는 개체 앞에 설 수 없어 그 뒤 위치를 준다 — 문단 가운데가 아니라 문단 처음이다.
            cut = (pos[0], pos[1], 0)
            break
        prev = pos
    # 앞 문단이 2쪽으로 이어지면 그 문단 안에서 2쪽 첫 줄을 찾는다
    hwp.SetPos(*prev)
    while hwp.MovePos(20, 0, 0):                        # 다음 줄
        pos = tuple(hwp.GetPos())
        if pos[:2] != prev[:2]:
            break
        if on_page() >= 1:
            hwp.MovePos(22, 0, 0)                       # 줄 처음
            return tuple(hwp.GetPos())
    return cut


def _target_place(o: dict, geo: dict, para_top, para_left: int, para_right: int, cover: dict):
    """원래 속성 o인 개체를 글상자 안에서 원래 자리에 두는 (속성 값, 종류).
    종류: "flow" 문단 기준 / "page" 표지 쪽 기준 / "spill" 쪽 기준인데 원고 용지 밖으로 걸침 /
    "hidden" 원고 용지 밖에 있어 안 보임 / "" 자리를 정할 수 없음(속성 값 {}).

    para_top = 기준 문단 첫 줄의 원고 본문 안 세로 위치(None = 모름). 글상자 안 여백이 원고
    여백과 같으므로 글상자 안의 본문 좌표 = 원고의 본문 좌표다. cover = add_text_box 결과.
    - 원래 자리가 본문 안이면 같은 문단 기준(본문 영역으로 제한)으로 둔다. 쪽 기준 개체로 바꾸면
      글상자 글과 상관이 없어져 어울림 배치·겹침 피하기가 사라진다(실측: 줄 배치 7/19).
    - 여백까지 걸친 개체만 표지 쪽 기준 절대 위치로 둔다(문단 기준이면 본문 안으로 밀려 들어옴).
    - 원고 용지 밖에 있던 개체(원고에서 안 보임)는 표지 용지 밖 같은 거리에 둔다.
    """
    w, h = o["Width"], o["Height"]
    href, halign = o["HorzRelTo"], o["HorzAlign"]
    if href == REL_PAPER:
        x = _align(0, geo["w"], w, halign, o["HorzOffset"])
    elif href == HORZ_PARA:
        x = _align(geo["left"] + para_left, geo["bodyW"] - para_left - para_right, w, halign, o["HorzOffset"])
    else:                                               # 쪽·단(1단 원고) = 본문
        x = _align(geo["left"], geo["bodyW"], w, halign, o["HorzOffset"])

    def inside(y):
        return y >= geo["top"] and y + h <= geo["h"] - geo["bottom"]

    vrel = o["VertRelTo"]
    if vrel == REL_PARA:
        y = (geo["top"] + para_top + o["VertOffset"]
             if para_top is not None and o["VertAlign"] == 0 else None)
        if o["FlowWithText"] or para_top is None or (y is not None and inside(y)):
            values = {"VertRelTo": REL_PARA, "VertAlign": o["VertAlign"], "VertOffset": o["VertOffset"]}
            if href in (REL_COLUMN, HORZ_PARA):
                values.update(HorzRelTo=href, HorzAlign=halign, HorzOffset=o["HorzOffset"])
            elif x is not None:
                values.update(HorzRelTo=REL_COLUMN, HorzAlign=0, HorzOffset=x - geo["left"])
            else:
                return {}, ""
            values.update(FlowWithText=1, AllowOverlap=o["AllowOverlap"])
            return values, "flow"
    elif vrel == REL_PAPER:
        y = _align(0, geo["h"], h, o["VertAlign"], o["VertOffset"])
    else:                                               # 쪽 = 본문
        y = _align(geo["top"], geo["bodyH"], h, o["VertAlign"], o["VertOffset"])
    if x is None or y is None:
        return {}, ""
    if para_top is not None and inside(y):
        return {"VertRelTo": REL_PARA, "VertAlign": 0, "VertOffset": y - geo["top"] - para_top,
                "HorzRelTo": REL_COLUMN, "HorzAlign": 0, "HorzOffset": x - geo["left"],
                "FlowWithText": 1, "AllowOverlap": o["AllowOverlap"]}, "flow"

    def onto_cover(pos, size, span, box, cover_span):
        """원고 쪽 위 위치 → 표지 쪽 위 위치. 원고 용지 밖이면 표지 용지 밖 같은 거리."""
        if pos >= span:
            return cover_span + pos - span, True
        if pos + size <= 0:
            return pos, True
        return box + pos, False

    cy, out_y = onto_cover(y, h, geo["h"], cover["y"], cover["paperH"])
    cx, out_x = onto_cover(x, w, geo["w"], cover["x"], cover["paperW"])
    if out_x or out_y:
        kind = "hidden"
    elif min(x, y) < -BOX_SLACK or x + w > geo["w"] + BOX_SLACK or y + h > geo["h"] + BOX_SLACK:
        kind = "spill"                                  # 0.1mm 여유: 쪽 크기 그림의 반올림(실측 3단위)
    else:
        kind = "page"
    return {"VertRelTo": REL_PAPER, "VertAlign": 0, "VertOffset": cy,
            "HorzRelTo": REL_PAPER, "HorzAlign": 0, "HorzOffset": cx,
            "FlowWithText": 0, "AllowOverlap": o["AllowOverlap"]}, kind


def _apply(ctrl, values: dict) -> bool:
    p = ctrl.Properties
    for k, v in values.items():
        p.SetItem(k, v)
    ctrl.Properties = p
    q = ctrl.Properties
    return all(int(q.Item(k)) == v for k, v in values.items())


def _start_engine(engine: str):
    """(자동화 객체, PID, 주 버전). engine: registered(COM 등록본) | newest(깔린 최신)."""
    import win32com.client.dynamic
    from hwp_merge import _exe_major, _registered_hangul_exe, created_pid, start_hangul
    from hwp_pageapi import _hangul_pids
    if engine == "newest":
        return start_hangul(MS_START_TIMEOUT - 5)
    before = _hangul_pids()
    raw = win32com.client.dynamic.Dispatch("HWPFrame.HwpObject")
    return raw, created_pid(raw, _hangul_pids() - before), _exe_major(_registered_hangul_exe())


def _manuscript_session(job: dict, watch, result: dict):
    """한글 스레드: 원고 1쪽을 떼어 표지 글상자에 넣는다. 모든 COM 호출은 이 스레드에서만."""
    import pythoncom
    from hwp_merge import MESSAGE_BOX_MODE, Hangul
    from hwp_pageapi import SECURITY_MODULE_NAME, CloakNewHangul, _cloak

    src, cover, page1, out = job["src"], job["cover"], job["page1"], job["out"]
    big = MS_OPEN_TIMEOUT + os.path.getsize(src) / (1024 * 1024) * MS_SECONDS_PER_MB
    pythoncom.CoInitialize()
    hangul = None
    try:
        watch.begin(MS_START_TIMEOUT, step="start")
        with CloakNewHangul():
            raw, pid, major = _start_engine(job["engine"])
            try:
                raw.XHwpWindows.Item(0).Visible = False
            except Exception:
                pass
        if pid:
            _cloak(pid)
            watch.pid = pid
        result["major"] = major
        for call in (lambda: raw.RegisterModule("FilePathCheckDLL", SECURITY_MODULE_NAME),
                     lambda: setattr(raw.XHwpWindows.Item(0), "Visible", False),
                     lambda: raw.SetMessageBoxMode(MESSAGE_BOX_MODE)):
            try:
                call()
            except Exception:
                pass
        watch.end()
        hangul = Hangul(raw, pid)
        hangul.keep_hidden()
        hwp = raw

        # ── 1. 원고: 용지, 2쪽 시작, 떠 있는 개체, 마지막 문단 모양 → 1쪽만 남겨 저장 ──
        watch.begin(big, step="open")
        if not hangul.open(src):
            raise _Stop("한글이 원고를 열지 못했습니다")
        watch.end()
        watch.begin(big, step="cut")
        result["pages"] = hangul.pages()
        hwp.MovePos(2, 0, 0)
        geo = _page_geometry(hangul.page_def())
        result["geometry"] = geo
        trim = job.get("trim")
        if trim and (abs(geo["w"] - mm_to_units(trim[0])) > PAPER_TOLERANCE
                     or abs(geo["h"] - mm_to_units(trim[1])) > PAPER_TOLERANCE):
            raise _Stop(f"원고 용지({round(units_to_mm(geo['w']))}×{round(units_to_mm(geo['h']))}mm)가 "
                        f"편집 용지({trim[0]}×{trim[1]}mm)와 다릅니다")
        cut = _page_two_start(hwp) if result["pages"] > 1 else None
        result["cut"] = cut
        objects = []
        for ctrl, para, props in _objects_in(hwp, 0, cut[1:] if cut else None):
            margins = (0, 0)
            if props["HorzRelTo"] == HORZ_PARA:
                hwp.SetPos(0, para, 0)
                ps = hwp.ParaShape
                margins = (int(ps.Item("LeftMargin")) // 2, int(ps.Item("RightMargin")) // 2)
            objects.append({"id": ctrl.CtrlID, "para": para, "props": props, "margins": margins})
        result["objects"] = len(objects)
        # 남는 문단 표시의 모양 = 1쪽 마지막 문단(끝)의 모양
        if cut and cut[2] == 0 and cut[1] > 0:
            hwp.SetPos(0, cut[1] - 1, 0)
            hwp.MovePos(7, 0, 0)                        # 문단 끝
        elif cut:
            hwp.SetPos(*cut)
        else:
            hwp.MovePos(3, 0, 0)                        # 문서 끝
        last_char, last_para = hwp.CharShape, hwp.ParaShape
        if cut:
            if cut[2] == 0 and cut[1] > 0:
                # 문단 처음에서 자를 때는 앞 문단 끝부터 지운다. 그 문단 처음부터 지우면 캐럿이 설 수
                # 없는 첫머리 컨트롤(2쪽부터 새 구역이면 구역·단 정의)이 남아, 글상자에 2구역이
                # 따라 들어가고 그 컨트롤을 지우다 한글이 예외를 냈다(실측).
                hwp.SetPos(cut[0], cut[1] - 1, 0)
                hwp.MovePos(7, 0, 0)                    # 문단 끝
            else:
                hwp.SetPos(*cut)
            hangul.run("MoveSelDocEnd")
            hangul.run("Delete")
            hangul.run("Cancel")
        hangul.add_tail_paragraph()                     # 끼워 넣은 뒤 지울 빈 문단
        watch.end()
        watch.begin(MS_SAVE_TIMEOUT, step="save")
        if not hangul.save_as(page1, "HWP"):
            raise _Stop("원고 1쪽을 저장하지 못했습니다")
        hangul.clear()
        watch.end()

        # ── 2. 표지: 빈 글상자를 넣고 열어 그 안에 1쪽을 끼워 넣기 ──
        margins = (geo["left"], geo["right"], geo["top"], geo["bottom"] - int(job.get("shrinkBottom") or 0))
        placed_box = add_text_box(cover, geo["w"], geo["h"], margins)
        result["box"] = {"x": placed_box["x"], "y": placed_box["y"], "w": geo["w"], "h": geo["h"]}
        watch.begin(MS_OPEN_TIMEOUT, step="cover")
        if not hangul.open(cover):
            raise _Stop("한글이 표지를 열지 못했습니다")
        box = None
        ctrl = hwp.HeadCtrl
        while ctrl is not None and box is None:
            if ctrl.CtrlID == "gso":
                box = ctrl
            ctrl = ctrl.Next
        if box is None:
            raise _Stop("표지에서 글상자를 찾지 못했습니다")
        hwp.SetPosBySet(box.GetAnchorPos(0))
        cell_list = tuple(hwp.GetPos())[0]
        hwp.FindCtrl()
        hwp.HAction.Run("ShapeObjTextBoxEdit")
        box_list = tuple(hwp.GetPos())[0]
        if box_list == cell_list:
            raise _Stop("글상자 안으로 들어가지 못했습니다")
        hwp.CharShape = last_char
        hwp.ParaShape = last_para
        watch.end()

        watch.begin(MS_OPEN_TIMEOUT + os.path.getsize(page1) / (1024 * 1024) * MS_SECONDS_PER_MB,
                    step="insert")
        pset = hwp.HParameterSet.HInsertFile
        hwp.HAction.GetDefault("InsertFile", pset.HSet)
        pset.FileName = page1
        pset.KeepSection = 0
        pset.KeepCharshape = 1
        pset.KeepParashape = 1
        pset.KeepStyle = 1
        if not hwp.HAction.Execute("InsertFile", pset.HSet):
            raise _Stop("한글이 원고 1쪽을 글상자에 넣지 못했습니다")
        hwp.MovePos(5, 0, 0)                            # 글상자 끝
        end = tuple(hwp.GetPos())
        for _ in range(3):                              # 쪽 나누기가 있으면 첫 번은 그것만 지워짐
            hangul.run("DeleteBack")
            if tuple(hwp.GetPos())[1] < end[1]:
                break
        hangul.run("Cancel")
        # 하나 지울 때마다 다시 찾는다: 구역 정의를 지우면 딸린 단 정의도 함께 사라져, 미리 모아 둔
        # 컨트롤을 지우려 하면 한글이 예외를 낸다(실측). DeleteCtrl은 지워도 False를 돌려준다(실측).
        removed, stuck = [], set()
        for _ in range(64):
            found = [(c, w) for c, w in _page_controls_in(hwp, box_list) if (c.CtrlID, w) not in stuck]
            if not found:
                break
            ctrl, where = found[0]
            ident = (ctrl.CtrlID, where)
            try:
                hwp.DeleteCtrl(ctrl)
            except Exception:
                pass
            if any((c.CtrlID, w) == ident for c, w in _page_controls_in(hwp, box_list)):
                stuck.add(ident)
            else:
                removed.append(ident[0])
        result["removed"] = sorted(set(removed))
        result["leftOver"] = len(_page_controls_in(hwp, box_list))
        watch.end()

        # ── 3. 떠 있는 개체를 원래 자리로 ──
        watch.begin(MS_OPEN_TIMEOUT, step="place")
        now = _objects_in(hwp, box_list)
        placed = failed = 0
        kinds = []
        para_tops = job.get("paraTops") or []
        if len(now) != len(objects) or any(c.CtrlID != o["id"] or p != o["para"]
                                            for (c, p, _), o in zip(now, objects)):
            failed = len(objects)
        else:
            behind = []
            for (ctrl, para, cur), o in zip(now, objects):
                top = para_tops[para] if para < len(para_tops) else None
                values, kind = _target_place(o["props"], geo, top,
                                             o["margins"][0], o["margins"][1], placed_box)
                change = {k: v for k, v in values.items() if cur.get(k) != v}
                if not values:
                    failed += 1
                elif not change or _apply(ctrl, change):
                    placed += 1
                    kinds.append(kind)
                    if kind in ("page", "spill") and o["props"]["TextWrap"] == WRAP_BEHIND:
                        behind.append(ctrl)
                else:
                    failed += 1
            # 쪽 기준으로 옮긴 글 뒤로 개체는 표지 표(글 뒤로) 위에 그려진다 — 표지 표·글상자 글보다
            # 뒤로(맨 뒤로) 보낸다. 앞면 칸에 채우기가 있으면 가려지므로 그대로 둔다.
            result["sentBack"] = 0
            if not placed_box["filled"]:
                for ctrl in reversed(behind):           # 문서 앞쪽 개체가 가장 뒤에 오도록
                    want = _anchor(ctrl)
                    hwp.SetPosBySet(ctrl.GetAnchorPos(0))
                    hwp.FindCtrl()
                    sel = hwp.CurSelectedCtrl
                    if sel is not None and _anchor(sel) == want:
                        hangul.run("ShapeObjSendToBack")
                        result["sentBack"] += 1
                    hangul.run("Cancel")
            result["behind"] = len(behind)
        result["placed"], result["placeFailed"] = placed, failed
        result["spill"], result["hidden"] = kinds.count("spill"), kinds.count("hidden")
        watch.end()

        watch.begin(MS_SAVE_TIMEOUT, step="saveCover")
        hwp.MovePos(2, 0, 0)                            # 캐럿을 문서 처음에(열었을 때 맨 위가 보이도록)
        if not hangul.save_as(out, "HWP"):
            raise _Stop("표지를 저장하지 못했습니다")
        watch.end()
        result["ok"] = True
    except _Stop as e:
        result["error"] = str(e)
    except Exception as e:
        if not watch.abandoned:
            step = (watch.current() or {}).get("step")
            where = f" — {MS_STEPS.get(step, step)}" if step else ""
            result["error"] = f"원고를 넣는 중 오류가 발생했습니다{where} ({type(e).__name__}: {e})"
    finally:
        if hangul is not None and not watch.abandoned:
            watch.begin(MS_QUIT_TIMEOUT, step="quit")
            try:
                hangul.clear()
                hangul.hwp.Quit()
            except Exception:
                pass
            watch.end()
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _manuscript_attempt(job: dict) -> dict:
    """한글 스레드를 띄우고, 한 단계가 제한 시간을 넘기면 우리가 띄운 한글만 끝낸다."""
    from hwp_merge import Watchdog
    from hwp_pageapi import _cloak, _hangul_pids, _kill
    watch = Watchdog()
    result = {"engine": job["engine"]}
    worker = threading.Thread(target=_manuscript_session, args=(job, watch, result), daemon=True)
    worker.start()
    while worker.is_alive():
        worker.join(0.25)
        step = watch.expired()
        if not step:
            continue
        watch.abandoned = True
        if watch.pid:
            _kill(watch.pid)
        if step.get("step") != "quit":
            result.pop("ok", None)
            result["error"] = f"한글이 응답하지 않습니다 ({MS_STEPS.get(step.get('step'), step.get('step'))})"
        break
    # 직접 띄운 상위 버전은 Quit 해도 남는다(합본기와 같음) — 우리가 띄운 것만 정리
    if watch.pid:
        for _ in range(40):
            if watch.pid not in _hangul_pids():
                break
            _cloak(watch.pid)
            time.sleep(0.05)
        else:
            _kill(watch.pid)
    for pid in _hangul_pids(parent=os.getpid()):
        _kill(pid)
    return result


def _score(attempt: dict):
    check = attempt.get("check") or {}
    return (bool(attempt.get("ok")), check.get("same", 0), not check.get("grew", True),
            -attempt.get("placeFailed", 0))


def make_with_manuscript(template: str, output: str, spine: int, manuscript: str, work_dir: str = "") -> dict:
    """원고 1쪽을 앞면에 넣은 표지를 output에 만들고 결과 요약을 돌려준다(실패하면 _Stop)."""
    from hwp_merge import _exe_major, _registered_hangul_exe, hangul_installed, inspect_file, newest_hangul
    from hwp_pageapi import ensure_security_module

    checked = inspect_file(manuscript)
    if checked["status"] != "ok":
        raise _Stop(f"원고를 열 수 없습니다 — {checked['message']}")
    if checked.get("distribution"):
        raise _Stop("배포용 문서라 내용을 옮길 수 없습니다")
    if not hangul_installed():
        raise _Stop("이 PC에 한글이 설치돼 있지 않아 원고를 넣을 수 없습니다")
    ensure_security_module()

    own_dir = not work_dir
    work = work_dir or tempfile.mkdtemp(prefix="ksw-cover-")
    os.makedirs(work, exist_ok=True)
    try:
        ext = ".hwpx" if checked["format"] == "hwpx" else ".hwp"
        src = os.path.join(work, "manuscript" + ext)
        shutil.copyfile(manuscript, src)
        reference = manuscript_lines(src)
        para_tops = [lines[0][0] if lines else None for lines in reference] if reference else []

        engines = ["registered"]
        try:
            newest_major, newest_exe = newest_hangul()
            if newest_exe and newest_major > _exe_major(_registered_hangul_exe()):
                engines.append("newest")
        except Exception:
            pass

        tries = 0

        def run(engine: str, shrink: int = 0) -> dict:
            """한 번 시도: 표지를 새로 만들어 원고 1쪽을 넣고 줄 배치를 비교한다.
            shrink = 글상자 아래 안 여백을 줄일 양(HWPUNIT)."""
            nonlocal tries
            tries += 1
            attempt_dir = os.path.join(work, f"try{tries}")
            os.makedirs(attempt_dir, exist_ok=True)
            cover = os.path.join(attempt_dir, "cover.hwp")
            make_cover(template, cover, spine)
            job = {"engine": engine, "src": src, "cover": cover, "trim": template_trim_mm(template),
                   "page1": os.path.join(attempt_dir, "page1.hwp"), "out": os.path.join(attempt_dir, "out.hwp"),
                   "paraTops": para_tops, "shrinkBottom": shrink}
            attempt = _manuscript_attempt(job)
            if not attempt.get("ok"):
                return attempt
            attempt["out"] = job["out"]
            got = box_lines(job["out"])
            if got is None:
                attempt.update(ok=False, error="저장된 표지에서 글상자를 찾지 못했습니다")
                return attempt
            lines, cur_w, cur_h = got
            box = attempt["box"]
            cut = attempt.get("cut")
            count = (cut[1] + (1 if cut[2] else 0)) if cut else len(lines)
            check = compare_lines(reference, lines, count, bool(cut and cut[2])) if reference else \
                {"same": 0, "total": 0, "differ": [], "extra": 0, "unknown": True}
            # 한글 2010은 저장하며 1~2단위 줄이기도 한다(84188 → 84187, 실측) — 늘어난 것만 본다
            check["grew"] = cur_w > box["w"] + BOX_SLACK or cur_h > box["h"] + BOX_SLACK
            attempt["check"] = check
            attempt["growth"] = cur_h - box["h"]
            return attempt

        best = None
        errors = []
        for engine in engines:
            attempt = run(engine)
            # 쪽에서는 떠 있는 개체가 본문 아래 여백까지 내려와도 되지만(실측: 줄 칸 합이 표 높이보다
            # 735 큰 1쪽짜리 표 — 아래 여백으로 1.2mm), 글상자는 그만큼 늘어나고 앞면 칸 가운데
            # 맞춤으로 내용 전체가 절반만큼 올라간다. 아래 안 여백을 늘어난 만큼 줄여 다시 만들면
            # 글상자는 용지 크기 그대로, 넘친 부분은 원고처럼 아래 여백에 놓인다.
            growth = attempt.get("growth", 0)
            if attempt.get("ok") and attempt["check"]["grew"] \
                    and 0 < growth <= (attempt.get("geometry") or {}).get("bottom", 0):
                again = run(engine, growth)
                if again.get("ok") and _score(again) > _score(attempt):
                    again["shrunk"] = growth
                    attempt = again
            if not attempt.get("ok"):
                errors.append(attempt.get("error") or "원고를 넣지 못했습니다")
                if "편집 용지" in errors[-1]:
                    break                               # 용지가 다르면 다른 한글로 해도 같다
                continue
            check = attempt["check"]
            if best is None or _score(attempt) > _score(best):
                best = attempt
            if check["same"] == check["total"] and not check["extra"] and not check["grew"] \
                    and not check.get("unknown"):
                break                                   # 원고와 같다 — 다른 한글로 해 볼 필요 없음
        if best is None:
            raise _Stop(errors[-1] if errors else "원고를 넣지 못했습니다")
        shutil.copyfile(best["out"], output)
        return best
    finally:
        if own_dir:
            shutil.rmtree(work, ignore_errors=True)


def probe_manuscript(path: str) -> dict:
    """원고 첨부 때: 열 수 있는 한글 문서인지와 첫 구역 용지(mm, 가로·세로)."""
    from hwp_merge import inspect_file
    checked = inspect_file(path)
    out = {"status": checked["status"], "message": checked["message"], "format": checked["format"],
           "name": checked["name"], "paperMm": None}
    if checked["status"] != "ok":
        return out
    if checked.get("distribution"):
        out.update(status="distribution", message="배포용 문서라 내용을 옮길 수 없습니다")
        return out
    try:
        if checked["format"] == "hwpx":
            with zipfile.ZipFile(path) as zf:
                xml = zf.read("Contents/section0.xml").decode("utf-8", "replace")
            tag = re.search(r"<(?:\w+:)?pagePr\b[^>]*>", xml)
            w = re.search(r'\bwidth="(\d+)"', tag.group(0)) if tag else None
            h = re.search(r'\bheight="(\d+)"', tag.group(0)) if tag else None
            if w and h:
                w, h = int(w.group(1)), int(h.group(1))
                if 'landscape="NARROWLY"' in tag.group(0):         # WIDELY = 세로(보통 문서)
                    w, h = h, w
                out["paperMm"] = [round(units_to_mm(w), 1), round(units_to_mm(h), 1)]
        else:
            section, _ = read_section(path)
            for tag, _level, at, size in _records(section):
                if tag == TAG_PAGE_DEF and size >= 40:
                    w, h = struct.unpack_from("<II", section, at)
                    if _u32(section, at + 36) & 0x1:              # 넓게(가로)
                        w, h = h, w
                    out["paperMm"] = [round(units_to_mm(w), 1), round(units_to_mm(h), 1)]
                    break
    except Exception:
        pass
    return out


# ─────────────────────────────────────────
# 명령
# ─────────────────────────────────────────

def emit(event: str, **fields):
    line = json.dumps({"event": event, **fields}, ensure_ascii=False).encode("utf-8") + b"\n"
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()


def cover_info(job: dict) -> int:
    layouts = []
    for path in job.get("templates") or []:
        entry = {"template": os.path.basename(path)}
        try:
            lay = template_layout(path)
            entry.update(ok=True, baseMm=lay.base_mm, heightMm=lay.height_mm, spineMm=lay.spine_mm)
        except Exception as e:          # TemplateError, 파일 없음 등 — 그 크기만 못 고른다
            entry.update(ok=False, error=str(e) or type(e).__name__)
        layouts.append(entry)
    emit("coverInfo", layouts=layouts)
    return 0


def cover_make(job: dict) -> int:
    template, output = str(job.get("template") or ""), str(job.get("output") or "")
    try:
        spine = int(job.get("spine"))
    except (TypeError, ValueError):
        emit("error", error="책등 폭이 없습니다")
        return 1
    if not os.path.isfile(template):
        emit("error", error=f"표지 원본이 없습니다: {os.path.basename(template)}")
        return 1
    manuscript = str(job.get("manuscript") or "")
    if manuscript:
        return _cover_make_manuscript(job, template, output, spine, manuscript)
    try:
        make_cover(template, output, spine)
    except (TemplateError, ValueError) as e:
        emit("error", error=str(e))
        return 1
    except OSError as e:
        emit("error", error=f"표지 파일을 쓸 수 없습니다 ({e.strerror or e})")
        return 1
    except Exception as e:
        emit("error", error=f"표지를 만들지 못했습니다 ({type(e).__name__})")
        return 1
    clipboard = False
    if job.get("clipboard"):
        try:
            put_on_clipboard(output)
            clipboard = True
        except Exception as e:
            emit("error", error=f"클립보드에 올리지 못했습니다 ({e})")
            return 1
    emit("coverMade", path=output, size=os.path.getsize(output), clipboard=clipboard)
    return 0


def _cover_make_manuscript(job: dict, template: str, output: str, spine: int, manuscript: str) -> int:
    from hwp_merge import hangul_name
    if not os.path.isfile(manuscript):
        emit("error", error="원고 파일을 찾을 수 없습니다")
        return 1
    try:
        best = make_with_manuscript(template, output, spine, manuscript, str(job.get("workDir") or ""))
    except (_Stop, TemplateError, ValueError) as e:
        emit("error", error=str(e))
        return 1
    except OSError as e:
        emit("error", error=f"표지 파일을 쓸 수 없습니다 ({e.strerror or e})")
        return 1
    except Exception as e:
        emit("error", error=f"표지를 만들지 못했습니다 ({type(e).__name__}: {e})")
        return 1

    check = best.get("check") or {}
    warnings = []
    if check.get("unknown"):
        warnings.append("원고의 줄 배치를 읽지 못해 같은지 확인하지 못했습니다 — 한글에서 확인하세요")
    elif check.get("same", 0) < check.get("total", 0):
        where = ", ".join(map(str, check.get("differ") or []))
        warnings.append(f"줄 배치가 원고와 다른 문단 {check['total'] - check['same']}개({where}번째) — 한글에서 확인하세요")
    if check.get("extra"):
        warnings.append(f"글상자에 원고에 없는 문단이 {check['extra']}개 더 있습니다")
    if check.get("grew"):
        warnings.append("원고 1쪽 내용이 글상자보다 길어 글상자가 늘어났습니다")
    if best.get("placeFailed"):
        warnings.append(f"떠 있는 개체 {best['placeFailed']}개를 원래 자리에 두지 못했습니다 — 한글에서 확인하세요")
    if best.get("leftOver"):
        warnings.append("글상자 안에 쪽 설정 컨트롤이 남았습니다")
    if best.get("spill"):
        warnings.append(f"원고 용지 밖으로 걸친 개체 {best['spill']}개 — 원고에서 잘려 안 보이던 부분이 "
                        "표지에서는 보입니다")
    if best.get("behind", 0) > best.get("sentBack", 0):
        warnings.append(f"글 뒤로 개체 {best['behind'] - best.get('sentBack', 0)}개가 글상자 내용 위에 "
                        "그려질 수 있습니다 — 한글에서 확인하세요")
    removed = set(best.get("removed") or [])
    notes = []
    if removed & {"head", "foot", "pgnp"}:
        notes.append("머리말·꼬리말·쪽 번호는 넣지 않음(본문만)")
    geo = best.get("geometry") or {}
    emit("coverMade", path=output, size=os.path.getsize(output), clipboard=False, manuscript={
        "name": os.path.basename(manuscript),
        "pages": best.get("pages"),
        "paperMm": [round(units_to_mm(geo.get("w", 0))), round(units_to_mm(geo.get("h", 0)))],
        "engine": hangul_name(best.get("major") or 0) if best.get("major") else "",
        "paras": {"same": check.get("same", 0), "total": check.get("total", 0)},
        "objects": best.get("objects", 0), "placed": best.get("placed", 0),
        "warnings": warnings, "notes": notes,
    })
    return 0


def cover_probe(job: dict) -> int:
    path = str(job.get("path") or "")
    if not os.path.isfile(path):
        emit("error", error="파일을 찾을 수 없습니다")
        return 1
    emit("coverProbe", **probe_manuscript(path))
    return 0


def main(mode: str, job_path: str) -> int:
    try:
        with open(job_path, encoding="utf-8") as fp:
            job = json.load(fp)
    except Exception as e:
        emit("error", error=f"작업 정보를 읽지 못했습니다: {e}")
        return 1
    if mode == "--cover-info":
        return cover_info(job)
    if mode == "--cover-make":
        return cover_make(job)
    if mode == "--cover-probe":
        return cover_probe(job)
    emit("error", error=f"알 수 없는 명령입니다: {mode}")
    return 1
