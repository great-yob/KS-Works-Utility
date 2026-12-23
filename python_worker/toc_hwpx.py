"""HWPX reader for 목차 검토 — the read side of KS-Tracker's `ks_tracker/hwpx.py`, copied
with `toc_hwp5` (see there). Changes (2026-12-19): writing removed; `HxPara.lst` (the
`hp:subList` the paragraph is in, by its offset in the section XML) and `HxPara.caption`
(inside `hp:caption`), as `toc_hwp5.Para` has them. 바탕쪽 (separate master-page parts) are
not read.

Original description:

HWPX (OWPML) files, read and written without Hangul. Pure logic — no Qt.

A .hwpx is a zip: Contents/header.xml holds the shared tables (char shapes
= `hh:charPr`, fonts …), Contents/section<n>.xml the text. A paragraph is
`hp:p` → `hp:run charPrIDRef` → `hp:t` (text, with inline elements such as
`hp:tab`, `hp:lineBreak`, `hp:markpenBegin/End`, `hp:deleteBegin/End`) or a
control (`hp:ctrl`, `hp:tbl`, `hp:secPr` …) whose own paragraphs sit inside
it (table cells, footnotes …).

Every paragraph is turned into the same model hwp5 gives — UTF-16 code
units with a control taking 8 units (tab 9, table 11, note 17 …), removed
text under 변경 내용 추적 as a range of kind 0x11 — so compare.py compares
.hwpx with .hwpx, and .hwp with .hwpx, unchanged.

Writing keeps the file as it was except the paragraphs that get marks:
those are rebuilt from their tokens (text, inline elements, controls — a
control's XML is copied as it is, with its own changed paragraphs rebuilt
inside it) and spliced into the original XML text, so everything else stays
byte for byte. A rebuilt paragraph that got text loses its
`hp:linesegarray` (Hangul lays it out again; kordoc's rule for HWPX: a stale
one is reported as tampering).
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import toc_hwp5 as hwp5

# ─────────────────────── XML with offsets ───────────────────────

_TOKEN = re.compile(
    r"<(?:(\?.*?\?)|(!--.*?--)|(!\[CDATA\[.*?\]\])"
    r"|(/?)([A-Za-z_][\w.:-]*)((?:\s+[^\s=/>]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*)\s*(/?))>", re.S)
_ATTR = re.compile(r"([^\s=/>]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
_ENTITY = re.compile(r"&(#x[0-9A-Fa-f]+|#[0-9]+|amp|lt|gt|quot|apos);")
_NAMED = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}


class Node:
    """An element: its tag, where its start tag begins and ends, where it
    ends, its attributes' text and its children (Node, or (start, end) of a
    piece of text)."""
    __slots__ = ("tag", "start", "open_end", "end", "attrs", "children")

    def __init__(self, tag: str, start: int, open_end: int, attrs: str):
        self.tag, self.start, self.open_end, self.end, self.attrs = tag, start, open_end, open_end, attrs
        self.children: list = []

    def attr(self, name: str, default: str | None = None) -> str | None:
        for m in _ATTR.finditer(self.attrs):
            if m.group(1) == name:
                return m.group(2) if m.group(2) is not None else m.group(3)
        return default

    def elements(self):
        return (c for c in self.children if isinstance(c, Node))

    def local(self) -> str:
        return self.tag.split(":", 1)[-1]


def parse_xml(s: str) -> Node:
    root = Node("#root", 0, 0, "")
    root.end = len(s)
    stack = [root]
    pos = 0
    for m in _TOKEN.finditer(s):
        if m.start() > pos:
            stack[-1].children.append((pos, m.start()))
        pos = m.end()
        if m.group(1) or m.group(2):
            continue
        if m.group(3):
            stack[-1].children.append((m.start() + 9, m.end() - 3))
            continue
        if m.group(4):                       # end tag
            node = stack.pop()
            node.end = m.end()
            continue
        node = Node(m.group(5), m.start(), m.end(), m.group(6))
        stack[-1].children.append(node)
        if not m.group(7):
            stack.append(node)
    return root


def unescape(s: str) -> str:
    def one(m):
        e = m.group(1)
        if e.startswith("#x"):
            return chr(int(e[2:], 16))
        if e.startswith("#"):
            return chr(int(e[1:]))
        return _NAMED[e]
    return _ENTITY.sub(one, s)


def escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def escape_attr(s: str) -> str:
    return escape(s).replace('"', "&quot;")


# ─────────────────────── What the elements are ───────────────────────

# Inside hp:t: elements that are characters
INLINE_UNITS = {
    "tab": [hwp5.CH_TAB, 0, 0, 0, 0, 0, 0, hwp5.CH_TAB],
    "lineBreak": [hwp5.CH_LINE_BREAK],
    "hyphen": [hwp5.CH_HYPHEN],
    "nbSpace": [hwp5.CH_NBSPACE],
    "fwSpace": [hwp5.CH_FIXED_SPACE],
    "titleMark": [8, 0, 0, 0, 0, 0, 0, 8],
}
# Children of hp:run that are controls, by the HWP 5 control character they are
CTRL_CODES = {"colPr": 2, "fieldBegin": 3, "fieldEnd": 4, "bookmark": 22, "indexmark": 22,
              "header": 16, "footer": 16, "footNote": 17, "endNote": 17, "autoNum": 18, "newNum": 21,
              "pageNum": 21, "pageHiding": 21, "pageNumCtrl": 21, "hiddenComment": 15}
RUN_CODES = {"secPr": 2, "compose": 23, "dutmal": 23}         # anything else (tbl, pic, rect …) is 11
CONTEXT = {"footNote": "각주", "endNote": "미주", "header": "머리말", "footer": "꼬리말", "hiddenComment": "숨은 설명"}
TRACK_TAGS = {"insertBegin": (hwp5.TRACK_INSERT, True), "insertEnd": (hwp5.TRACK_INSERT, False),
              "deleteBegin": (hwp5.TRACK_DELETE, True), "deleteEnd": (hwp5.TRACK_DELETE, False)}


def _object_code(node: Node) -> int:
    name = node.local()
    if name == "ctrl":
        inner = next(node.elements(), None)
        return CTRL_CODES.get(inner.local(), 22) if inner is not None else 22
    return RUN_CODES.get(name, 11)


def _control_units(code: int) -> list[int]:
    return [code, 0, 0, 0, 0, 0, 0, code] if code in hwp5.WIDE_CONTROLS else [code]


# ─────────────────────── Paragraphs ───────────────────────

@dataclass
class Tok:
    """One piece of a paragraph: a character ("ch"), an inline element of
    hp:t ("inl"), a zero-width marker in hp:t ("mark": markpen, tracking),
    a run child ("obj": control, table, secPr, an empty hp:t …), or an
    empty run ("run")."""
    kind: str
    units: list[int]
    run: str                     # the start tag of the run it is in, as written
    cpr: int
    text: str = ""               # "ch": the character
    node: Node | None = None     # "inl" / "mark" / "obj"


@dataclass
class HxPara:
    """A paragraph, in the terms hwp5.Para uses (compare.py and mark.py
    read only these), plus what the writer needs."""
    section: int
    header: int                  # the paragraph's number in its section (document order)
    level: int
    units: list[int]
    where: str
    tracked: list[tuple[int, int, int]]
    parent: tuple[int, int] | None
    node: Node = None
    tokens: list[Tok] = field(default_factory=list)
    runs: list[tuple[int, int]] = field(default_factory=list)
    pens: list[int | None] = field(default_factory=list)       # each code unit's highlighter colour (#RRGGBB as int)
    lst: int | None = None       # offset of the hp:subList this paragraph is in (목차 검토)
    caption: bool = False        # inside hp:caption (목차 검토)

    def deleted(self) -> list[tuple[int, int]]:
        return [(s, e) for s, e, t in self.tracked if t >> 24 == hwp5.TRACK_DELETE]


@dataclass
class HxSection:
    name: str                    # Contents/section0.xml
    xml: str
    root: Node
    paras: list[HxPara]


def _rgb(value: str | None) -> int | None:
    if not value or not value.startswith("#") or len(value) < 7:
        return None
    return int(value[1:7], 16)


def _walk(si: int, xml: str, root: Node) -> list[HxPara]:
    paras: list[HxPara] = []
    tables = 0
    open_delete: dict[tuple, bool] = {}          # a 변경 추적 deletion running on past a paragraph end

    def inside(where: str, label: str) -> str:
        return label if where == "본문" else f"{where} › {label}"

    def paragraphs_in(node: Node, level: int, parent, where: str, table: str = "", lst=None, caption=False):
        """Visit the paragraphs inside a control; table cells are labelled
        `표 3 (2행 1열)` as hwp5 labels them."""
        nonlocal tables
        name = node.local()
        if name == "p":
            visit(node, level, parent, where, lst, caption)
            return
        if name == "switch":                     # alternatives: the first case is what Hangul shows
            first = next((c for c in node.elements() if c.local() == "case"), None)
            if first is not None:
                paragraphs_in(first, level, parent, where, table, lst, caption)
            return
        if name == "subList":
            lst = node.start
        elif name == "caption":
            where, caption = inside(where, "캡션"), True
        if name == "tbl":
            tables += 1
            table = where = inside(where, f"표 {tables}")
        elif name in CONTEXT:
            where = inside(where, CONTEXT[name])
        elif name == "tc":
            addr = next((c for c in node.elements() if c.local() == "cellAddr"), None)
            if addr is not None and table:
                where = f"{table} ({int(addr.attr('rowAddr', '0')) + 1}행 {int(addr.attr('colAddr', '0')) + 1}열)"
        for c in node.elements():
            paragraphs_in(c, level, parent, where, table, lst, caption)

    def visit(p: Node, level: int, parent, where: str, lst=None, caption=False):
        para = HxPara(si, len(paras), level, [], where or "본문", [], parent, p, lst=lst, caption=caption)
        paras.append(para)
        tokens: list[Tok] = []
        nested: list[tuple[Node, int]] = []
        ctrl_no = 0
        for run in p.elements():
            if run.local() != "run":
                continue
            tag = xml[run.start:run.open_end]
            if tag.endswith("/>"):
                tag = tag[:-2].rstrip() + ">"
            cpr = int(run.attr("charPrIDRef", "0") or 0)
            kids = list(run.elements())
            if not kids:
                tokens.append(Tok("run", [], tag, cpr))
                continue
            for child in kids:
                if child.local() == "t":
                    pieces = [c for c in child.children]
                    if not pieces:
                        tokens.append(Tok("obj", [], tag, cpr, node=child))       # an empty <hp:t/>
                        continue
                    for c in pieces:
                        if not isinstance(c, Node):
                            for ch in unescape(xml[c[0]:c[1]]):
                                b = ch.encode("utf-16-le")
                                tokens.append(Tok("ch", [int.from_bytes(b[k:k + 2], "little") for k in range(0, len(b), 2)],
                                                  tag, cpr, text=ch))
                        elif c.local() in INLINE_UNITS:
                            tokens.append(Tok("inl", list(INLINE_UNITS[c.local()]), tag, cpr, node=c))
                        else:
                            tokens.append(Tok("mark", [], tag, cpr, node=c))
                else:
                    code = _object_code(child)
                    tokens.append(Tok("obj", _control_units(code), tag, cpr, node=child))
                    if code in hwp5.EXTENDED_CONTROLS:
                        nested.append((child, ctrl_no))
                        ctrl_no += 1
        # Units, char shape runs, highlighters, tracking ranges
        units: list[int] = []
        runs: list[tuple[int, int]] = []
        pens: list[int | None] = []
        pen: int | None = None
        lst = (level, parent)
        start_del = 0 if open_delete.pop(lst, False) else None
        start_ins = None
        for t in tokens:
            if t.kind == "mark":
                name = t.node.local()
                if name == "markpenBegin":
                    pen = _rgb(t.node.attr("color"))
                elif name == "markpenEnd":
                    pen = None
                elif name in TRACK_TAGS:
                    kind, begin = TRACK_TAGS[name]
                    if kind == hwp5.TRACK_DELETE:
                        if begin:
                            start_del = len(units)
                        elif start_del is not None:
                            para.tracked.append((start_del, len(units), kind << 24))
                            start_del = None
                    else:
                        if begin:
                            start_ins = len(units)
                        elif start_ins is not None:
                            para.tracked.append((start_ins, len(units), kind << 24))
                            start_ins = None
                continue
            if t.units and (not runs or runs[-1][1] != t.cpr):
                runs.append((len(units), t.cpr))
            units += t.units
            pens += [pen if t.kind in ("ch", "inl") else None] * len(t.units)
        units.append(hwp5.CH_PARA_END)
        pens.append(None)
        if start_del is not None:                # runs on into the next paragraph of this list
            para.tracked.append((start_del, len(units), hwp5.TRACK_DELETE << 24))
            open_delete[lst] = True
        if start_ins is not None:
            para.tracked.append((start_ins, len(units), hwp5.TRACK_INSERT << 24))
        para.units, para.tokens, para.runs, para.pens = units, tokens, runs or [(0, 0)], pens
        for obj, k in nested:
            if obj.local() == "ctrl":
                inner = next(obj.elements(), None)
                if inner is not None and inner.local() in CONTEXT:
                    for c in inner.elements():
                        paragraphs_in(c, level + 1, (para.header, k), inside(where, CONTEXT[inner.local()]))
                continue
            if obj.local() == "tbl":
                paragraphs_in(obj, level + 1, (para.header, k), where)
            else:
                for c in obj.elements():
                    paragraphs_in(c, level + 1, (para.header, k), inside(where, "개체"))

    for c in root.elements():                    # hs:sec
        for p in c.elements():
            if p.local() == "p":
                visit(p, 0, None, "본문")
    return paras


# ─────────────────────── Formatting (header.xml) ───────────────────────

LINE_SHAPES = ["SOLID", "DASH", "DOT", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE", "DOUBLE_SLIM",
               "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLE_WAVE"]
UNDERLINE_TYPES = {"NONE": 0, "BOTTOM": 1, "CENTER": 2, "TOP": 3}


def _fonts(header: Node) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for n in _descend(header, "fontface"):
        out[n.attr("lang", "")] = [f.attr("face", "") for f in n.elements() if f.local() == "font"]
    return out


def _descend(node: Node, local: str):
    for c in node.elements():
        if c.local() == local:
            yield c
        else:
            yield from _descend(c, local)


def char_look(cp: Node, fonts: dict[str, list[str]]) -> dict:
    """An hh:charPr's visible formatting, in hwp5.char_look's terms."""
    kids = {c.local(): c for c in cp.elements()}
    ul = kids.get("underline")
    ul_type = UNDERLINE_TYPES.get(ul.attr("type", "NONE"), 0) if ul is not None else 0
    ul_shape = LINE_SHAPES.index(ul.attr("shape", "SOLID")) if ul is not None and ul.attr("shape") in LINE_SHAPES else 0
    so = kids.get("strikeout")
    so_shape = so.attr("shape", "NONE") if so is not None else "NONE"
    strike = (1, LINE_SHAPES.index(so_shape)) if so_shape in LINE_SHAPES else 0
    effects = 0
    for bit, name in ((1, "outline"), (8, "shadow"), (32, "emboss"), (64, "engrave")):
        e = kids.get(name)
        if e is not None and e.attr("type", "X") != "NONE":
            effects |= bit
    if cp.attr("symMark", "NONE") not in ("NONE", None):
        effects |= 128
    ref = kids.get("fontRef")

    def face(lang: str, key: str) -> str:
        names = fonts.get(lang, [])
        i = int(ref.attr(key, "0") or 0) if ref is not None else 0
        return names[i] if i < len(names) else str(i)

    color = _rgb(cp.attr("textColor")) or 0
    return {
        "bold": 1 if "bold" in kids else 0,
        "italic": 1 if "italic" in kids else 0,
        "underline": (ul_type, ul_shape) if ul_type else 0,
        "underline_on": ul_type,
        "strike": strike,
        "strike_on": 1 if strike else 0,
        "script": 1 if "supscript" in kids else 2 if "subscript" in kids else 0,
        "effects": effects,
        "size": int(cp.attr("height", "0") or 0),
        # as COLORREF, like .hwp
        "color": ((color & 0xFF) << 16) | (color & 0xFF00) | (color >> 16),
        "font": (face("HANGUL", "hangul"), face("LATIN", "latin")),
    }


# ─────────────────────── The file ───────────────────────

@dataclass
class HwpxDoc:
    path: Path
    header_xml: str
    header: Node
    sections: list[HxSection]
    track_changes: bool = False

    def paras(self):
        for s in self.sections:
            yield from s.paras

    def char_looks(self) -> list[dict]:
        fonts = _fonts(self.header)
        by_id = {}
        for cp in _descend(self.header, "charPr"):
            by_id[int(cp.attr("id", "0") or 0)] = char_look(cp, fonts)
        if not by_id:
            return []
        blank = next(iter(by_id.values()))
        return [by_id.get(i, blank) for i in range(max(by_id) + 1)]

    def shape_runs(self, p: HxPara) -> list[tuple[int, int]]:
        return p.runs

    @property
    def recording(self) -> bool:
        """변경 내용 [기록 중]: bit 0 of `hh:trackchageConfig flags` (Hangul's
        spelling) — the same value as a .hwp's TRACKCHANGE record. Hangul
        2010 doesn't write the element."""
        m = _TRACK_CONFIG.search(self.header_xml)
        return bool(m and int(m.group(2)) & hwp5.TRACK_RECORDING)


_TRACK_CONFIG = re.compile(r'(<hh:trackcha(?:n)?geConfig\b[^>]*\bflags=")(\d+)"')


def stop_recording(header_xml: str) -> str:
    """header.xml with 변경 내용 기록 stopped (see HwpxDoc.recording)."""
    return _TRACK_CONFIG.sub(lambda m: f'{m.group(1)}{int(m.group(2)) & ~hwp5.TRACK_RECORDING}"', header_xml, count=1)


def _section_names(z: zipfile.ZipFile) -> list[str]:
    names = [n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
    return sorted(names, key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))


def read(path: Path | str) -> HwpxDoc:
    path = Path(path)
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise hwp5.HwpError(f"한글(.hwpx) 파일이 아닙니다: {path.name}") from e
    with z:
        names = z.namelist()
        if "Contents/header.xml" not in names:
            raise hwp5.HwpError(f"한글(.hwpx) 파일이 아닙니다: {path.name}")
        if "META-INF/manifest.xml" in names and b"encryption" in z.read("META-INF/manifest.xml"):
            raise hwp5.HwpError(f"암호가 걸린 파일입니다: {path.name}")
        header_xml = z.read("Contents/header.xml").decode("utf-8")
        sections = []
        for si, name in enumerate(_section_names(z)):
            xml = z.read(name).decode("utf-8")
            root = parse_xml(xml)
            sections.append(HxSection(name, xml, root, _walk(si, xml, root)))
    if not sections:
        raise hwp5.HwpError(f"본문이 없습니다: {path.name}")
    tracked = any(t >> 24 in (hwp5.TRACK_INSERT, hwp5.TRACK_DELETE) for s in sections for p in s.paras for _, _, t in p.tracked)
    return HwpxDoc(path, header_xml, parse_xml(header_xml), sections, tracked)


def is_hwpx(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return "Contents/header.xml" in z.namelist()
    except (zipfile.BadZipFile, OSError):
        return False
