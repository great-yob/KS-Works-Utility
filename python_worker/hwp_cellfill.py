"""셀 배경그림 꺼내기 — 표 셀의 '그림 채우기'(배경)를 같은 자리의 일반 그림 개체로 바꿉니다.

삽입그림 정리기의 추가 기능(--cell-fill). 인적사항·명단류 문서는 사진을 셀 배경(셀 테두리/배경 →
배경 → 그림, 채우기 유형 '크기에 맞추어')으로 넣은 경우가 많다. 배경 그림은 그림 개체가 아니라서
클릭해 고르거나 바꿀 수 없고, 한글 '그림 정보'에도 나오지 않는다. 사람이 하던 일은 셀 배경을
'채우기 없음'으로 바꾸고 같은 사진을 그림으로 다시 넣어 셀 크기에 맞추는 것이었다.

변환 전에 원본의 임시 사본에 적용한다(정리기 앞단). 꺼낸 그림은 그 뒤로 보통 그림과 똑같이
변환·사이즈 조정·쪽 번호·링크 걸기를 거친다. 그림 데이터(BinData)는 그대로 두고 참조만 옮긴다.

── 무엇을 바꾸는가 (OLE HWP, 실측 2026-12, 한글 2010) ───────────────────────────
  * 셀(LIST_HEADER, 표 안): offset 32 테두리/배경 ID를 '그림을 뺀' 테두리/배경으로 바꾼다.
    같은 테두리·대각선에 채우기만 없는 BORDER_FILL이 이미 있으면 그것을, 없으면 DocInfo의 마지막
    BORDER_FILL 뒤에 새로 추가한다(ID_MAPPINGS[8] += 1). 원래 레코드는 다른 곳(문단·표 등)이
    쓸 수 있으므로 고치지 않는다.
  * 셀 안 여백을 0으로(셀 자체 여백 지정 비트를 켜고 4방향 0). 배경 '크기에 맞추어'는 여백까지
    셀 상자 전체를 칠하지만 그림은 여백 안쪽에만 놓인다. 표의 기본 안 여백(위·아래 0.5mm 등)을
    쓰는 셀은 그대로 두면 사진이 들어가지 않아 행이 늘어났다(실측 7·10쪽 표 전체가 밀림).
  * 셀의 빈 문단을 '그림 하나 + 문단 끝'으로 바꾼다: 그림 개체(gso) = 글자처럼 취급, 크기 = 셀
    전체(배경이 칠하던 상자), 자르기 없음. 줄 정보(LINE_SEG)도 한글이 다시 저장할 때 적는 값으로
    고친다 — 줄 높이·글자 높이 = 그림 높이, 기준선 = 85%, 줄 간격·폭은 그대로.
    ⚠ 처음엔 줄 배치가 안 바뀌는 '글 뒤로·문단 기준' 떠 있는 그림으로 넣었는데, 한글 2010은 파일에
    저장된 배치를 그대로 쓰므로 위치가 계산된 적 없는 떠 있는 개체를 **그리지 않았다**(한글로
    다시 저장해도 마찬가지). 글자처럼 취급은 줄 안에서 그려져 이 문제가 없다.
  * 그림의 밝기·명암·효과(회색조·흑백·워터마크)는 배경 채우기에 적힌 값을 그대로 옮긴다.
검증: 인적사항 문서(26쪽, 사진 배경 셀 31개)를 한글 2010으로 모든 쪽을 그림으로 떠 원본과 비교 —
쪽 수·표·글자 배치가 같고, 차이는 사진 가장자리의 보간 차이뿐(같은 크기·같은 자리). 결과를 한글로
다시 저장해도 우리가 쓴 값이 그대로 남는다(태그76 속성 비트만 한글이 스스로 채움 — 그 값을 처음부터 씀).

── 건너뛰는 경우 (원래 배경 그대로, 사유를 로그로) ──────────────────────────────
  * 셀에 글자·개체가 있음 — 사진 위에 글자를 얹은 셀은 그림 개체로 바꾸면 배치가 달라진다.
  * 채우기 유형이 '크기에 맞추어'가 아님(바둑판·가운데 등), 그림+단색/그러데이션 채우기,
    투명도 등 추가 채우기 속성이 있음, 연결 그림인데 파일이 없음, 형식을 해석할 수 없는 그림.
벡터(WMF/EMF)·연결 그림·HWPX도 다룬다 — 그림의 '원본 크기' 프레임은 natural_frame, HWPX는 아래
HWPX 절 참고. 검증: 같은 문서의 셀 배경을 EMF·표준 WMF·배치형 WMF·연결 JPG로 바꾼 HWP와, 그것을
한글 2010이 HWPX로 저장한 문서 — 두 형식 모두 26쪽 전부가 원본 렌더와 같았다(사진 가장자리 보간 차이뿐).
해석이 조금이라도 어긋나면 아무것도 바꾸지 않는 쪽으로 떨어진다(빈 결과).
"""

from __future__ import annotations

import io
import os
import random
import re
import shutil
import struct
import tempfile
import zipfile
import zlib
from xml.sax.saxutils import escape

# DocInfo / BodyText 레코드 태그
TAG_ID_MAPPINGS = 17
TAG_BIN_DATA = 18
TAG_BORDER_FILL = 20
TAG_PARA_HEADER = 66
TAG_PARA_TEXT = 67
TAG_PARA_CHAR_SHAPE = 68
TAG_PARA_LINE_SEG = 69
TAG_CTRL_HEADER = 71
TAG_LIST_HEADER = 72
TAG_SHAPE_COMPONENT = 76
TAG_TABLE = 77
TAG_SHAPE_PICTURE = 85

ID_MAP_BORDER_FILL = 8          # ID_MAPPINGS의 테두리/배경 개수 자리
BIN_TYPE_MASK = 0x000F
BIN_LINK = 0
BIN_COMPRESS_MASK = 0x0030      # 0=문서 기본, 1=압축, 2=압축 안 함
FH_COMPRESSED = 0x01            # FileHeader 속성 bit0: 본문·DocInfo 압축

TBL_CTRL_ID = b" lbt"           # 'tbl '을 뒤집어 저장한다
GSO_CTRL_ID = b" osg"
PIC_CTRL_ID = b"cip$"

FILL_IMAGE = 2
FILL_MODE_STRETCH = 5           # 이미지 채우기 유형: 크기에 맞추어
FILL_BYTES = 32                 # BORDER_FILL에서 채우기 정보가 시작하는 위치

CELL_HAS_MARGIN = 0x00010000    # 셀 속성: 셀 자체 안 여백 지정(없으면 표의 안 여백)
PARA_COUNT_MASK = 0x7FFFFFFF
LINE_SEG_SIZE = 36
CTRL_MASK_GSO = 1 << 11         # 문단 컨트롤 마스크: 그리기 개체/표 등 확장 제어문자 11

# gso 공통 속성 — 같은 문서에서 셀 안 사진이 쓰던 값 그대로(0x042A2311): 글자처럼 취급(bit0) ·
#   세로 기준 문단(bit3-4=2) · 가로 기준 문단(bit8-9=3) · 쪽 영역 안으로 제한(bit13) · 너비/높이
#   기준 절대값(bit15-17=4, bit18-19=2) · 자리 차지(bit21-23=1) · 번호 종류 그림(bit26-28=1).
GSO_ATTR = 0x042A2311
SHAPE_PROP = 0x24080000         # Tag76 속성 — 한글 2010이 저장하는 그림의 값 그대로
BASELINE_RATIO = 0.85           # 줄 기준선 = 줄 높이 × 0.85 (한글이 그림 줄에 적는 값)
PIC_PX_UNIT = 75                # Tag85 원본 크기 = 픽셀 × 75

IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


# ─────────────────────────────────────────
# 레코드 입출력
# ─────────────────────────────────────────

def _records(data: bytes) -> list:
    """레코드 스트림 → [[tag, level, payload], ...]. 끝까지 정확히 떨어지지 않으면 예외."""
    out, pos, n = [], 0, len(data)
    while pos + 4 <= n:
        header = struct.unpack_from("<I", data, pos)[0]
        tag, level, size = header & 0x3FF, (header >> 10) & 0x3FF, (header >> 20) & 0xFFF
        head = 4
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, pos + 4)[0]
            head = 8
        if pos + head + size > n:
            raise ValueError("레코드가 잘려 있습니다")
        out.append([tag, level, bytes(data[pos + head: pos + head + size])])
        pos += head + size
    if pos != n:
        raise ValueError("레코드 끝에 해석할 수 없는 바이트가 있습니다")
    return out


def _pack(records: list) -> bytes:
    blob = bytearray()
    for tag, level, payload in records:
        if len(payload) >= 0xFFF:
            blob += struct.pack("<II", tag | (level << 10) | (0xFFF << 20), len(payload))
        else:
            blob += struct.pack("<I", tag | (level << 10) | (len(payload) << 20))
        blob += payload
    return bytes(blob)


def _inflate(raw: bytes, compressed: bool) -> bytes:
    return zlib.decompress(raw, -15) if compressed else raw


def _deflate(data: bytes, compressed: bool) -> bytes:
    if not compressed:
        return data
    c = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def _wstr(text: str) -> bytes:
    return struct.pack("<H", len(text)) + text.encode("utf-16-le")


# ─────────────────────────────────────────
# DocInfo: 그림 채우기 · BinData
# ─────────────────────────────────────────

class _ImageFill:
    """BORDER_FILL 하나의 그림 채우기 해석 결과."""

    def __init__(self, fill_id: int, rec: bytes):
        self.fill_id = fill_id
        self.reason = None
        self.mode = self.brightness = self.contrast = self.effect = 0
        self.bin_item = 0
        self.stripped = rec[:FILL_BYTES] + b"\0" * 8      # 같은 테두리, 채우기 없음(유형 0 + 추가 길이 0)
        fill_type = struct.unpack_from("<I", rec, FILL_BYTES)[0]
        if fill_type != FILL_IMAGE:
            self.reason = "그림과 색·그러데이션이 함께 칠해진 배경"
            return
        # 유형(4) 뒤 그림 정보: 채우기 유형(1) 밝기(1) 명암(1) 효과(1) BinItem(2), 이어서
        # 추가 채우기 속성 길이(4) + 투명도(1). 한글 2010이 저장한 47바이트 모양만 받는다.
        if len(rec) != FILL_BYTES + 4 + 6 + 5:
            self.reason = "배경 채우기 형식이 다름"
            return
        self.mode, self.brightness, self.contrast, self.effect, self.bin_item = \
            struct.unpack_from("<BbbBH", rec, FILL_BYTES + 4)
        if any(rec[FILL_BYTES + 10:]):
            self.reason = "투명도 등 추가 채우기 속성이 있는 배경"
        elif self.mode != FILL_MODE_STRETCH:
            self.reason = "채우기 유형이 '크기에 맞추어'가 아닌 배경"


def _read_docinfo(records: list) -> tuple:
    """(그림 채우기 {ID: _ImageFill}, BIN_DATA {그림 번호: (속성, 스트림 번호, 확장자)},
    BORDER_FILL 레코드 {ID: payload})."""
    fills, bins, borders = {}, {}, {}
    fill_index = bin_index = 0
    for tag, _level, rec in records:
        if tag == TAG_BORDER_FILL:
            fill_index += 1
            borders[fill_index] = rec
            if len(rec) >= FILL_BYTES + 4 and struct.unpack_from("<I", rec, FILL_BYTES)[0] & FILL_IMAGE:
                fills[fill_index] = _ImageFill(fill_index, rec)
        elif tag == TAG_BIN_DATA:
            bin_index += 1
            if len(rec) < 6:
                continue
            attr = struct.unpack_from("<H", rec, 0)[0]
            if (attr & BIN_TYPE_MASK) == BIN_LINK:
                # 연결 그림: 절대 경로 + 상대 경로(문서 폴더 기준), 각각 길이(2) + UTF-16
                paths, pos = [], 2
                for _ in range(2):
                    if pos + 2 > len(rec):
                        break
                    n = struct.unpack_from("<H", rec, pos)[0]
                    paths.append(rec[pos + 2: pos + 2 + 2 * n].decode("utf-16-le", "replace"))
                    pos += 2 + 2 * n
                bins[bin_index] = (attr, None, None, paths)
                continue
            stream, ext_len = struct.unpack_from("<HH", rec, 2)
            ext = rec[6: 6 + 2 * ext_len].decode("utf-16-le", "replace")
            bins[bin_index] = (attr, stream, ext, None)
    return fills, bins, borders


WMF_PLACEABLE = 0x9AC6CDD7


def _wmf_window_ext(data: bytes):
    """표준 WMF의 META_SETWINDOWEXT (w, h). 없으면 None (worker._wmf_window와 같은 순회)."""
    ext, off, guard = None, 18, 0
    while off + 6 <= len(data) and guard < 500000:
        size = struct.unpack_from("<I", data, off)[0]
        if size < 3:
            break
        func = struct.unpack_from("<H", data, off + 4)[0]
        if func == 0x020C and size * 2 >= 10:            # META_SETWINDOWEXT: y, x
            y, x = struct.unpack_from("<hh", data, off + 6)
            if x and y:
                ext = (abs(x), abs(y))
        if func == 0x0000:
            break
        off += size * 2
        guard += 1
    return ext


def natural_frame(data: bytes):
    """그림 데이터 → (원본 크기 프레임 가로, 세로 HWPUNIT, 픽셀 가로, 세로). 모르면 None.

    한글이 그림을 넣을 때 PICTURE '원본 크기'(@82)·자르기 사각형에 적는 값(실측 2026-12, 2010):
      래스터       = 픽셀 × 75
      EMF          = 헤더 rclBounds 가로·세로 × 75 (테스트 EMF 379×279 → 28425×20925)
      WMF(표준)    = META_SETWINDOWEXT × 75      (172×129 → 12900×9675)
      WMF(배치형)  = bbox ÷ 인치당 단위 × 7200    (400×300, 100 → 28800×21600)"""
    if len(data) >= 44 and struct.unpack_from("<I", data, 0)[0] == 1 and data[40:44] == b" EMF":
        left, top, right, bottom = struct.unpack_from("<4i", data, 8)
        w, h = abs(right - left), abs(bottom - top)
        return (w * PIC_PX_UNIT, h * PIC_PX_UNIT, w, h) if w and h else None
    if len(data) >= 22 and struct.unpack_from("<I", data, 0)[0] == WMF_PLACEABLE:
        left, top, right, bottom, inch = struct.unpack_from("<hhhhH", data, 6)
        if not inch or right == left or bottom == top:
            return None
        fw = round(abs(right - left) * 7200 / inch)
        fh = round(abs(bottom - top) * 7200 / inch)
        return fw, fh, max(1, round(fw / PIC_PX_UNIT)), max(1, round(fh / PIC_PX_UNIT))
    if len(data) >= 18 and struct.unpack_from("<H", data, 0)[0] in (1, 2) \
            and struct.unpack_from("<H", data, 2)[0] == 9:
        ext = _wmf_window_ext(data)
        if ext is None:
            return None
        w, h = ext
        return w * PIC_PX_UNIT, h * PIC_PX_UNIT, w, h
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except Exception:
        return None
    return (w * PIC_PX_UNIT, h * PIC_PX_UNIT, w, h) if w > 0 and h > 0 else None


def _read_linked(paths: list, doc_dir: str):
    """연결 그림 파일 바이트. 절대 경로 → 문서 폴더 기준 상대 경로 순(한글 2010과 같은 순서)."""
    candidates = []
    if paths:
        candidates.append(paths[0])
        if len(paths) > 1 and paths[1]:
            candidates.append(os.path.join(doc_dir, paths[1]))
        if doc_dir and paths[0]:
            candidates.append(os.path.join(doc_dir, os.path.basename(paths[0].replace("\\", "/"))))
    for path in candidates:
        try:
            if path and os.path.isfile(path):
                with open(path, "rb") as f:
                    return f.read()
        except OSError:
            continue
    return None


# ─────────────────────────────────────────
# 그림 개체 레코드 만들기
# ─────────────────────────────────────────

class _Placement:
    """셀 하나에 넣을 그림."""

    def __init__(self, cell_w, cell_h, fill, natural, name):
        self.w, self.h = cell_w, cell_h
        self.fill = fill
        self.frame_w, self.frame_h, self.px_w, self.px_h = natural
        self.name = name


def _picture_records(p: _Placement, level: int, z_order: int, instance: int) -> list:
    """gso CTRL_HEADER + SHAPE_COMPONENT(Tag76) + PICTURE(Tag85) — 한글 2010이 셀 안에 그림을
    넣어 저장한 레코드와 같은 배치(설명문 형식까지 같다)."""
    desc = _description(p)
    ctrl = (GSO_CTRL_ID
            + struct.pack("<IiiIIi", GSO_ATTR, 0, 0, p.w, p.h, z_order)
            + struct.pack("<4H", 0, 0, 0, 0)                 # 바깥 여백
            + struct.pack("<Ii", instance, 0)                 # 인스턴스 ID, 쪽 나눔 방지 꺼짐
            + _wstr(desc))
    shape = (PIC_CTRL_ID + PIC_CTRL_ID
             + struct.pack("<iiHHIIIIIhiiH", 0, 0, 0, 1, p.w, p.h, p.w, p.h,
                           SHAPE_PROP, 0, p.w // 2, p.h // 2, 1)
             + struct.pack("<6d", *IDENTITY)                  # 이동
             + struct.pack("<6d", *IDENTITY)                  # 배율(cur = init)
             + struct.pack("<6d", *IDENTITY))                 # 회전
    frame_w, frame_h = p.frame_w, p.frame_h
    pic = (struct.pack("<III", 0, 0, 0)                       # 테두리 색·굵기·속성(선 없음)
           + struct.pack("<8i", 0, 0, p.w, 0, p.w, p.h, 0, p.h)
           + struct.pack("<4i", 0, 0, frame_w, frame_h)       # 자르기 없음
           + struct.pack("<4H", 0, 0, 0, 0)                   # 안쪽 여백
           + struct.pack("<bbBH", p.fill.brightness, p.fill.contrast, p.fill.effect,
                         p.fill.bin_item)
           + struct.pack("<BII", 0, (instance + 1) & 0x7FFFFFFF, 0)
           + struct.pack("<ii", frame_w, frame_h))
    return [[TAG_CTRL_HEADER, level, ctrl],
            [TAG_SHAPE_COMPONENT, level + 1, shape],
            [TAG_SHAPE_PICTURE, level + 2, pic]]


def _description(p: "_Placement") -> str:
    """한글이 그림을 넣을 때 적는 개체 설명문과 같은 형식."""
    return (f"그림입니다.\r\n원본 그림의 이름: {p.name}\r\n"
            f"원본 그림의 크기: 가로 {p.px_w}pixel, 세로 {p.px_h}pixel")


GSO_CHARS = (struct.pack("<H", 11) + GSO_CTRL_ID + b"\0" * 8 + struct.pack("<H", 11))


def _blank_text(text: bytes) -> bool:
    """문단 글자가 공백·문단 끝뿐인가."""
    chars = struct.unpack_from(f"<{len(text) // 2}H", text)
    return all(c in (0x20, 0x09, 0x0D) for c in chars)


# ─────────────────────────────────────────
# 구역(BodyText) 처리
# ─────────────────────────────────────────

def _max_z(records: list) -> int:
    z = 0
    for tag, _level, rec in records:
        if tag == TAG_CTRL_HEADER and len(rec) >= 28 and rec[0:4] in (GSO_CTRL_ID, TBL_CTRL_ID):
            z = max(z, struct.unpack_from("<i", rec, 24)[0])
    return z


def _patch_section(records: list, fills: dict, plan_fill, z_start: int, rng) -> tuple:
    """구역 레코드에서 그림 배경 셀을 찾아 고칩니다. (새 레코드, 바꾼 셀 [...], 건너뛴 셀 [...]).

    plan_fill(fill) → ((프레임 가로, 세로, 픽셀 가로, 세로), 로그 이름) 또는 건너뛸 사유 문자열."""
    out = []
    done, skipped = [], []
    tables = set()              # 표(TABLE 레코드)가 열려 있는 레벨 — 그 레벨의 LIST_HEADER가 셀
    z = z_start
    i, n = 0, len(records)
    while i < n:
        tag, level, rec = records[i]
        if tag == TAG_TABLE:
            tables.add(level)
        elif tag == TAG_CTRL_HEADER:
            # 이 레벨 아래에서 다른 개체가 시작되면 앞 표의 셀 문맥은 끝난다.
            tables -= {lv for lv in tables if lv > level}

        is_cell = (tag == TAG_LIST_HEADER and level in tables and len(rec) >= 34)
        fill = fills.get(struct.unpack_from("<H", rec, 32)[0]) if is_cell else None
        if fill is None:
            out.append(records[i])
            i += 1
            continue

        # 셀 하나 = LIST_HEADER + 같은 레벨의 문단들(하위 레코드 포함). 문단 수만큼 모은다.
        para_count = struct.unpack_from("<H", rec, 0)[0]
        j = i + 1
        paras = []
        while j < n and len(paras) < para_count and records[j][0] == TAG_PARA_HEADER \
                and records[j][1] == level:
            k = j + 1
            while k < n and records[k][1] > level:
                k += 1
            paras.append((j, k))
            j = k
        cell_end = j
        col, row = struct.unpack_from("<HH", rec, 8)
        where = {"row": row + 1, "col": col + 1, "fill": fill.fill_id, "binItem": fill.bin_item}

        reason = fill.reason
        planned = None
        if reason is None:
            planned = plan_fill(fill)
            if isinstance(planned, str):
                reason, planned = planned, None
        body = records[paras[0][0]:paras[0][1]] if paras else []
        if reason is None:
            if len(paras) != 1 or para_count != 1:
                reason = "셀에 문단이 여러 개"
            else:
                head = body[0][2]
                kids = [r[0] for r in body[1:]]
                text = next((r[2] for r in body[1:] if r[0] == TAG_PARA_TEXT), None)
                if len(head) < 8 or struct.unpack_from("<I", head, 4)[0] != 0 \
                        or any(t not in (TAG_PARA_TEXT, TAG_PARA_CHAR_SHAPE, TAG_PARA_LINE_SEG)
                               for t in kids) \
                        or any(r[1] != level + 1 for r in body[1:]):
                    reason = "셀에 개체·조판 부호가 있음"
                elif text is not None and not _blank_text(text):
                    reason = "셀에 글자가 있음"
                elif TAG_PARA_CHAR_SHAPE not in kids or TAG_PARA_LINE_SEG not in kids \
                        or len(head) < 18:
                    reason = "셀 문단 형식이 다름"
        if reason is not None:
            skipped.append(dict(where, reason=reason))
            out.extend(records[i:cell_end])
            i = cell_end
            continue

        natural, name = planned
        cell_prop = struct.unpack_from("<I", rec, 4)[0]
        cell_w, cell_h = struct.unpack_from("<II", rec, 16)

        # 셀: 그림 뺀 테두리/배경 + 셀 자체 안 여백 0(그림이 셀 상자 전체를 채우게)
        cell = bytearray(rec)
        struct.pack_into("<I", cell, 4, cell_prop | CELL_HAS_MARGIN)
        struct.pack_into("<4H", cell, 24, 0, 0, 0, 0)
        struct.pack_into("<H", cell, 32, fill.new_id)
        out.append([tag, level, bytes(cell)])

        # 문단: 공백뿐인 글자를 '그림(확장 제어문자 8글자) + 문단 끝'으로. 글자 모양은 첫 것 하나,
        # 줄은 하나(높이 = 그림 높이).
        head = bytearray(body[0][2])
        nchars = struct.unpack_from("<I", head, 0)[0]
        struct.pack_into("<I", head, 0, (nchars & ~PARA_COUNT_MASK) | (len(GSO_CHARS) // 2 + 1))
        struct.pack_into("<I", head, 4, CTRL_MASK_GSO)
        struct.pack_into("<HHH", head, 12, 1, 0, 1)        # 글자 모양 수, 영역 태그 수, 줄 수
        char_shape = next(r[2] for r in body[1:] if r[0] == TAG_PARA_CHAR_SHAPE)
        seg = bytearray(next(r[2] for r in body[1:] if r[0] == TAG_PARA_LINE_SEG)[:LINE_SEG_SIZE])
        struct.pack_into("<I", seg, 0, 0)                   # 글자 위치
        struct.pack_into("<iii", seg, 8, cell_h, cell_h, round(cell_h * BASELINE_RATIO))
        new_body = [[TAG_PARA_HEADER, level, bytes(head)],
                    [TAG_PARA_TEXT, level + 1, GSO_CHARS + b"\x0d\x00"],
                    [TAG_PARA_CHAR_SHAPE, level + 1, struct.pack("<I", 0) + char_shape[4:8]],
                    [TAG_PARA_LINE_SEG, level + 1, bytes(seg)]]
        z += 1
        instance = rng.randrange(0x10000000, 0x7FFFFFF0)
        new_body.extend(_picture_records(_Placement(cell_w, cell_h, fill, natural, name),
                                         level + 1, z, instance))
        out.extend(new_body)
        done.append(dict(where, name=name, width=cell_w, height=cell_h))
        i = cell_end
    return out, done, skipped


# ─────────────────────────────────────────
# 진입점
# ─────────────────────────────────────────

def _section_names(ole) -> list:
    names = [e for e in ole.listdir()
             if len(e) == 2 and e[0] == "BodyText" and e[1].startswith("Section")]
    names.sort(key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
    return names


def _assign_fill_ids(docinfo: list, fills: dict, borders: dict, used: set) -> list:
    """쓰인 그림 채우기마다 '그림 뺀' 테두리/배경 ID를 정하고, 없으면 DocInfo에 추가합니다."""
    by_bytes = {}
    for fill_id, rec in borders.items():
        by_bytes.setdefault(rec, fill_id)
    added = []
    next_id = len(borders) + 1
    for fill_id in sorted(used):
        fill = fills[fill_id]
        found = by_bytes.get(fill.stripped)
        if found is None:
            found = next_id
            next_id += 1
            by_bytes[fill.stripped] = found
            added.append(fill.stripped)
        fill.new_id = found
    if not added:
        return docinfo
    last = max(i for i, r in enumerate(docinfo) if r[0] == TAG_BORDER_FILL)
    level = docinfo[last][1]
    out = docinfo[:last + 1] + [[TAG_BORDER_FILL, level, rec] for rec in added] + docinfo[last + 1:]
    for r in out:
        if r[0] == TAG_ID_MAPPINGS and len(r[2]) >= 4 * (ID_MAP_BORDER_FILL + 1):
            buf = bytearray(r[2])
            count = struct.unpack_from("<I", buf, 4 * ID_MAP_BORDER_FILL)[0]
            if count != len(borders):
                raise ValueError("테두리/배경 개수가 맞지 않습니다")
            struct.pack_into("<I", buf, 4 * ID_MAP_BORDER_FILL, count + len(added))
            r[2] = bytes(buf)
            return out
    raise ValueError("ID_MAPPINGS를 찾지 못했습니다")


class _Document:
    """읽기 전용으로 연 HWP의 DocInfo·구역 레코드와 그림 크기 조회."""

    def __init__(self, hwp_path: str):
        import olefile
        self.ole = olefile.OleFileIO(hwp_path)
        header = self.ole.openstream("FileHeader").read()
        self.compressed = bool(struct.unpack_from("<I", header, 36)[0] & FH_COMPRESSED)
        self.docinfo = _records(_inflate(self.ole.openstream("DocInfo").read(), self.compressed))
        self.fills, self.bins, self.borders = _read_docinfo(self.docinfo)
        self.sections = [(e, _records(_inflate(self.ole.openstream(e).read(), self.compressed)))
                         for e in _section_names(self.ole)]
        self._natural = {}
        self.doc_dir = os.path.dirname(os.path.abspath(hwp_path))

    def plan_fill(self, fill):
        """(원본 크기 프레임·픽셀, 로그 이름) 또는 건너뛸 사유."""
        entry = self.bins.get(fill.bin_item)
        if entry is None:
            return "배경 그림 데이터를 찾지 못함"
        if fill.bin_item not in self._natural:
            self._natural[fill.bin_item] = natural_frame(self._data(entry) or b"")
        if self._natural[fill.bin_item] is None:
            if entry[1] is None:
                return "연결된 그림 파일을 찾지 못함"
            return "그림 형식을 해석하지 못함"
        return self._natural[fill.bin_item], self.stream_name(fill.bin_item)

    def _data(self, entry):
        attr, stream, ext, paths = entry
        if stream is None:
            return _read_linked(paths, self.doc_dir)
        try:
            raw = self.ole.openstream(["BinData", f"BIN{stream:04X}.{ext}"]).read()
        except Exception:
            return None
        mode = (attr & BIN_COMPRESS_MASK) >> 4
        if mode == 1 or (mode == 0 and self.compressed):
            try:
                return zlib.decompress(raw, -15)
            except zlib.error:
                pass
        return raw

    def stream_name(self, bin_item: int):
        """그림 번호 → 로그에 쓸 이름: BinData 스트림 이름, 연결 그림은 파일 이름."""
        entry = self.bins.get(bin_item)
        if entry is None:
            return None
        _attr, stream, ext, paths = entry
        if stream is None:
            return os.path.basename((paths or [""])[0].replace("\\", "/")) or "연결 그림"
        return f"BIN{stream:04X}.{ext}"

    def patch(self, seed: int):
        """모든 구역을 고칩니다. ([(구역, 새 레코드)], 바꾼 셀, 건너뛴 셀)."""
        rng = random.Random(seed)
        z = max([_max_z(records) for _e, records in self.sections] + [0])
        patched, done_all, skipped_all = [], [], []
        for entry, records in self.sections:
            new_records, done, skipped = _patch_section(records, self.fills, self.plan_fill, z, rng)
            z += len(done)
            if done:
                patched.append((entry, new_records))
            done_all.extend(done)
            skipped_all.extend(skipped)
        for cell in skipped_all:
            cell["name"] = self.stream_name(cell["binItem"])
        return patched, done_all, skipped_all

    def close(self):
        try:
            self.ole.close()
        except Exception:
            pass


def scan_hwp(hwp_path: str) -> dict:
    """읽기 전용: {"cells": 꺼낼 수 있는 셀 수, "skipped": 건너뛸 셀 수}. 실패하면 0, 0."""
    try:
        doc = _Document(hwp_path)
    except Exception:
        return {"cells": 0, "skipped": 0}
    try:
        for fill in doc.fills.values():
            fill.new_id = 0
        _patched, done, skipped = doc.patch(0)
        return {"cells": len(done), "skipped": len(skipped)}
    except Exception:
        return {"cells": 0, "skipped": 0}
    finally:
        doc.close()


def extract_hwp(src: str, dest: str) -> dict:
    """src(HWP)의 셀 배경 그림을 그림 개체로 꺼내 dest에 씁니다.

    결과 {"done": [...], "skipped": [...]}. done이 비면 dest를 만들지 않는다.
    해석·쓰기 중 예외는 그대로 올린다(호출자가 원본으로 계속 진행)."""
    doc = _Document(src)
    try:
        # 1차: 대상 셀만 고른다(새 테두리/배경 ID는 아직 모름) → ID를 정하고 2차로 실제로 고친다.
        for fill in doc.fills.values():
            fill.new_id = 0
        _p, done, skipped = doc.patch(0)
        if not done:
            return {"done": [], "skipped": skipped}
        docinfo = _assign_fill_ids(doc.docinfo, doc.fills, doc.borders, {c["fill"] for c in done})
        patched, done, skipped = doc.patch(os.path.getsize(src))
        streams = {"/".join(entry): _deflate(_pack(records), doc.compressed)
                   for entry, records in patched}
        streams["DocInfo"] = _deflate(_pack(docinfo), doc.compressed)
    finally:
        doc.close()
    _write_ole(src, dest, streams)
    return {"done": done, "skipped": skipped}


STGM_READWRITE = 0x00000002
STGM_SHARE_EXCLUSIVE = 0x00000010
STGM_CREATE = 0x00001000


def _write_ole(src: str, dest: str, streams: dict):
    """src를 복사해 streams {"BodyText/Section0": bytes, "DocInfo": bytes}를 바꿔 쓰고, 빈 섹터 없이
    dest에 저장합니다(StgOpenStorage는 비ASCII 경로에서 실패할 수 있어 임시 사본에서 작업)."""
    import pythoncom

    fd, work = tempfile.mkstemp(suffix=".hwp")
    os.close(fd)
    fd, packed = tempfile.mkstemp(suffix=".hwp")
    os.close(fd)
    try:
        shutil.copy2(src, work)
        storage = pythoncom.StgOpenStorage(work, None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE)
        for path, data in streams.items():
            parts = path.split("/")
            holders = [storage]
            for part in parts[:-1]:
                holders.append(holders[-1].OpenStorage(part, None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE,
                                                       None, 0))
            stream = holders[-1].OpenStream(parts[-1], None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE, 0)
            stream.SetSize(len(data))
            stream.Seek(0, 0)
            stream.Write(data)
            del stream
            for holder in reversed(holders[1:]):
                holder.Commit(0)
            del holders
        storage.Commit(0)
        out = pythoncom.StgCreateDocfile(packed, STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE, 0)
        storage.CopyTo(None, None, out)
        out.SetClass(storage.Stat(0)[8])
        out.Commit(0)
        del out
        del storage
        shutil.copyfile(packed, dest)
    finally:
        for path in (work, packed):
            try:
                os.remove(path)
            except OSError:
                pass


# ─────────────────────────────────────────
# HWPX (ZIP + XML)
# ─────────────────────────────────────────
#
# 같은 일을 XML로 한다(실측 2026-12: 한글 2010이 HWPX로 저장한 문서, 2022 문서의 그림 모양).
#   * header.xml `<hh:borderFill>`의 `<hc:fillBrush><hc:imgBrush mode="TOTAL"><hc:img
#     binaryItemIDRef=… bright contrast effect alpha/></hc:imgBrush></hc:fillBrush>`가 그림 채우기
#     (TOTAL = 크기에 맞추어). 채우기 없는 테두리/배경은 fillBrush 자체가 없다 → 그것을 뺀 것과
#     같은 borderFill을 찾거나 끝에 추가(id = 최대+1, `<hh:borderFills itemCnt>` += 1).
#   * 셀 `<hp:tc … hasMargin borderFillIDRef>` → hasMargin="1", 새 ID, `<hp:cellMargin>` 0.
#   * 빈 문단의 run을 `<hp:run><hp:pic …/><hp:t/></hp:run>`으로, lineseg를 그림 높이로.
#   * `<hp:pic>` 자식 순서는 판본마다 다르다 — 5.0(한글 2010): … imgRect, imgClip, inMargin, hc:img,
#     effects / 5.1+(2018 이후): hc:img, imgRect, imgClip, inMargin, imgDim, effects. imgClip 표기도
#     5.0은 left/right/top/bottom 속성에 차례로 L, T, R, B를 쓴다(hwp_rotation.hwpx_clip_order).
#   * curSz는 한글이 0(=원래 크기)으로 적기도 하지만 실제 크기를 적는다 — 사이즈 조정이 이 값으로
#     표시 해상도를 잰다.

HX_BORDER_FILL_RE = re.compile(r"<hh:borderFill\b[^>]*>.*?</hh:borderFill>", re.S)
HX_FILL_BRUSH_RE = re.compile(r"<hc:fillBrush\b[^>]*>(.*?)</hc:fillBrush>", re.S)
HX_IMG_BRUSH_RE = re.compile(r'^\s*<hc:imgBrush\b[^>]*\bmode="([^"]*)"[^>]*>\s*(<hc:img\b[^>]*/>)\s*</hc:imgBrush>\s*$', re.S)
HX_ITEM_RE = re.compile(r"<(?:\w+:)?item\b[^>]*?/>")
HX_SECTION_RE = re.compile(r"^Contents/section\d+\.xml$", re.I)
HX_EFFECTS = {"REAL_PIC", "GRAY_SCALE", "BLACK_WHITE"}


def _xattr(tag: str, name: str):
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return m.group(1) if m else None


def _xset(tag: str, name: str, value) -> str:
    """시작 태그의 속성 하나를 바꾸거나(없으면) 덧붙인다."""
    if _xattr(tag, name) is not None:
        return re.sub(rf'\b{name}="[^"]*"', f'{name}="{value}"', tag, count=1)
    end = tag.rstrip()
    close = "/>" if end.endswith("/>") else ">"
    return end[: -len(close)].rstrip() + f' {name}="{value}"' + close


class _HxFill:
    """header.xml borderFill 하나의 그림 채우기."""

    def __init__(self, fill_id: str, block: str):
        self.fill_id = fill_id
        self.reason = None
        self.ref = None
        self.bright = self.contrast = 0
        self.effect = "REAL_PIC"
        self.new_id = None
        brush = HX_FILL_BRUSH_RE.search(block)
        self.stripped = HX_FILL_BRUSH_RE.sub("", block, count=1)
        m = HX_IMG_BRUSH_RE.match(brush.group(1)) if brush else None
        if m is None:
            self.reason = "그림과 색·그러데이션이 함께 칠해진 배경"
            return
        img = m.group(2)
        self.ref = _xattr(img, "binaryItemIDRef")
        self.bright = _xattr(img, "bright") or "0"
        self.contrast = _xattr(img, "contrast") or "0"
        self.effect = _xattr(img, "effect") or "REAL_PIC"
        if m.group(1) != "TOTAL":
            self.reason = "채우기 유형이 '크기에 맞추어'가 아닌 배경"
        elif (_xattr(img, "alpha") or "0") not in ("0", "0.0"):
            self.reason = "투명도가 있는 배경"


def _hx_key(block: str) -> str:
    """id를 뺀 borderFill — 같은 테두리·채우기인지 비교용."""
    return re.sub(r'(<hh:borderFill\b[^>]*?)\s\bid="[^"]*"', r"\1", block, count=1)


def _hx_elements(text: str, name: str):
    """text 안의 <name …>…</name> 요소 (시작, 끝) — 같은 이름이 안에 중첩돼도 짝을 맞춘다."""
    opener = re.compile(rf"<{name}[\s>/]|</{name}>")
    stack, out = [], []
    for m in opener.finditer(text):
        if m.group(0).startswith("</"):
            if stack:
                out.append((stack.pop(), m.end()))
        else:
            gt = text.index(">", m.start())
            if text[gt - 1] == "/":
                out.append((m.start(), gt + 1))
            else:
                stack.append(m.start())
    return sorted(out)


class _HxDocument:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self.doc_dir = os.path.dirname(self.path)
        with zipfile.ZipFile(self.path) as zf:
            self.names = zf.namelist()
            lower = {n.lower(): n for n in self.names}
            self.header_name = lower.get("contents/header.xml")
            self.header = zf.read(self.header_name).decode("utf-8")
            hpf = next(n for n in self.names if n.lower().endswith(".hpf"))
            manifest = zf.read(hpf).decode("utf-8")
            version = zf.read(lower["version.xml"]).decode("utf-8", "replace") \
                if "version.xml" in lower else ""
            self.sections = [(n, zf.read(n).decode("utf-8"))
                             for n in sorted(self.names, key=lambda n: int(re.sub(r"\D", "", n) or 0))
                             if HX_SECTION_RE.match(n)]
            self.items = {}
            for tag in HX_ITEM_RE.findall(manifest):
                item_id, href = _xattr(tag, "id"), _xattr(tag, "href")
                if item_id and href:
                    self.items[item_id] = (href, _xattr(tag, "isEmbeded") != "0")
            self._entries = {item_id: lower[href.lower()]                # 포함 그림 → zip 항목
                             for item_id, (href, embedded) in self.items.items()
                             if embedded and href.lower() in lower}
        m = re.search(r'<\w+:HCFVersion\b[^>]*?\bmajor="(\d+)"[^>]*?\bminor="(\d+)"', version)
        self.new_format = not (m and (int(m.group(1)), int(m.group(2))) < (5, 1))
        self.clip_order = (("left", "top", "right", "bottom") if self.new_format
                           else ("left", "right", "top", "bottom"))
        self.has_dim = any("<hp:imgDim" in text for _n, text in self.sections)
        self.fills, self.borders = {}, {}
        for block in HX_BORDER_FILL_RE.findall(self.header):
            fill_id = _xattr(block[:block.index(">")], "id")
            self.borders[fill_id] = block
            if "<hc:imgBrush" in block:
                self.fills[fill_id] = _HxFill(fill_id, block)
        self._natural = {}

    def picture_bytes(self, ref: str):
        href, embedded = self.items.get(ref, (None, True))
        if href is None:
            return None
        if embedded:
            entry = self._entries.get(ref)
            if entry is None:
                return None
            with zipfile.ZipFile(self.path) as zf:
                return zf.read(entry)
        return _read_linked([href], self.doc_dir)

    def name_of(self, ref: str) -> str:
        href, _embedded = self.items.get(ref, (ref or "", True))
        return os.path.basename(href.replace("\\", "/")) or (ref or "")

    def plan_fill(self, fill: _HxFill):
        if fill.ref not in self.items:
            return "배경 그림 데이터를 찾지 못함"
        if fill.ref not in self._natural:
            self._natural[fill.ref] = natural_frame(self.picture_bytes(fill.ref) or b"")
        if self._natural[fill.ref] is None:
            return ("연결된 그림 파일을 찾지 못함" if not self.items[fill.ref][1]
                    else "그림 형식을 해석하지 못함")
        return self._natural[fill.ref]

    def patch(self, seed: int):
        """([(구역 이름, 새 XML)], 바꾼 셀, 건너뛴 셀)."""
        rng = random.Random(seed)
        z = 0
        for _n, text in self.sections:
            for v in re.findall(r'\bzOrder="(-?\d+)"', text):
                z = max(z, int(v))
        patched, done_all, skipped_all = [], [], []
        for name, text in self.sections:
            edits = []
            for start, end in _hx_elements(text, "hp:tc"):
                head_end = text.index(">", start) + 1
                head = text[start:head_end]
                fill = self.fills.get(_xattr(head, "borderFillIDRef"))
                if fill is None:
                    continue
                block = text[start:end]
                cell = self._cell_info(block)
                where = {"row": cell["row"] + 1, "col": cell["col"] + 1, "fill": fill.fill_id,
                         "binItem": fill.ref, "name": self.name_of(fill.ref)}
                reason = fill.reason or cell["reason"]
                natural = None
                if reason is None:
                    natural = self.plan_fill(fill)
                    if isinstance(natural, str):
                        reason, natural = natural, None
                if reason is not None:
                    skipped_all.append(dict(where, reason=reason))
                    continue
                if any(s < end and start < e for s, e, _ in edits):
                    continue                     # 중첩(겹침) — 바깥 셀은 비어 있지 않아 이미 걸러진다
                z += 1
                new_block = self._rewrite_cell(block, cell, fill, natural, z, rng)
                edits.append((start, end, new_block))
                done_all.append(dict(where, width=cell["w"], height=cell["h"]))
            if edits:
                out, last = [], 0
                for start, end, new in sorted(edits):
                    out.append(text[last:start])
                    out.append(new)
                    last = end
                out.append(text[last:])
                patched.append((name, "".join(out)))
        return patched, done_all, skipped_all

    @staticmethod
    def _cell_info(block: str) -> dict:
        info = {"row": 0, "col": 0, "w": 0, "h": 0, "reason": None}
        addr = re.search(r"<hp:cellAddr\b[^>]*/>", block)
        size = re.search(r"<hp:cellSz\b[^>]*/>", block)
        if addr:
            info["col"] = int(_xattr(addr.group(0), "colAddr") or 0)
            info["row"] = int(_xattr(addr.group(0), "rowAddr") or 0)
        if size:
            info["w"] = int(_xattr(size.group(0), "width") or 0)
            info["h"] = int(_xattr(size.group(0), "height") or 0)
        if not (info["w"] > 0 and info["h"] > 0) or "<hp:cellMargin" not in block:
            info["reason"] = "셀 형식이 다름"
            return info
        paras = _hx_elements(block, "hp:p")
        if len(paras) != 1:
            info["reason"] = "셀에 문단이 여러 개"
            return info
        p_start, p_end = paras[0]
        para = block[p_start:p_end]
        inner = para[para.index(">") + 1: para.rindex("</hp:p>")] if para.endswith("</hp:p>") else ""
        rest = re.sub(r"<hp:linesegarray>.*?</hp:linesegarray>", "", inner, flags=re.S)
        rest = re.sub(r"<hp:run\b[^>]*/>", "", rest)
        rest = re.sub(r"<hp:t\s*/>|<hp:t>[ \t]*</hp:t>", "", rest)
        rest = re.sub(r"<hp:run\b[^>]*>\s*</hp:run>", "", rest)
        if rest.strip():
            info["reason"] = "셀에 글자·개체가 있음"
            return info
        if "<hp:run" not in inner:
            info["reason"] = "셀 문단 형식이 다름"
            return info
        info["para"] = (p_start, p_end)
        return info

    def _rewrite_cell(self, block: str, cell: dict, fill: _HxFill, natural, z: int, rng) -> str:
        w, h = cell["w"], cell["h"]
        head_end = block.index(">") + 1
        head = _xset(_xset(block[:head_end], "hasMargin", "1"), "borderFillIDRef", fill.new_id)
        block = head + block[head_end:]
        block = re.sub(r"<hp:cellMargin\b[^>]*/>",
                       '<hp:cellMargin left="0" right="0" top="0" bottom="0"/>', block, count=1)
        p_start, p_end = _hx_elements(block, "hp:p")[0]
        para = block[p_start:p_end]
        p_head = para[:para.index(">") + 1]
        run = re.search(r"<hp:run\b[^>]*?(/?)>", para).group(0)
        char_pr = _xattr(run, "charPrIDRef") or "0"
        seg = re.search(r"<hp:lineseg\b[^>]*/>", para)
        new_para = (p_head + f'<hp:run charPrIDRef="{char_pr}">'
                    + self._pic_xml(fill, natural, w, h, z, rng) + "<hp:t/></hp:run>")
        if seg:
            line = seg.group(0)
            for key, value in (("textpos", 0), ("vertsize", h), ("textheight", h),
                               ("baseline", round(h * BASELINE_RATIO))):
                line = _xset(line, key, value)
            new_para += f"<hp:linesegarray>{line}</hp:linesegarray>"
        new_para += "</hp:p>"
        return block[:p_start] + new_para + block[p_end:]

    def _pic_xml(self, fill: _HxFill, natural, w: int, h: int, z: int, rng) -> str:
        fw, fh, px_w, px_h = natural
        place = _Placement(w, h, fill, natural, self.name_of(fill.ref))
        ident = '<hc:{0} e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
        rendering = ("<hp:renderingInfo>" + ident.format("transMatrix") + ident.format("scaMatrix")
                     + ident.format("rotMatrix") + "</hp:renderingInfo>")
        rotation = (f'<hp:rotationInfo angle="0" centerX="{w // 2}" centerY="{h // 2}" rotateimage="1"/>'
                    if self.new_format else '<hp:rotationInfo angle="0"/>')
        img = (f'<hc:img binaryItemIDRef="{fill.ref}" bright="{fill.bright}" '
               f'contrast="{fill.contrast}" effect="{fill.effect}" alpha="0"/>')
        rect = (f'<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="{w}" y="0"/>'
                f'<hc:pt2 x="{w}" y="{h}"/><hc:pt3 x="0" y="{h}"/></hp:imgRect>')
        clip = "<hp:imgClip " + " ".join(
            f'{k}="{v}"' for k, v in zip(self.clip_order, (0, 0, fw, fh))) + "/>"
        margin = '<hp:inMargin left="0" right="0" top="0" bottom="0"/>'
        if self.new_format:
            dim = f'<hp:imgDim dimwidth="{fw}" dimheight="{fh}"/>' if self.has_dim else ""
            body = img + rect + clip + margin + dim + "<hp:effects/>"
        else:
            body = rect + clip + margin + img + "<hp:effects/>"
        pic_id = rng.randrange(0x10000000, 0x7FFFFFF0)
        inst = rng.randrange(0x10000000, 0x7FFFFFF0)
        comment = escape(_description(place)).replace("\r\n", "\n")
        return (f'<hp:pic id="{pic_id}" zOrder="{z}" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" '
                f'textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" href="" groupLevel="0" '
                f'instid="{inst}" reverse="0">'
                f'<hp:offset x="0" y="0"/><hp:orgSz width="{w}" height="{h}"/>'
                f'<hp:curSz width="{w}" height="{h}"/><hp:flip horizontal="0" vertical="0"/>'
                + rotation + rendering + body
                + f'<hp:sz width="{w}" widthRelTo="ABSOLUTE" height="{h}" heightRelTo="ABSOLUTE" protect="0"/>'
                '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" '
                'holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" '
                'vertOffset="0" horzOffset="0"/>'
                '<hp:outMargin left="0" right="0" top="0" bottom="0"/>'
                f"<hp:shapeComment>{comment}</hp:shapeComment></hp:pic>")

    def assign_fill_ids(self, used: set) -> str:
        """쓰인 그림 채우기마다 '그림 뺀' borderFill ID를 정하고, 새 header.xml을 돌려준다."""
        by_key = {}
        for fill_id, block in self.borders.items():
            by_key.setdefault(_hx_key(block), fill_id)
        next_id = max([int(i) for i in self.borders if i and i.isdigit()] + [0]) + 1
        added = []
        for fill_id in sorted(used, key=lambda v: int(v) if v.isdigit() else 0):
            fill = self.fills[fill_id]
            key = _hx_key(fill.stripped)
            found = by_key.get(key)
            if found is None:
                found = str(next_id)
                next_id += 1
                by_key[key] = found
                added.append(re.sub(r'(<hh:borderFill\b[^>]*?\bid=")[^"]*"', rf'\g<1>{found}"',
                                    fill.stripped, count=1))
            fill.new_id = found
        header = self.header
        if added:
            m = re.search(r"<hh:borderFills\b[^>]*>", header)
            close = header.index("</hh:borderFills>", m.end())
            header = header[:close] + "".join(added) + header[close:]
            count = _xattr(m.group(0), "itemCnt")
            if count is not None:
                header = header.replace(m.group(0), _xset(m.group(0), "itemCnt", int(count) + len(added)), 1)
        return header


def scan_hwpx(path: str) -> dict:
    try:
        doc = _HxDocument(path)
        _p, done, skipped = doc.patch(0)
        return {"cells": len(done), "skipped": len(skipped)}
    except Exception:
        return {"cells": 0, "skipped": 0}


def extract_hwpx(src: str, dest: str) -> dict:
    """src(HWPX)의 셀 배경 그림을 그림 개체로 꺼내 dest에 씁니다(extract_hwp와 같은 약속)."""
    doc = _HxDocument(src)
    _p, done, skipped = doc.patch(0)
    if not done:
        return {"done": [], "skipped": skipped}
    header = doc.assign_fill_ids({c["fill"] for c in done})
    patched, done, skipped = doc.patch(os.path.getsize(src))
    replaced = dict(patched)
    replaced[doc.header_name] = header
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for info in zin.infolist():
            data = replaced[info.filename].encode("utf-8") if info.filename in replaced \
                else zin.read(info.filename)
            zout.writestr(info, data)            # mimetype 등 원래 압축 방식 그대로
    return {"done": done, "skipped": skipped}


def scan(path: str) -> dict:
    """HWP/HWPX 공용 스캔(읽기 전용)."""
    return scan_hwpx(path) if zipfile.is_zipfile(path) else scan_hwp(path)


def extract(src: str, dest: str) -> dict:
    """HWP/HWPX 공용 꺼내기."""
    return extract_hwpx(src, dest) if zipfile.is_zipfile(src) else extract_hwp(src, dest)
