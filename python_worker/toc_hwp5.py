"""HWP 5.0 reader for 목차 검토 — the read side of KS-Tracker's `ks_tracker/hwp5.py`
(same owner; verified there against 한글's own text, 760,933 chars), copied so the
worker has no dependency on that repo. Changes from the original (2026-12-19):
  * writing removed (this module only reads);
  * `Para.lst` — the LIST_HEADER record the paragraph belongs to (None at the top of
    a section): 한글's scan reports nested text by list, so pages are mapped per list;
  * `Para.caption` — the paragraph is in a table/object caption (the caption list is
    the LIST_HEADER right after the control, before its TABLE / SHAPE_COMPONENT);
  * paragraphs under the section definition (`secd`) are its 바탕쪽, labelled so.

Original description:

HWP 5.0 files, read and written without Hangul. Pure logic — no Qt.

A .hwp is an OLE compound file. `FileHeader` says whether the other streams
are compressed (raw deflate); `DocInfo` holds the shared tables (fonts, char
shapes, …) and `BodyText/Section<n>` the text, each a flat list of records:
a 32-bit header (tag 10 bits · level 10 bits · size 12 bits, 0xFFF = the
real size follows in 32 bits) and a body. The level makes the list a tree:
a paragraph (PARA_HEADER, level L) is followed by its own records at L + 1
(PARA_TEXT, PARA_CHAR_SHAPE, PARA_LINE_SEG, PARA_RANGE_TAG) and by the
controls anchored in it (CTRL_HEADER, L + 1); a table cell, a footnote or a
header is a LIST_HEADER whose paragraphs sit beside it, one level deeper than
the control.

The text of a paragraph is UTF-16 with control characters below 32: most
take one code unit, but the "inline" and "extended" controls (tab, table,
footnote, field, …) take eight — the code, six units of data, the code
again. Positions everywhere (char shape runs, range tags, cached lines) count
code units, so `Para.units` keeps the paragraph exactly as stored.

Streams are written back through Windows' own compound-file code
(pythoncom → ole32), as in KS-AutoCover: the file is copied and only the
changed streams are replaced.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import pythoncom

# ─────────────────────── Record tags ───────────────────────

TAG_DOCUMENT_PROPERTIES = 16
TAG_ID_MAPPINGS = 17
TAG_TRACKCHANGE = 32            # DocInfo: 변경 추적 settings; bit 0 of its first u32 = 기록 중
TRACK_RECORDING = 1 << 0
TAG_FACE_NAME = 19
TAG_CHAR_SHAPE = 21
TAG_STYLE = 26
TAG_TRACK_CHANGE = 96
TAG_TRACK_CHANGE_AUTHOR = 97

TAG_PARA_HEADER = 66
TAG_PARA_TEXT = 67
TAG_PARA_CHAR_SHAPE = 68
TAG_PARA_LINE_SEG = 69
TAG_PARA_RANGE_TAG = 70
TAG_CTRL_HEADER = 71
TAG_LIST_HEADER = 72
TAG_TABLE = 77
TAG_CTRL_DATA = 87

# ID_MAPPINGS: one count per DocInfo table, in this order
IDMAP_CHAR_SHAPE = 9

# FileHeader flags (offset 36)
FILE_COMPRESSED = 1 << 0
FILE_PASSWORD = 1 << 1
FILE_DISTRIBUTION = 1 << 2
FILE_DRM = 1 << 4
FILE_TRACK_CHANGES = 1 << 14

SIGNATURE = b"HWP Document File"

# Control characters that take 8 code units (code, 6 units of data, code)
WIDE_CONTROLS = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23})
# The extended ones among them have a CTRL_HEADER, in the order they appear
EXTENDED_CONTROLS = frozenset({1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23})
CH_TAB, CH_LINE_BREAK, CH_PARA_END = 9, 10, 13
CH_FIELD_BEGIN, CH_FIELD_END = 3, 4
CH_HYPHEN, CH_NBSPACE, CH_FIXED_SPACE = 24, 30, 31

STGM_READ, STGM_READWRITE = 0x0, 0x2
STGM_SHARE_EXCLUSIVE, STGM_SHARE_DENY_WRITE = 0x10, 0x20
STGM_CREATE = 0x1000
STGTY_STORAGE = 1


class HwpError(Exception):
    """The file is not an HWP 5.0 document this program can read or write."""


# ─────────────────────── Records ───────────────────────

@dataclass
class Record:
    tag: int
    level: int
    data: bytes


def parse_records(data: bytes) -> list[Record]:
    out: list[Record] = []
    pos, end = 0, len(data)
    while pos < end:
        if pos + 4 > end:
            raise HwpError("레코드가 잘렸습니다")
        (head,) = struct.unpack_from("<I", data, pos)
        pos += 4
        tag, level, size = head & 0x3FF, (head >> 10) & 0x3FF, head >> 20
        if size == 0xFFF:
            if pos + 4 > end:
                raise HwpError("레코드가 잘렸습니다")
            (size,) = struct.unpack_from("<I", data, pos)
            pos += 4
        if pos + size > end:
            raise HwpError("레코드가 잘렸습니다")
        out.append(Record(tag, level, data[pos:pos + size]))
        pos += size
    return out


def build_records(records: list[Record]) -> bytes:
    parts: list[bytes] = []
    for r in records:
        size = len(r.data)
        if size >= 0xFFF:
            parts.append(struct.pack("<II", r.tag | (r.level << 10) | (0xFFF << 20), size))
        else:
            parts.append(struct.pack("<I", r.tag | (r.level << 10) | (size << 20)))
        parts.append(r.data)
    return b"".join(parts)


def ctrl_id(rec: Record) -> str:
    """A CTRL_HEADER's four-letter id as Hangul names it ('tbl ', 'fn  ', …)."""
    return rec.data[:4][::-1].decode("latin-1") if len(rec.data) >= 4 else ""


# ─────────────────────── Paragraphs ───────────────────────

@dataclass
class Para:
    """One paragraph anywhere in a section — body, table cell, footnote,
    header, text box — with the indices of its records in the section's
    list, so it can be changed in place."""
    section: int
    header: int                     # index of PARA_HEADER
    level: int
    units: list[int]                # the text as stored, code units, PARA_END included
    text_rec: int | None = None
    shape_rec: int | None = None
    seg_rec: int | None = None
    tag_rec: int | None = None
    where: str = "본문"             # for people: 본문 · 표 3 (2행 1열) · 각주 · 머리말 …
    tracked: list[tuple[int, int, int]] = field(default_factory=list)   # range tags: (start, end, tag)
    # The control this paragraph is inside: (PARA_HEADER index of the
    # paragraph the control is anchored in, the control's number among that
    # paragraph's extended controls) — None at the top of the section
    parent: tuple[int, int] | None = None
    lst: int | None = None          # index of the LIST_HEADER this paragraph is in (목차 검토)
    caption: bool = False           # in a table/object caption (목차 검토)

    def deleted(self) -> list[tuple[int, int]]:
        """Spans removed under 변경 내용 추적: still stored, not shown."""
        return [(s, e) for s, e, t in self.tracked if t >> 24 == TRACK_DELETE]


# PARA_RANGE_TAG kinds (high 8 bits; the low 24 bits are the data)
TAG_KIND_STYLE = 1              # 글자 스타일 (data = style number)
TAG_KIND_MARKPEN = 2            # 형광펜 (data = COLORREF)
TRACK_INSERT = 0x10             # 변경 내용 추적 (data = TRACK_CHANGE number): inserted …
TRACK_DELETE = 0x11             # … removed (still in the text, not shown) …
TRACK_CHAR_SHAPE = 0x12         # … char shape changed …
TRACK_PARA_SHAPE = 0x13         # … paragraph shape changed


@dataclass
class Section:
    records: list[Record]
    paras: list[Para]


CONTEXT_NAMES = {
    "tbl ": "표", "fn  ": "각주", "en  ": "미주", "head": "머리말", "foot": "꼬리말",
    "gso ": "개체", "tcmt": "숨은 설명", "%%me": "메모", "secd": "바탕쪽",
}
# Records that end a control's caption part: the caption list comes first, then these
# (measured 2026-12-19 on 대학 A 내지: tbl → LIST_HEADER + caption paragraphs → TABLE;
# gso → LIST_HEADER + caption paragraphs → SHAPE_COMPONENT)
TAG_SHAPE_COMPONENT = 76
TAG_EQEDIT = 88
_CAPTION_END = frozenset({TAG_TABLE, TAG_SHAPE_COMPONENT, TAG_EQEDIT})
_CAPTIONED = frozenset({"tbl ", "gso ", "eqed"})


def _walk_paras(si: int, recs: list[Record]) -> list[Para]:
    """Every paragraph of a section, in record order (a paragraph before what
    is anchored in it), each labelled with where it is."""
    paras: list[Para] = []
    # Stack of [level, label, (owner paragraph, control number), control id,
    # body started (caption part over)] for the controls we are inside
    ctx: list[list] = []
    tables = 0
    cur: Para | None = None
    by_level: dict[int, Para] = {}           # the latest paragraph at each level
    ctrl_count: dict[int, int] = {}          # extended controls seen per paragraph
    list_at: dict[int, tuple[int, bool]] = {}   # level → (latest LIST_HEADER index, is a caption)
    for i, r in enumerate(recs):
        while ctx and r.level <= ctx[-1][0]:
            ctx.pop()
        if ctx and r.level == ctx[-1][0] + 1 and r.tag in _CAPTION_END and not ctx[-1][4]:
            ctx[-1][4] = True
            ctx[-1][1] = ctx[-1][1].split(" › ")[0]
        if r.tag == TAG_CTRL_HEADER:
            cid = ctrl_id(r)
            name = CONTEXT_NAMES.get(cid)
            if cid == "tbl ":
                tables += 1
                name = f"표 {tables}"
            owner = by_level.get(r.level - 1)
            key = (owner.header, ctrl_count.get(owner.header, 0)) if owner else (-1, 0)
            if owner:
                ctrl_count[owner.header] = key[1] + 1
            ctx.append([r.level, name or "", key, cid, False])
            for lv in [lv for lv in list_at if lv > r.level]:
                del list_at[lv]
            cur = None
        elif r.tag == TAG_LIST_HEADER:
            top = ctx[-1] if ctx else None
            caption = bool(top and top[3] in _CAPTIONED and not top[4] and r.level == top[0] + 1)
            list_at[r.level] = (i, caption)
            if caption:
                top[1] = top[1].split(" (")[0] + " › 캡션"
            elif top and top[1].startswith("표") and len(r.data) >= 12:
                col, row = struct.unpack_from("<HH", r.data, 8)
                # The cell is a sibling of its paragraphs: label the level above it
                top[1] = top[1].split(" (")[0].split(" › ")[0] + f" ({row + 1}행 {col + 1}열)"
            cur = None
        elif r.tag == TAG_PARA_HEADER:
            where = " › ".join(c[1] for c in ctx if c[1]) or "본문"
            lst, caption = list_at.get(r.level, (None, False)) if ctx else (None, False)
            cur = Para(section=si, header=i, level=r.level, units=[], where=where,
                       parent=ctx[-1][2] if ctx else None, lst=lst, caption=caption)
            paras.append(cur)
            by_level[r.level] = cur
        elif cur is not None and r.level == cur.level + 1:
            if r.tag == TAG_PARA_TEXT:
                cur.text_rec = i
                cur.units = list(struct.unpack_from(f"<{len(r.data) // 2}H", r.data))
            elif r.tag == TAG_PARA_CHAR_SHAPE:
                cur.shape_rec = i
            elif r.tag == TAG_PARA_LINE_SEG:
                cur.seg_rec = i
            elif r.tag == TAG_PARA_RANGE_TAG:
                cur.tag_rec = i
                cur.tracked = [struct.unpack_from("<III", r.data, k) for k in range(0, len(r.data) - 11, 12)]
    return paras


# ─────────────────────── Text for comparing ───────────────────────

# Stand-ins for the control characters in the text that is compared. They
# are characters nobody types, so they only ever match each other.
OBJ_BASE = 0xE000            # Private Use Area: U+E000 + control code = that control
VISIBLE = {
    CH_TAB: "\t",
    CH_LINE_BREAK: "\n",
    CH_NBSPACE: " ",    # 묶음 빈칸
    CH_FIXED_SPACE: " ",  # 고정폭 빈칸
    CH_HYPHEN: "­",     # 하이픈 (줄 끝에서만 보이는)
}


def display_text(units: list[int], skip: list[tuple[int, int]] | None = None) -> tuple[str, list[int]]:
    """The paragraph as compared: one character per character or control,
    and for each of them the code-unit position it starts at. The final
    paragraph end is left out, and so is every character starting inside
    one of the `skip` spans (text removed under 변경 내용 추적)."""
    chars: list[str] = []
    starts: list[int] = []
    i, n = 0, len(units)
    while i < n:
        u = units[i]
        if u < 32:
            if u == CH_PARA_END:
                i += 1
                continue
            ch, width = VISIBLE.get(u, chr(OBJ_BASE + u)), (8 if u in WIDE_CONTROLS else 1)
        elif 0xD800 <= u < 0xDC00 and i + 1 < n:
            ch, width = chr(0x10000 + ((u - 0xD800) << 10) + (units[i + 1] - 0xDC00)), 2
        else:
            ch, width = chr(u), 1
        if not (skip and any(s <= i < e for s, e in skip)):
            chars.append(ch)
            starts.append(i)
        i += width
    return "".join(chars), starts


def char_width(ch: str) -> int:
    """Code units a compared character takes in the stored text."""
    if ch == "\t" or (is_object(ch) and ord(ch) - OBJ_BASE in WIDE_CONTROLS):
        return 8
    return 2 if ord(ch) > 0xFFFF else 1


def text_end(units: list[int]) -> int:
    """Where text inserted at the end of a paragraph goes: before its
    paragraph end."""
    return len(units) - 1 if units and units[-1] == CH_PARA_END else len(units)


def is_object(ch: str) -> bool:
    return OBJ_BASE <= ord(ch) < OBJ_BASE + 32


# ─────────────────────── The file ───────────────────────

def _read_all(stream) -> bytes:
    """A stream's whole content. Read to the end instead of asking Stat for
    the size: Stat returns timestamps, which pull in win32timezone."""
    chunks = []
    while True:
        chunk = stream.Read(1 << 20)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _stream_names(stg) -> tuple[set[str], set[str]]:
    """(top-level stream names, top-level storage names)."""
    streams, storages = set(), set()
    for st in stg.EnumElements(0, None, 0):
        (storages if st[1] == STGTY_STORAGE else streams).add(st[0])
    return streams, storages


@dataclass
class HwpDoc:
    path: Path
    flags: int
    version: tuple[int, int, int, int]
    docinfo: list[Record]
    sections: list[Section]
    # The storage the sections were read from and are written back to:
    # BodyText, or ViewText for a document saved with 변경 내용 추적 —
    # Hangul draws that copy (it holds the removed text too, tagged), and
    # BodyText can lag behind it (1107호 2025: a table only in ViewText).
    body: str = "BodyText"

    @property
    def compressed(self) -> bool:
        return bool(self.flags & FILE_COMPRESSED)

    @property
    def track_changes(self) -> bool:
        """The file holds 변경 추적 records (tracked insertions / removals),
        whether or not Hangul is still recording."""
        return bool(self.flags & FILE_TRACK_CHANGES)

    @property
    def recording(self) -> bool:
        """변경 내용 [기록 중] — Hangul's status bar. Bit 0 of the
        TRACKCHANGE record (2025 1107 · 1117: 0x0d = 기록 중; 2025 1109 ·
        2026 1109: 0x0c = 기록 중지 though they hold tracked records;
        untracked: 0x3c)."""
        r = next((r for r in self.docinfo if r.tag == TAG_TRACKCHANGE and len(r.data) >= 4), None)
        return bool(r and struct.unpack_from("<I", r.data, 0)[0] & TRACK_RECORDING)

    def stop_recording(self) -> bool:
        """변경 내용 기록 중지, as the owner does on opening such a document.
        The records already in the document stay. True if it was on."""
        for r in self.docinfo:
            if r.tag == TAG_TRACKCHANGE and len(r.data) >= 4:
                v = struct.unpack_from("<I", r.data, 0)[0]
                if v & TRACK_RECORDING:
                    d = bytearray(r.data)
                    struct.pack_into("<I", d, 0, v & ~TRACK_RECORDING)
                    r.data = bytes(d)
                    return True
        return False

    def paras(self):
        for s in self.sections:
            yield from s.paras

    def char_looks(self) -> list[dict]:
        """Every CHAR_SHAPE's visible formatting (char_look), by id."""
        faces = _face_names(self.docinfo)
        return [char_look(r.data, faces) for r in self.docinfo if r.tag == TAG_CHAR_SHAPE]

    def shape_runs(self, p: Para) -> list[tuple[int, int]]:
        """The paragraph's char shape runs: (from code unit, char shape id)."""
        if p.shape_rec is None:
            return [(0, 0)]
        d = self.sections[p.section].records[p.shape_rec].data
        return [struct.unpack_from("<II", d, k) for k in range(0, len(d) - 7, 8)] or [(0, 0)]


# ─────────────────────── Formatting ───────────────────────

def _face_names(docinfo: list[Record]) -> list[list[str]]:
    """FACE_NAME records split into the seven language groups (한글, 영문,
    한자, 일어, 기타, 기호, 사용자) by the counts in ID_MAPPINGS."""
    counts: list[int] = []
    for r in docinfo:
        if r.tag == TAG_ID_MAPPINGS:
            counts = list(struct.unpack_from(f"<{len(r.data) // 4}I", r.data))[1:8]
            break
    names = []
    for r in docinfo:
        if r.tag == TAG_FACE_NAME and len(r.data) >= 3:
            n = struct.unpack_from("<H", r.data, 1)[0]
            names.append(r.data[3:3 + 2 * n].decode("utf-16-le", "replace"))
    groups, k = [], 0
    for c in counts:
        groups.append(names[k:k + c])
        k += c
    return groups


def char_look(data: bytes, faces: list[list[str]]) -> dict:
    """The visible formatting of one CHAR_SHAPE, in the terms hwpx.char_look
    uses too: attr bits 0 기울임 · 1 진하게 · 2–3 밑줄 종류 · 4–7 밑줄 모양 ·
    8–10 외곽선 · 11–12 그림자 · 13 양각 · 14 음각 · 15 위첨자 · 16 아래첨자 ·
    18–20 취소선 (모양 26–29 ≤ 12, kordoc's rule) · 21–24 강조점; size in
    1/100 pt; colour as COLORREF."""
    if len(data) < 56:
        return {"bold": 0, "italic": 0, "underline": 0, "underline_on": 0, "strike": 0, "strike_on": 0,
                "script": 0, "effects": 0, "size": 0, "color": 0, "font": ("", "")}
    attr = struct.unpack_from("<I", data, 46)[0]
    ul = (attr >> 2) & 3
    strike = (attr >> 18) & 7 if (attr >> 18) & 7 and ((attr >> 26) & 0xF) <= 12 else 0

    def face(group: int) -> str:
        fid = struct.unpack_from("<H", data, 2 * group)[0]
        names = faces[group] if group < len(faces) else []
        return names[fid] if fid < len(names) else str(fid)

    return {
        "bold": (attr >> 1) & 1,
        "italic": attr & 1,
        "underline": (ul, (attr >> 4) & 0xF) if ul else 0,
        "underline_on": ul,
        "strike": (strike, (attr >> 26) & 0xF) if strike else 0,
        "strike_on": 1 if strike else 0,
        "script": 1 if attr & (1 << 15) else 2 if attr & (1 << 16) else 0,
        "effects": (attr >> 8) & 0x7F | ((attr >> 21) & 0xF) << 7,
        "size": struct.unpack_from("<i", data, 42)[0],
        "color": struct.unpack_from("<I", data, 52)[0] & 0xFFFFFF,
        "font": (face(0), face(1)),
    }


def read(path: Path | str) -> HwpDoc:
    path = Path(path)
    mode = STGM_READ | STGM_SHARE_DENY_WRITE
    sub = STGM_READ | STGM_SHARE_EXCLUSIVE
    try:
        stg = pythoncom.StgOpenStorage(str(path), None, mode, None, 0)
    except pythoncom.com_error as e:
        raise HwpError(f"한글 파일이 아닙니다: {path.name}") from e
    try:
        try:
            header = _read_all(stg.OpenStream("FileHeader", None, sub, 0))
        except pythoncom.com_error as e:
            raise HwpError(f"한글(HWP 5.0) 파일이 아닙니다: {path.name}") from e
        if not header.startswith(SIGNATURE) or len(header) < 40:
            raise HwpError(f"한글(HWP 5.0) 파일이 아닙니다: {path.name}")
        flags = struct.unpack_from("<I", header, 36)[0]
        version = tuple(reversed(header[32:36]))
        if flags & FILE_PASSWORD:
            raise HwpError(f"암호가 걸린 파일입니다: {path.name}")
        if flags & (FILE_DISTRIBUTION | FILE_DRM):
            raise HwpError(f"배포용(편집 제한) 문서는 읽을 수 없습니다: {path.name}")
        _, storages = _stream_names(stg)
        if "BodyText" not in storages:
            raise HwpError(f"본문이 없습니다: {path.name}")
        body_name = "ViewText" if flags & FILE_TRACK_CHANGES and "ViewText" in storages else "BodyText"
        compressed = bool(flags & FILE_COMPRESSED)

        def unpack(raw: bytes) -> bytes:
            try:
                return zlib.decompress(raw, -15) if compressed else raw
            except zlib.error as e:
                raise HwpError(f"본문을 풀 수 없습니다: {path.name}") from e

        docinfo = parse_records(unpack(_read_all(stg.OpenStream("DocInfo", None, sub, 0))))
        body = stg.OpenStorage(body_name, None, sub, None, 0)
        names, _ = _stream_names(body)
        sections: list[Section] = []
        n = 0
        while f"Section{n}" in names:
            recs = parse_records(unpack(_read_all(body.OpenStream(f"Section{n}", None, sub, 0))))
            sections.append(Section(recs, _walk_paras(n, recs)))
            n += 1
        if not sections:
            raise HwpError(f"본문이 없습니다: {path.name}")
    except pythoncom.com_error as e:
        raise HwpError(f"한글 파일을 읽을 수 없습니다: {path.name} ({e.strerror})") from e
    finally:
        body = stg = None                       # close the file
    return HwpDoc(path, flags, version, docinfo, sections, body_name)
