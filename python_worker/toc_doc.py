"""목차 검토 — reading a book into one model, whatever the format.

A book is a list of `Unit`s in reading order: one per paragraph for HWP/HWPX (read with
KS-Tracker's parser, `toc_hwp5` / `toc_hwpx`), one per line for PDF (pypdfium2's raw
API, KS-Proof Reader's line rules). The TOC entries found in it are `Entry`s.
Pages are attached later: PDF units know their page; HWP units get 한글's drawn page
from `toc_pages`.

Measured facts this code depends on are in docs/modules/toc-check.md.
"""

import bisect
import collections
import ctypes
import math
import re
import struct

import toc_text as T

PAGE_TOKEN = r"(?:\d{1,4}|[ivxlIVXL]{1,7}|[ⅰ-ⅻⅠ-Ⅻ]|별첨|별책|부록|참고)"
LEADER_CHARS = "·.…‥_ㆍ∙•․⋅⦁◦∘"
# a leader run left at the end of a title ('… 전)회장 ---------' — a cell of hyphens before the page cell)
_TRAIL_LEADER = re.compile(r"[\s" + re.escape(LEADER_CHARS) + r"\-─—–]{3,}$")


def clean_title(title: str) -> str:
    return _TRAIL_LEADER.sub("", title).strip()


class Unit:
    __slots__ = ("i", "raw", "text", "key", "spaced", "note", "container", "kind", "where", "style",
                 "outline", "caption", "autonum", "opaque", "top", "lst", "sec", "page", "line", "toc", "scan_key",
                 "first_run", "label", "size", "bold", "font", "piece")

    def __init__(self):
        self.note = ""
        self.style = ""
        self.outline = None
        # the look most of the visible characters have (HWP: char shapes; PDF: the line's)
        self.size = None
        self.bold = False
        self.font = ""
        self.caption = False
        self.autonum = []
        self.opaque = ""
        self.top = None
        self.lst = None
        self.first_run = False
        self.label = ""
        self.sec = 0
        self.page = None
        self.line = None
        self.toc = False
        self.scan_key = ""
        self.piece = None           # HWP: i of the paragraph's first unit, on the units cut from its later lines

    def set_text(self, text: str):
        self.text = T.visible(text)
        self.key = T.key(text)
        self.spaced = T.spaced(text)


class Entry:
    """One TOC line: title, page token, the units it was read from (a wrapped entry or
    a table row takes several), its list (본문 / 표 / 그림)."""
    __slots__ = ("on_page", "n", "title", "ptok", "pv", "group", "units", "sch", "num", "core", "key", "spaced",
                 "cands", "nears", "hit", "span", "why", "alts", "fuzzy", "seg", "range_miss", "range_at",
                 "near", "sec", "fmatch", "fscore", "fpage_ok", "row")

    def __init__(self, title, ptok, units):
        self.title = T.spaced(title)
        self.ptok = ptok
        self.pv = T.page_value(ptok)
        self.units = units
        self.group = T.group_of(self.title)
        self.sch, self.num, self.core = T.scheme(self.title)
        self.key = T.key(self.title)
        self.spaced = self.title
        self.cands, self.hit, self.span, self.why, self.alts, self.fuzzy = [], None, 1, "", [], None
        self.nears, self.seg, self.range_miss, self.range_at = [], 0, {}, {}
        # toc_find: the TOC section, the block the title was checked at (score, at its page)
        self.near, self.sec, self.fmatch, self.fscore, self.fpage_ok = [], None, None, 0.0, None
        self.row = []           # a TOC set as a table: the other cells of the entry's row


class Doc:
    def __init__(self, fmt, path):
        self.fmt, self.path = fmt, path
        self.units: list = []
        self.entries: list = []
        self.info: dict = {}
        # PDF only
        self.pages = None
        self.labels = None
        self.how = None
        self.breaks = []


# ═══════════════════════ HWP / HWPX ═══════════════════════

TAG_PARA_SHAPE = 25
_NUM_KIND = {"PAGE": 0, "FOOTNOTE": 1, "ENDNOTE": 2, "PICTURE": 3, "TABLE": 4, "EQUATION": 5}
_HWPX_SHAPE = {"DIGIT": 0, "CIRCLED_DIGIT": 1, "ROMAN_CAPITAL": 2, "ROMAN_SMALL": 3, "LATIN_CAPITAL": 4,
               "LATIN_SMALL": 5, "HANGUL_SYLLABLE": 8}
_HANGUL_SEQ = "가나다라마바사아자차카타파하"
_ROMAN_UP = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV",
             "XVI", "XVII", "XVIII", "XIX", "XX"]


def _number_text(n: int, shape: int):
    """An auto number as 한글 prints it, for the shapes we can be sure of; None otherwise."""
    if shape == 0:
        return str(n)
    if shape == 2 and 0 < n < len(_ROMAN_UP):
        return _ROMAN_UP[n]
    if shape == 3 and 0 < n < len(_ROMAN_UP):
        return _ROMAN_UP[n].lower()
    if shape == 4 and 0 < n <= 26:
        return chr(64 + n)
    if shape == 5 and 0 < n <= 26:
        return chr(96 + n)
    if shape == 8 and 0 < n <= len(_HANGUL_SEQ):
        return _HANGUL_SEQ[n - 1]
    return None


def _hwp_styles(doc, h):
    names, shapes = [], []
    for r in doc.docinfo:
        if r.tag == h.TAG_STYLE and len(r.data) >= 2:
            n = struct.unpack_from("<H", r.data, 0)[0]
            names.append(r.data[2:2 + 2 * n].decode("utf-16-le", "replace"))
        elif r.tag == TAG_PARA_SHAPE and len(r.data) >= 4:
            prop = struct.unpack_from("<I", r.data, 0)[0]
            head, level = (prop >> 23) & 3, (prop >> 25) & 7
            shapes.append(level + 1 if head == 1 else None)     # 개요 수준 (1부터)
    return names, shapes


_CAPTIONED = {"gso ": 3, "tbl ": 4, "eqed": 5}


def _hwp_autonumbers(doc, h):
    """{(section, record index of atno): (kind, number text or None)} in document order.

    The number stored with `atno` is a cache that can be stale (대학 A 최종 내지: 27 of
    112 stale, stored 30 where 19 prints), so we count like 한글: per kind, in record
    order, `nwno` and a section's start numbers reset the count. A drawing's caption stored as 표
    whose stored number is the next 그림's, not the next 표's, counts as 그림 (PDF '<그림 3-1>', and the next
    table '<표 3-2>' — one report, 31 captions)."""
    counter = collections.Counter()
    out, stale = {}, 0
    for si, s in enumerate(doc.sections):
        objs = []               # the tables and drawings a record is in: [level, kind, its own record seen]
        for ri, r in enumerate(s.records):
            while objs and objs[-1][0] >= r.level:
                objs.pop()
            if r.tag != h.TAG_CTRL_HEADER:
                if objs and r.level == objs[-1][0] + 1 and r.tag not in (h.TAG_LIST_HEADER, h.TAG_PARA_HEADER):
                    objs[-1][2] = True          # the caption's list stands before the object's own record
                continue
            cid = h.ctrl_id(r)
            if cid in _CAPTIONED:
                objs.append([r.level, _CAPTIONED[cid], False])
            if cid == "secd" and len(r.data) >= 28:
                fig, tbl, eq = struct.unpack_from("<HHH", r.data, 22)
                for kind, start in ((3, fig), (4, tbl), (5, eq)):
                    if start:
                        counter[kind] = start - 1
            elif cid in ("atno", "nwno") and len(r.data) >= 10:
                prop = struct.unpack_from("<I", r.data, 4)[0]
                kind, num = prop & 0xF, struct.unpack_from("<H", r.data, 8)[0]
                if (kind == 4 and objs and not objs[-1][2] and objs[-1][1] == 3
                        and num == counter[3] + 1 != counter[4] + 1):
                    kind = 3
                if cid == "nwno":
                    counter[kind] = num - 1
                    continue
                counter[kind] += 1
                n = counter[kind]
                if num != n:
                    stale += 1
                text = _number_text(n, (prop >> 4) & 0xFF)
                if text is not None and len(r.data) >= 16:
                    pre, suf = struct.unpack_from("<HH", r.data, 12)
                    text = (chr(pre) if pre else "") + text + (chr(suf) if suf else "")
                out[(si, ri)] = (kind, text)
    return out, stale


def _hwpx_meta(doc, x):
    styles, outlines = {}, {}
    for n in x._descend(doc.header, "style"):
        styles[n.attr("id", "")] = n.attr("name", "") or ""
    for n in x._descend(doc.header, "paraPr"):
        hd = next(x._descend(n, "heading"), None)
        if hd is not None and hd.attr("type", "") == "OUTLINE":
            outlines[n.attr("id", "")] = int(hd.attr("level", "0") or 0) + 1
    return styles, outlines


def _hwpx_autonumbers(doc, x):
    """{(section, offset of hp:autoNum): (kind, text)} — counted in XML order (= document
    order: nested content sits inline at its control's position)."""
    counter = collections.Counter()
    out, stale = {}, 0
    for si, s in enumerate(doc.sections):
        nodes = []

        def walk(node):
            for c in node.elements():
                if c.local() in ("autoNum", "newNum", "startNum"):
                    nodes.append(c)
                walk(c)
        walk(s.root)
        for c in sorted(nodes, key=lambda n: n.start):
            if c.local() == "startNum":
                for kind, attr in ((3, "pic"), (4, "tbl"), (5, "equation")):
                    v = int(c.attr(attr, "0") or 0)
                    if v:
                        counter[kind] = v - 1
                continue
            kind = _NUM_KIND.get(c.attr("numType", ""), -1)
            num = int(c.attr("num", "0") or 0)
            if c.local() == "newNum":
                counter[kind] = num - 1
                continue
            counter[kind] += 1
            n = counter[kind]
            if num and num != n:
                stale += 1
            fmt = next(x._descend(c, "autoNumFormat"), None)
            shape = _HWPX_SHAPE.get(fmt.attr("type", "DIGIT") if fmt is not None else "DIGIT", -1)
            text = _number_text(n, shape)
            if text is not None and fmt is not None:
                text = (fmt.attr("prefixChar", "") or "") + text + (fmt.attr("suffixChar", "") or "")
            out[(si, c.start)] = (kind, text)
    return out, stale


def _ext_ctrl_ids(fmt, doc, p, h):
    """The paragraph's extended controls in order: for each, a lookup key into the
    auto-number table (or None). HWP: the k-th extended control is the k-th CTRL_HEADER
    one level below the paragraph; HWPX: the k-th control token."""
    keys = []
    if fmt == "hwp":
        recs = doc.sections[p.section].records
        j = p.header + 1
        while j < len(recs) and recs[j].level > p.level:
            if recs[j].tag == h.TAG_CTRL_HEADER and recs[j].level == p.level + 1:
                keys.append((p.section, j))
            j += 1
    else:
        for t in p.tokens:
            if t.kind == "obj" and t.units and t.units[0] in h.EXTENDED_CONTROLS:
                node = t.node
                if node is not None and node.local() == "ctrl":
                    inner = next(node.elements(), None)
                    keys.append((p.section, inner.start) if inner is not None else None)
                else:
                    keys.append(None)
    return keys


def _ext_shown(fmt, doc, p, h, x):
    """For each extended control of the paragraph, the text 한글 draws for it when it is
    글자 겹치기 (HWP 'tcps' / HWPX compose) or 덧말 (HWP 'tdut' / HWPX dutmal: its main
    text), else None. Both HWP records start: ctrl id, WORD length, WCHAR text (HWP 5.0
    spec 4.3.10.6 / 4.3.10.7). Measured on a ○○기본계획 HWPX: a heading number 'ⅩⅢ.'
    is a compose, so its TOC line read '. 중장기 검토과제' without this."""
    out = []
    if fmt == "hwp":
        recs = doc.sections[p.section].records
        j = p.header + 1
        while j < len(recs) and recs[j].level > p.level:
            r = recs[j]
            if r.tag == h.TAG_CTRL_HEADER and r.level == p.level + 1:
                text = None
                if h.ctrl_id(r) in ("tcps", "tdut") and len(r.data) >= 6:
                    n = int.from_bytes(r.data[4:6], "little")
                    if len(r.data) >= 6 + 2 * n:
                        text = r.data[6:6 + 2 * n].decode("utf-16-le", "replace")
                out.append(text)
            j += 1
    else:
        for t in p.tokens:
            if t.kind == "obj" and t.units and t.units[0] in h.EXTENDED_CONTROLS:
                node, text = t.node, None
                if node is not None and node.local() == "compose":
                    text = x.unescape(node.attr("composeText", "") or "")
                elif node is not None and node.local() == "dutmal":
                    main = next((c for c in node.elements() if c.local() == "mainText"), None)
                    if main is not None:
                        sxml = doc.sections[p.section].xml
                        text = "".join(x.unescape(sxml[c[0]:c[1]]) for c in main.children
                                       if not isinstance(c, x.Node))
                out.append(text)
    return out


def _para_look(txt, starts, runs, looks):
    """(size in pt, bold, Hangul face) that most visible characters of the paragraph have —
    the block model compares paragraphs by it. Char shape runs are (from code unit, id)."""
    if not runs or not looks:
        return None, False, ""
    at = [st for st, _ in runs]
    w = collections.Counter()
    for ch, st in zip(txt, starts):
        if ch.isspace() or T.CTRL.match(ch):
            continue
        sid = runs[max(0, bisect.bisect_right(at, st) - 1)][1]
        w[sid] += 1
    if not w:
        sid = runs[0][1]
    else:
        sid = w.most_common(1)[0][0]
    lk = looks[sid] if sid < len(looks) else None
    if not lk:
        return None, False, ""
    size = lk.get("size", 0) / 100 if lk.get("size") else None
    return size, bool(lk.get("bold")), (lk.get("font") or ("",))[0]


def read_hwp(path: str) -> Doc:
    """HWP or HWPX → Doc (units only; the TOC entries are toc_find's)."""
    import toc_hwp5 as h
    fmt = "hwp"
    try:
        import toc_hwpx as x
        if x.is_hwpx(__import__("pathlib").Path(path)):
            fmt = "hwpx"
    except Exception:
        x = None
    if fmt == "hwp":
        doc = h.read(path)
        style_names, para_outline = _hwp_styles(doc, h)
        autonum, stale = _hwp_autonumbers(doc, h)
    else:
        doc = x.read(path)
        style_names, para_outline = _hwpx_meta(doc, x)
        autonum, stale = _hwpx_autonumbers(doc, x)
    looks = doc.char_looks()
    out = Doc(fmt, path)
    out.info["stale_autonum"] = stale
    out.info["track_changes"] = bool(getattr(doc, "track_changes", False))
    top = -1
    for s in doc.sections:
        for p in s.paras:
            if p.parent is None:
                top += 1
            txt, starts = h.display_text(p.units, p.deleted())
            scan_key = T.key(txt)          # what 한글's scan shows: no auto numbers
            # auto numbers → the number we counted (the k-th extended control is the k-th key;
            # counted on the stored units, so text hidden by 변경 추적 does not shift it)
            if "\ue012" in txt or "\ue017" in txt:
                keys = _ext_ctrl_ids(fmt, doc, p, h)
                shown = _ext_shown(fmt, doc, p, h, x) if "\ue017" in txt else []
                ext_at, ext, i_ = {}, -1, 0
                while i_ < len(p.units):
                    cu = p.units[i_]
                    if cu < 32 and cu in h.EXTENDED_CONTROLS:
                        ext += 1
                        ext_at[i_] = ext
                    i_ += 8 if cu < 32 and cu in h.WIDE_CONTROLS else 1
                chars, new_starts = [], []
                nums, opaque = [], ""
                for ch, st in zip(txt, starts):
                    code = ord(ch) - 0xE000 if 0xE000 <= ord(ch) < 0xE020 else None
                    if code is not None and code in h.EXTENDED_CONTROLS:
                        ext = ext_at.get(st, -1)
                        if code == 23 and 0 <= ext < len(shown) and shown[ext] is not None:
                            for c in shown[ext]:
                                chars.append(c)
                                new_starts.append(st)
                            continue
                        if code == 18:
                            info = autonum.get(keys[ext]) if 0 <= ext < len(keys) and keys[ext] else None
                            if info is None or info[1] is None:
                                opaque = "자동 번호 모양을 읽지 못함"
                            else:
                                nums.append(info)
                                if info[0] in (3, 4, 5):      # 그림·표·수식 — 쪽·각주 번호는 본문 글자가 아님
                                    for c in info[1]:
                                        chars.append(c)
                                        new_starts.append(st)
                                    continue
                    chars.append(ch)
                    new_starts.append(st)
                txt, starts = "".join(chars), new_starts
            else:
                nums, opaque = [], ""
            if "\ue017" in txt:
                opaque = opaque or "글자 겹침·덧말이 있어 보이는 글자를 다 읽지 못함"
            # trailing superscript note mark ('…표준화안¹⁾') — kept apart (a TOC leaves it out)
            note = ""
            runs = doc.shape_runs(p)

            def script_at(cu):
                sid = 0
                for st, cs in runs:
                    if st <= cu:
                        sid = cs
                return looks[sid].get("script", 0) if sid < len(looks) else 0

            k = len(txt)
            while k > 0 and (txt[k - 1].isspace() or T.CTRL.match(txt[k - 1]) or script_at(starts[k - 1]) == 1):
                k -= 1
            tail = T.visible(txt[k:]).strip()
            if tail and re.fullmatch(r"\d{1,3}\)|\*{1,3}|[a-z]\)", tail):
                note, txt = tail, txt[:k]
            u = Unit()
            u.size, u.bold, u.font = _para_look(txt, starts, runs, looks)
            u.i = len(out.units)
            u.raw = txt
            u.set_text(txt)
            u.scan_key = scan_key
            u.note = note
            u.opaque = opaque
            u.autonum = nums
            u.sec = p.section
            u.where = p.where
            u.caption = bool(getattr(p, "caption", False))
            u.lst = p.lst
            u.top = top if p.parent is None else None
            u.container = ("T", p.section) if p.parent is None else ("L", p.section, p.lst)
            w = p.where
            if any(k_ in w for k_ in ("숨은 설명", "메모")):
                u.kind = "hidden"
            elif any(k_ in w for k_ in ("머리말", "꼬리말", "바탕쪽")):
                u.kind = "running"
            elif any(k_ in w for k_ in ("각주", "미주")):
                u.kind = "note"
            else:
                u.kind = "body"
            if fmt == "hwp":
                rec = doc.sections[p.section].records[p.header]
                sid = rec.data[10] if len(rec.data) > 10 else 0
                u.style = style_names[sid] if sid < len(style_names) else ""
                psid = struct.unpack_from("<H", rec.data, 8)[0] if len(rec.data) >= 10 else 0
                u.outline = para_outline[psid] if psid < len(para_outline) else None
            else:
                u.style = style_names.get(p.node.attr("styleIDRef", ""), "") if p.node is not None else ""
                u.outline = para_outline.get(p.node.attr("paraPrIDRef", "")) if p.node is not None else None
            out.units.append(u)
            if u.kind == "body" and "\n" in u.raw and "\t" in u.raw:
                _cut_entries(u, out.units)
    _join_numbers(out.units)
    return out


def _join_numbers(units):
    """A heading's number set on two lines of its box, small over big ('24 -' / '01'): one number, '24-01', on the
    second line."""
    a = None
    for u in units:
        if not u.key:
            continue
        if a is not None and a.kind == u.kind == "body" and a.container == u.container and a.where == u.where \
                and re.fullmatch(r"\d{1,2}\s*[-‐–]", a.spaced) and re.fullmatch(r"\d{1,2}", u.spaced):
            u.raw = re.sub(r"\s", "", a.spaced)[:-1] + "-" + u.spaced
            u.set_text(u.raw)
            a.raw = ""
            a.set_text("")
        a = u


# ─────────────────────── HWP TOC ───────────────────────

# re.S: a long TOC title wrapped by a line break inside its paragraph ('… 향상과\n기후위기
# 대비 투자 확대 필요<tab>101' — missed before, measured on a 국감 답변서)
_SPLIT_TAB = re.compile(rf"^(.*?\S)[\s{re.escape(LEADER_CHARS)}-]*\t[\s{re.escape(LEADER_CHARS)}]*({PAGE_TOKEN})\s*$", re.S)
# leaders of three or more: dots, or hyphens / box lines ('제1호 안건 : … ------- 3' — measured;
# the PDF side's LEADER has had '-' all along)
_SPLIT_DOTS = re.compile(rf"^(.*?\S)\s*[{re.escape(LEADER_CHARS)}\-─–]{{3,}}\s*({PAGE_TOKEN})\s*$", re.S)
# page number first ('01<tab>세대를 연결하는 조직소통 전략', the lecturer on the next line): the
# 교육 자료 layout, its 'Contents' title on the 바탕쪽 (9 of 40 finished books — measured)


def entry_split(raw: str):
    """'title<tab>12' or 'title ······ 12' → (title, '12'); else None."""
    t = T.visible(raw.replace("\u00ad", ""))
    m = _SPLIT_TAB.match(t) or _SPLIT_DOTS.match(t)
    return (m.group(1).strip(), m.group(2)) if m else None


def _cut_entries(u, units):
    """A paragraph holding several TOC entries, a line break after each ('제1절 …<tab>1\\n제2절 …<tab>4',
    'title<tab>3\\n speaker'): cut after every line that ends with its page. A title broken over two
    lines keeps them together (its first line has no page)."""
    pieces, cur = [], []
    for ln in u.raw.split("\n"):
        cur.append(ln)
        m = _SPLIT_TAB.match(T.visible(ln))
        if m and T.page_value(m.group(2)):
            pieces.append("\n".join(cur))
            cur = []
    if cur and T.key("\n".join(cur)):
        pieces.append("\n".join(cur))
    if len(pieces) < 2:
        return
    for n, t in enumerate(pieces):
        if n:
            v = Unit()
            for k in Unit.__slots__:
                if hasattr(u, k):
                    setattr(v, k, getattr(u, k))
            v.i, v.piece, v.scan_key, v.note, v.autonum = len(units), units[-n].i, "", "", []
            units.append(v)
        else:
            v = u
        v.raw = t
        v.set_text(t)


LEADER = r"[·\.…‥․∙•ㆍ⋅⦁◦∘_\-]"
PTOK = r"(?:\d{1,4}|[ivxlcdm]{1,7}|[ⅰ-ⅻⅠ-Ⅻ])"


class Line:
    __slots__ = ("text", "x0", "x1", "y0", "y1", "size", "font", "bold", "page", "idx", "xs", "note", "holes", "frame",
                 "hfont")


def _small_paths(page, C):
    """Bounds (l, b, r, t) of the page's path objects, form objects opened."""
    out = []
    l, b, r, t = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()

    def walk(obj, depth):
        typ = C.FPDFPageObj_GetType(obj)
        if typ == C.FPDF_PAGEOBJ_PATH:
            if C.FPDFPageObj_GetBounds(obj, ctypes.byref(l), ctypes.byref(b), ctypes.byref(r), ctypes.byref(t)):
                out.append((l.value, b.value, r.value, t.value))
        elif typ == C.FPDF_PAGEOBJ_FORM and depth < 4:
            for k in range(C.FPDFFormObj_CountObjects(obj)):
                walk(C.FPDFFormObj_GetObject(obj, k), depth + 1)
    for k in range(C.FPDFPage_CountObjects(page)):
        walk(C.FPDFPage_GetObject(page, k), 0)
    return out


def _to_frame(fr, box, wc, hc):
    """A page-space box (l, b, r, t) in the reading space of text turned fr degrees (pdfium's
    clockwise char angle): 270 reads bottom to top (a 법 | 시행령 table set sideways on a portrait
    page — 법령집, measured), 90 top to bottom. (x0, y0, x1, y1), y up, lines going down."""
    l, b, r, t = box
    if fr == 270:
        return b, wc - r, t, wc - l
    if fr == 90:
        return hc - t, l, hc - b, r
    return l, b, r, t


def _from_frame(fr, box, wc, hc):
    x0, y0, x1, y1 = box
    if fr == 270:
        return wc - y1, x0, wc - y0, x1
    if fr == 90:
        return y0, hc - x1, y1, hc - x0
    return x0, y0, x1, y1


def read_pdf_lines(path: str, progress=None):
    """Every page's lines with geometry and font. Rules (measured, see the doc): pdfium's
    font size can be 1.0 with a scaling matrix → size × hypot(a, b); rotated text
    (landscape captions) breaks after every glyph → follow the rotated column; a
    trailing raised, smaller note mark is kept apart."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as C
    pdf = pdfium.PdfDocument(path)
    pages = []
    buf = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    l, r, b, t = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    mtx = C.FS_MATRIX()
    try:
        total = len(pdf)
        for pi in range(total):
            if progress and pi % 20 == 0:
                progress(pi, total)
            pg = pdf[pi]
            w, h = pg.get_size()
            prot = pg.get_rotation() % 360
            wc, hc = (h, w) if prot in (90, 270) else (w, h)       # the unrotated page space
            tp = pg.get_textpage()
            raw = tp.raw
            n = C.FPDFText_CountChars(raw)
            lines, cur = [], []
            # the page's reading frame: most of its text turned one way (a table set sideways) —
            # lines are built in that text's own upright space, so its rows read as rows
            degs = []
            for i in range(n):
                uc = C.FPDFText_GetUnicode(raw, i)
                if uc and not chr(uc).isspace():
                    a = C.FPDFText_GetCharAngle(raw, i)
                    degs.append(round(math.degrees(a)) % 360 if a >= 0 else 0)
            frame = 0
            for fr in (90, 270):
                k = sum(1 for d in degs if min(abs(d - fr), 360 - abs(d - fr)) <= 3)
                if k >= 20 and k >= 0.6 * len(degs):
                    frame = fr

            def flush():
                # letters printed twice a hair apart (a text shadow): '인사 말씀 인사 말씀' → once
                at, twice, kept = collections.defaultdict(list), False, []
                for c in cur:
                    if not c[0].isspace():
                        twice = any(abs(c[1] - x) <= 0.12 * c[5] and abs(c[3] - y) <= 0.12 * c[5] for x, y in at[c[0]])
                        if not twice:
                            at[c[0]].append((c[1], c[3]))
                    if not twice:
                        kept.append(c)
                cur[:] = kept
                chars = [c for c in cur if not c[0].isspace()]
                if chars:
                    ln = Line()
                    ln.text = "".join(c[0] for c in cur).strip()
                    ln.x0 = min(c[1] for c in chars)
                    ln.x1 = max(c[2] for c in chars)
                    ln.y0 = min(c[3] for c in chars)
                    ln.y1 = max(c[4] for c in chars)
                    han = [c for c in chars if "\uac00" <= c[0] <= "\ud7a3"]
                    ref = han or chars
                    hs = sorted(c[5] for c in ref)
                    ln.size = round(hs[len(hs) // 2] * 2) / 2
                    fonts = collections.Counter(c[6] for c in chars)
                    ln.font = fonts.most_common(1)[0][0]
                    # the font of its Hangul (digits and Latin often come from another font)
                    ln.hfont = collections.Counter(c[6] for c in han).most_common(1)[0][0] if han else ""
                    ln.bold = sum(c[7] >= 600 for c in chars) > len(chars) / 2
                    ln.page = pi
                    ln.frame = chars[0][10]
                    ln.xs = [(c[0], c[1], c[2]) for c in cur]
                    # a space pdfium made up in a glyph-wide gap between two Hangul syllables: a
                    # character drawn there is not in the text layer ('일·가정' printed, '일 가정'
                    # read — a 공시 매뉴얼's table, measured); judged once the page is read
                    ln.holes = [m for m in range(1, len(cur) - 1)
                                if cur[m][9] and "\uac00" <= cur[m - 1][0] <= "\ud7a3" and "\uac00" <= cur[m + 1][0] <= "\ud7a3"
                                and 0.25 * ln.size <= cur[m + 1][1] - cur[m - 1][2] <= 1.1 * ln.size]
                    base = sorted(c[3] for c in ref)[len(ref) // 2]
                    tail, k = "", len(cur) - 1
                    while k >= 0 and (cur[k][0].isspace() or (cur[k][5] < 0.85 * ln.size and cur[k][3] > base + (0.1 if cur[k][0] == ")" else 0.2) * ln.size)):
                        tail = cur[k][0] + tail
                        k -= 1
                    ln.note = ""
                    if tail.strip() and re.fullmatch(r"\s*(\d{1,3}\)|\*{1,3}|[a-z]\))\s*", tail):
                        ln.note = tail.strip()
                        ln.text = "".join(c[0] for c in cur[:k + 1]).strip()
                    lines.append(ln)
                cur.clear()

            brk = False
            uni = [C.FPDFText_GetUnicode(raw, i) for i in range(n)]
            for i in range(n):
                uc = uni[i]
                if 0xDC00 <= uc <= 0xDFFF and i and 0xD800 <= uni[i - 1] <= 0xDBFF:
                    continue        # the second half of the pair taken below
                if 0xD800 <= uc <= 0xDBFF and i + 1 < n and 0xDC00 <= uni[i + 1] <= 0xDFFF:
                    # a character beyond U+FFFF comes as two UTF-16 halves, one per char index
                    # (a symbol font's bullet U+F03DA in a 국정감사 답변 book — measured; the halves
                    # as text could not even be written out as UTF-8)
                    uc = 0x10000 + ((uc - 0xD800) << 10) + (uni[i + 1] - 0xDC00)
                elif 0xD800 <= uc <= 0xDFFF:
                    uc = 0xFFFD
                ch = chr(uc) if uc else ""
                if ch in ("\r", "\n"):
                    brk = True
                    continue
                if not ch:
                    continue
                C.FPDFText_GetCharBox(raw, i, ctypes.byref(l), ctypes.byref(r), ctypes.byref(b), ctypes.byref(t))
                ang = C.FPDFText_GetCharAngle(raw, i)
                deg = round(math.degrees(ang)) % 360 if ang >= 0 else 0
                if ch.isspace():
                    fr = next((c[10] for c in reversed(cur) if not c[0].isspace()), frame)
                else:
                    fr = frame if frame and min(abs(deg - frame), 360 - abs(deg - frame)) <= 3 else 0
                    if cur and any(not c[0].isspace() for c in cur) and \
                            next(c[10] for c in reversed(cur) if not c[0].isspace()) != fr:
                        flush()         # text of the other frame (an upright folio on a sideways page)
                if fr:
                    l.value, b.value, r.value, t.value = _to_frame(fr, (l.value, b.value, r.value, t.value), wc, hc)
                rot = abs(math.sin(math.radians(deg - fr))) > 0.9 if ang >= 0 else False
                if brk:
                    brk = False
                    last = next((c for c in reversed(cur) if not c[0].isspace()), None)
                    col = next((c for c in cur if not c[0].isspace()), None)
                    if not (rot and last is not None and last[8]
                            and abs((l.value + r.value) / 2 - (col[1] + col[2]) / 2) < 0.5 * last[5]
                            and -1 <= b.value - last[4] < 2.5 * last[5]):
                        flush()
                    elif b.value - last[4] > 0.3 * last[5]:
                        cur.append((" ", last[2], last[2], last[4], last[4], 1, "", 400, True, False, last[10]))
                C.FPDFText_GetMatrix(raw, i, ctypes.byref(mtx))
                size = C.FPDFText_GetFontSize(raw, i) * math.hypot(mtx.a, mtx.b)
                # pdfium does not always mark a line change (대학 A 고객 원고: a paragraph's
                # last line and the next heading came as one line) — a glyph that does not
                # overlap the line's height starts a new line
                if not rot and not ch.isspace() and cur:
                    body_chars = [c for c in cur if not c[0].isspace() and not c[8]]
                    if body_chars:
                        ymin = min(c[3] for c in body_chars)
                        ymax = max(c[4] for c in body_chars)
                        if t.value < ymin - 0.1 * size or b.value > ymax + 0.1 * size:
                            flush()
                C.FPDFText_GetFontInfo(raw, i, buf, 256, ctypes.byref(flags))
                wt = C.FPDFText_GetFontWeight(raw, i)
                gen = ch == " " and C.FPDFText_IsGenerated(raw, i) == 1
                cur.append((ch, l.value, r.value, b.value, t.value, size, buf.value.decode("latin-1", "replace"), wt, rot, gen, fr))
            flush()
            # a hole only where something is drawn in the gap (the '·' of '일·가정' is a stack of
            # tiny path objects — measured); a made-up word space has nothing there
            # and right after a line's last syllable ('38. 투자 및 출자·' / '출연 현황' — measured)
            marks = _small_paths(pg.raw, C)
            if marks:
                fmarks = {fr: [_to_frame(fr, m, wc, hc) for m in marks] for fr in {ln.frame for ln in lines}}

                def drawn(x0, x1, ln):
                    return any(x0 <= (a + c) / 2 <= x1 and ln.y0 - 0.2 * ln.size <= (b + d) / 2 <= ln.y1 + 0.2 * ln.size
                               and c - a <= 1.2 * ln.size and d - b <= 1.2 * ln.size for a, b, c, d in fmarks[ln.frame])
                for ln in lines:
                    ln.holes = [m for m in ln.holes if drawn(ln.xs[m - 1][2] - 0.2, ln.xs[m + 1][1] + 0.2, ln)]
                    if ln.holes:
                        xs = list(ln.xs)
                        for m in ln.holes:
                            xs[m] = (T.UNREAD, xs[m][1], xs[m][2])
                        lead = len("".join(x[0] for x in ln.xs)) - len("".join(x[0] for x in ln.xs).lstrip())
                        text = list(ln.text)
                        for m in ln.holes:
                            if 0 <= m - lead < len(text) and text[m - lead] == " ":
                                text[m - lead] = T.UNREAD
                        ln.text, ln.xs = "".join(text), xs
                    last = next((x for x in reversed(ln.xs) if not x[0].isspace()), None)
                    if last is not None and "\uac00" <= last[0] <= "\ud7a3" and not ln.note and \
                            drawn(last[2] + 0.1, last[2] + 0.8 * ln.size, ln):
                        ln.holes.append(len(ln.xs))
                        ln.xs = list(ln.xs) + [(T.UNREAD, last[2], last[2] + 0.3 * ln.size)]
                        ln.text += T.UNREAD
                        ln.x1 = max(ln.x1, last[2] + 0.3 * ln.size)
            else:
                for ln in lines:
                    ln.holes = []
            # horizontal rules (unrotated page space, (x0, y, x1)): table borders, box edges —
            # the block model never joins two lines a rule runs between
            rules = []
            for a, b_, c, d in marks:
                if c - a >= 8:
                    rules += [(a, (b_ + d) / 2, c)] if d - b_ <= 2.0 else [(a, b_, c), (a, d, c)]
            merged = []
            for ln in lines:
                pv = merged[-1] if merged else None
                if (pv is not None and pv.frame == ln.frame and abs((pv.y0 + pv.y1) / 2 - (ln.y0 + ln.y1) / 2) < 0.3 * max(1, pv.y1 - pv.y0)
                        and ln.x0 >= pv.x1 - 1 and ln.x0 - pv.x1 < 4 * max(pv.y1 - pv.y0, 1) and abs(pv.size - ln.size) < 0.6
                        and not re.search(LEADER + "{2,}", pv.text)):
                    pv.text = (pv.text + " " + ln.text) if ln.x0 - pv.x1 > 0.25 * (pv.y1 - pv.y0) else pv.text + ln.text
                    pv.x1 = ln.x1
                    pv.y0, pv.y1 = min(pv.y0, ln.y0), max(pv.y1, ln.y1)
                    pv.xs = pv.xs + [(" ", pv.x1, pv.x1)] + ln.xs
                    pv.note = ln.note
                    continue
                merged.append(ln)
            merged = _split_articles([e for ln in merged for part in _split_captions(ln) for e in _split_entries(part)])
            for k, ln in enumerate(merged):
                ln.idx = k
            pages.append({"w": w, "h": h, "rot": prot, "cw": wc, "ch": hc, "frame": frame, "lines": merged,
                          "rules": rules})
            tp.close()
            pg.close()
    finally:
        pdf.close()
    return pages


def _split_captions(ln):
    """Two captions side by side read as one line ('[그림 3-7] … 조감도' 5.9 em '[그림 3-8] …',
    '… 증축 구상' 1.1 em '[그림 3-13] …' with 0.6 em word gaps — a 성과분석 report, measured):
    split where a caption of the same kind and another number starts after a gap wider than
    1 em and half again as wide as any other gap of the line."""
    s0 = T.scheme(ln.text)
    if s0[0] not in ("그림", "표"):
        return [ln]
    idx = [m for m, x in enumerate(ln.xs) if not x[0].isspace()]
    gaps = [(ln.xs[b][1] - ln.xs[a][2], b) for a, b in zip(idx, idx[1:])]
    for g, b in gaps:
        if g < 1.0 * ln.size or any(o >= g / 1.5 for o, c in gaps if c != b):
            continue
        rest = "".join(x[0] for x in ln.xs[b:]).strip()
        s1 = T.scheme(rest)
        if s1[0] != s0[0] or s1[1] == s0[1]:
            continue
        head = "".join(x[0] for x in ln.xs[:b]).strip()
        if ln.note and rest.endswith(ln.note):
            rest = rest[:-len(ln.note)].rstrip()
        out = []
        for text, xs, lo in ((head, ln.xs[:b], 0), (rest, ln.xs[b:], b)):
            part = Line()
            for a in Line.__slots__:
                if hasattr(ln, a):
                    setattr(part, a, getattr(ln, a))
            vis = [x for x in xs if not x[0].isspace()]
            part.text, part.xs = text, list(xs)
            part.x0, part.x1 = min(x[1] for x in vis), max(x[2] for x in vis)
            part.holes = [m - lo for m in ln.holes if lo <= m < lo + len(xs)]
            part.note = ln.note if lo else ""
            out.append(part)
        return out[:1] + _split_captions(out[1])
    return [ln]


def _cut_line(ln, b):
    """ln split before xs[b]: two Lines with their own text, box and holes."""
    out = []
    for xs, lo in ((ln.xs[:b], 0), (ln.xs[b:], b)):
        part = Line()
        for a in Line.__slots__:
            if hasattr(ln, a):
                setattr(part, a, getattr(ln, a))
        vis = [x for x in xs if not x[0].isspace()]
        part.text, part.xs = "".join(x[0] for x in xs).strip(), list(xs)
        part.x0, part.x1 = min(x[1] for x in vis), max(x[2] for x in vis)
        part.holes = [m - lo for m in ln.holes if lo <= m < lo + len(xs)]
        part.note = ln.note if lo else ""
        out.append(part)
    if ln.note and out[1].text.endswith(ln.note):
        out[1].text = out[1].text[:-len(ln.note)].rstrip()
    return out


_ENTRY_END = re.compile(rf"{LEADER}{{2,}}\s*{PTOK}(?=\s)", re.I)


def _split_entries(ln):
    """Two TOC columns read as one line ('제7조의9(…) ·····30   제5조(전문위원회) ·····30' —
    a 법 | 시행령 TOC, one row per line, measured): split after a leader and its page number
    where a gap of 1 em or more is followed by more text."""
    raw = "".join(x[0] for x in ln.xs)
    for m in _ENTRY_END.finditer(raw):
        end = m.end()
        b = next((k for k in range(end, len(ln.xs)) if not ln.xs[k][0].isspace()), None)
        if b is None:
            break
        if ln.xs[b][1] - ln.xs[end - 1][2] >= 1.0 * ln.size and \
                len(re.findall(r"[가-힣A-Za-z]", raw[b:])) >= 2:
            head, rest = _cut_line(ln, b)
            return [head] + _split_entries(rest)
    return [ln]


def _split_articles(lines):
    """Two table cells on one baseline where the second opens a legal article ('제28조의6 삭제
    <2023. 3. 14.>' 15 em '제29조의6 삭제 <2023. 9. 12.>'; '… 자신의 개인정보를' 1.0 em
    '제43조(개인정보의 정정･삭제 등) ① …' — a 법 | 시행령 table, measured): an article heading
    starts its cell, so a gap before '제N조' / '부칙' is a cell border when it is 3 em wide, or
    0.8 em where the page's other lines start just right of it (the column's edge; the article
    heading hangs 1 em left of its indented lines: 382 vs 392 — measured)."""
    starts = collections.Counter((ln.frame, round(ln.x0)) for ln in lines)

    def column(fr, x, size):
        return sum(c for (f, x0), c in starts.items() if f == fr and x - 2 <= x0 <= x + 1.5 * size) >= 3

    def split(ln):
        xs = ln.xs
        vis = [k for k, x in enumerate(xs) if not x[0].isspace()]
        for a, b in zip(vis, vis[1:]):
            g = xs[b][1] - xs[a][2]
            if (g >= 3 * ln.size or (g >= 0.8 * ln.size and column(ln.frame, xs[b][1], ln.size))) and \
                    re.match(r"제\s*\d+\s*조|부\s*칙", "".join(x[0] for x in xs[b:])):
                head, rest = _cut_line(ln, b)
                return [head] + split(rest)
        return [ln]
    return [q for ln in lines for q in split(ln)]


def view_box(p, ln):
    """A line's box as the page is seen: pdfium gives glyph boxes in the unrotated page space
    while the page size is the turned one — on a landscape page set /Rotate 90 the folio sits
    on the side in that space and the running head's '4' of '제4차 추진위원회' stood in the
    foot band (a 회의자료, measured). (x0, y0, x1, y1), y up."""
    r, w, h = p.get("rot", 0), p["w"], p["h"]
    x0, y0, x1, y1 = ln.x0, ln.y0, ln.x1, ln.y1
    fr = getattr(ln, "frame", 0) or 0
    if fr:
        # a line of turned text: built in its own upright space, back to the page space first
        x0, y0, x1, y1 = _from_frame(fr, (x0, y0, x1, y1), p.get("cw", w), p.get("ch", h))
    if r == 90:
        return y0, h - x1, y1, h - x0
    if r == 180:
        return w - x1, h - y1, w - x0, h - y0
    if r == 270:
        return w - y1, x0, w - y0, x1
    return x0, y0, x1, y1


def read_box(p, ln):
    """A line's box as a reader holding the page to read it sees it: turned text in its own
    upright space (the book turned), other text as the page is seen."""
    if getattr(ln, "frame", 0):
        return ln.x0, ln.y0, ln.x1, ln.y1
    return view_box(p, ln)


_COMMON = set("의이는을를에가한고다하서로과및기적인대수것도있지사정보시자부제연구장절표그림")


def text_health(pages):
    han = [c for p in pages for ln in p["lines"] for c in ln.text if "\uac00" <= c <= "\ud7a3"]
    empty = sum(1 for p in pages if sum(len(ln.text) for ln in p["lines"]) < 30)
    ratio = sum(c in _COMMON for c in han) / len(han) if han else 0.0
    return {"hangul": len(han), "common": ratio, "empty": empty, "pages": len(pages)}


_SYM_LINE = re.compile(r"[\uf020-\uf07e\s]+")


def sym_ascii(text: str) -> str:
    """A line written only in a symbol-encoded font (U+F020–F07E = ASCII 0x20–0x7E: a page
    number '- 38 -' came as U+F02D U+F033 U+F038 — measured on a 국감 답변서) read as ASCII.
    Other text is returned as it is."""
    if text and _SYM_LINE.fullmatch(text) and not text.isspace():
        return "".join(chr(ord(c) - 0xF000) if "\uf020" <= c <= "\uf07e" else c for c in text)
    return text


def running_elements(pages):
    """(page, line) of text repeated (digits/roman → #) at the same place on ≥ 3 pages."""
    def k(ln):
        return (re.sub(r"\d+|\b[ivxlcdm]+\b", "#", " ".join(sym_ascii(ln.text).split()), flags=re.I),
                round(ln.y0 / 6), round(ln.x0 / 30) if len(ln.text) > 12 else 0)
    cnt = collections.Counter()
    for p in pages:
        for key in {k(ln) for ln in p["lines"]}:
            cnt[key] += 1
    run = set()
    for pi, p in enumerate(pages):
        for ln in p["lines"]:
            if cnt[k(ln)] >= 3 and len(T.key(ln.text)) <= 80:
                run.add((pi, ln.idx))
    # the second line of a wrapped heading is not a running line though it repeats ('5-2. 최근 5년간
    # 감사원 지적사항 및 조치내역, 현재까지' / '미조치내역, 미조치사유, 향후 조치계획' — the same
    # second line under 5-2, 5-3, 5-4 of a 국정감사 답변 book, measured): right under a line that
    # is not repeated, in its size and font, one line pitch down, starting inside it
    for pi, p in enumerate(pages):
        ls = p["lines"]
        for n in range(1, len(ls)):
            ln, pv = ls[n], ls[n - 1]
            if (pi, ln.idx) in run and (pi, pv.idx) not in run and pv.frame == ln.frame and \
                    abs(pv.size - ln.size) <= 0.3 and pv.font == ln.font and \
                    0 <= pv.y0 - ln.y1 <= 0.8 * ln.size and pv.x0 - 2 <= ln.x0 <= pv.x0 + 3 * ln.size and \
                    not re.search(r"(다|음|함|임|됨)[.。]?$", pv.text.strip()):
                run.discard((pi, ln.idx))
    # a head whose text changes with the section stands in the slot (place, font) the other
    # sections' heads use, even where it is printed once (a 2-page case of a 사례집 has its
    # title head on one odd page only; a long title set at 8.5pt instead of 9 — measured)
    # Only small print: a head is not bigger than the body text (a 매뉴얼's item titles at the
    # top of their pages are headings — measured)
    sizes = collections.Counter()
    for p in pages:
        for ln in p["lines"]:
            sizes[round(ln.size * 2) / 2] += len(ln.text)
    body_size = sizes.most_common(1)[0][0] if sizes else 0

    def slot(p, ln):
        _, y0, _, y1 = view_box(p, ln)
        if (y1 > p["h"] * 0.91 or y0 < p["h"] * 0.09) and ln.size <= body_size + 0.25:
            return round(y0 / 3), ln.font
        return None
    slots = collections.Counter()
    for pi, p in enumerate(pages):
        for key in {slot(p, ln) for ln in p["lines"] if (pi, ln.idx) in run}:
            if key:
                slots[key] += 1
    need = max(5, len(pages) // 20)
    for pi, p in enumerate(pages):
        for ln in p["lines"]:
            if (pi, ln.idx) not in run and len(T.key(ln.text)) <= 80:
                key = slot(p, ln)
                if key and slots[key] >= need:
                    run.add((pi, ln.idx))
    # the number box of a heading stands at one place on many pages and is a number: no running line. Bigger than
    # the body text, right beside a big line that is not repeated ('24-04' ⁞ '○○ 기능을 갖춘 … 시스템' / '개발')
    for pi, p in enumerate(pages):
        big = [ln for ln in p["lines"] if ln.size >= body_size + 2]
        for ln in big:
            if (pi, ln.idx) in run and re.fullmatch(r"\d{1,2}(?:-\d{1,2})?[.)]?", ln.text.strip()) and any(
                    (pi, o.idx) not in run and o.frame == ln.frame and 0 <= o.x0 - ln.x1 <= 4 * ln.size
                    and 0.7 * ln.size <= o.size <= 1.5 * ln.size and min(o.y1, ln.y1) > max(o.y0, ln.y0) for o in big):
                run.discard((pi, ln.idx))
    return run


def _label_cands(pages, sigs=None, band=0.09):
    cands = []
    for p in pages:
        c = []
        for ln in p["lines"]:
            _, y0, _, y1 = view_box(p, ln)
            if y1 > p["h"] * (1 - band) or y0 < p["h"] * band:
                text = sym_ascii(ln.text)
                pat = re.sub(r"[0-9]+|\b[ivxlcdm]+\b|[ⅰ-ⅻⅠ-Ⅻ]", "#", text, flags=re.I).strip()
                sig = (pat[:12], round(y0 / 4))
                if sigs is not None and sig not in sigs:
                    continue
                for tok in re.findall(r"[0-9]{1,4}|[ivxlcdmⅰ-ⅻⅠ-Ⅻ]+", text, re.I):
                    v = T.page_value(tok)
                    if v:
                        c.append((v[0], v[1], sig))
        cands.append(c)
    return cands


def _chain(cands, n):
    labels, src = [None] * n, [None] * n
    for kind in ("a", "r"):
        offs = collections.defaultdict(set)
        for pi, c in enumerate(cands):
            for k, v, sig in c:
                if k == kind:
                    offs[v - pi].add(pi)
        for off, pis in sorted(offs.items(), key=lambda kv: -len(kv[1])):
            if len(pis) < 3:
                continue
            for pi in pis:
                if labels[pi] is None:
                    labels[pi] = (kind, pi + off)
                    # the folio-like line when two give the number (a '제4차' head on page 4)
                    src[pi] = min((sig for k, v, sig in cands[pi] if k == kind and v - pi == off),
                                  key=lambda sg: len(re.sub(r"[#\s]", "", sg[0])))
    return labels, src


def page_labels(pages):
    """Printed page per physical page: ('a'|'r', n) and how it is known — 'seen' (on the
    page), 'sandwich' (between two seen pages of one chain: certain), 'guess', None."""
    n = len(pages)

    def seen_with(band):
        allc = _label_cands(pages, band=band)
        labels, src = _chain(allc, n)
        sigc = collections.Counter(s for s in src if s)
        sigs = {s for s, c in sigc.items() if c >= 3}
        labels, src = _chain(_label_cands(pages, sigs, band), n)
        # a decorated number the book uses ('- # -') standing at another height on a page no
        # chain reached: a section of two pages printed '- 3 -', '- 4 -' 14 pt higher in a
        # 질의답변서 (measured). Plain digits stay chain-only (any number in the band).
        # Only a folio's own marks: a running head with a number in its words ('제#차 추진위원회
        # 회의' — measured) is not a page-number shape.
        pats = {sg[0] for sg in sigs if re.search(r"[^#\s]", sg[0])
                and not re.search(r"[가-힣A-Za-z]", re.sub(r"쪽|페이지|page|p\.?", "", sg[0], flags=re.I))}
        for pi in range(n):
            if labels[pi] is None and pats:
                vals = {(k, v) for k, v, sg in allc[pi] if sg[0] in pats}
                if len(vals) == 1:
                    labels[pi] = vals.pop()
                    src[pi] = ("decorated", pi)
        return labels, src
    labels, src = seen_with(0.09)
    # a wide bottom margin: numbers 80 pt above the edge of an A4 page (research institute report,
    # 10 of 144 pages seen) — a wider band only when the narrow one sees under half the pages
    with_text = sum(1 for p in pages if p["lines"])
    if sum(1 for x in labels if x) < 0.5 * with_text:
        wide = seen_with(0.13)
        if sum(1 for x in wide[0] if x) > sum(1 for x in labels if x):
            labels, src = wide
    how = ["seen" if lab else None for lab in labels]
    for pi in range(n):
        if labels[pi] is not None:
            continue
        lo = next((j for j in range(pi - 1, -1, -1) if how[j] == "seen"), None)
        hi = next((j for j in range(pi + 1, n) if how[j] == "seen"), None)
        if lo is not None and hi is not None and labels[lo][0] == labels[hi][0] and labels[lo][1] - lo == labels[hi][1] - hi:
            labels[pi] = (labels[lo][0], labels[lo][1] + pi - lo)
            how[pi] = "sandwich"
        elif (lo is not None and hi is not None and labels[hi][0] == labels[lo][0] and hi - pi < pi - lo
              and labels[hi][1] - (hi - pi) >= 1):
            # between two chains that disagree (the numbering starts again in between): the nearer
            labels[pi] = (labels[hi][0], labels[hi][1] - (hi - pi))
            how[pi] = "guess"
        elif (lo is not None and hi is not None and labels[lo][0] != labels[hi][0] and hi - pi <= 4
              and labels[hi][1] - (hi - pi) >= 1):
            # Roman front matter, then the first chapter's 간지 and its blank back before the page
            # printed 3: 1 and 2 (three books, measured)
            labels[pi] = (labels[hi][0], labels[hi][1] - (hi - pi))
            how[pi] = "guess"
        elif lo is not None and ((hi is None and pi - lo <= 2) or (hi is not None and labels[hi][0] == labels[lo][0])):
            # not across a change of numbering, and past the last seen number only for a page
            # or two: roman front matter → a body whose numbers are pictures was guessed 'xi'
            # for printed 5, all the way to the end (measured on a 국감 답변서)
            labels[pi] = (labels[lo][0], labels[lo][1] + pi - lo)
            how[pi] = "guess"
        elif lo is None and hi is not None and hi - pi <= 4 and labels[hi][1] - (hi - pi) >= 1:
            # a 간지 or chapter page just before the first printed number
            labels[pi] = (labels[hi][0], labels[hi][1] - (hi - pi))
            how[pi] = "guess"
        elif lo is None and hi is not None and labels[hi] == ("a", hi + 1):
            # front matter before a first number that counts every page from the cover (printed =
            # physical): the unprinted front pages counted the same way (a 간지 on page 5 that the
            # TOC lists, numbers printed from page 20 on — 법령집, measured); a guess, never an error
            labels[pi] = ("a", pi + 1)
            how[pi] = "guess"
    breaks = []
    seen = [i for i in range(n) if how[i] == "seen"]
    for a, b in zip(seen, seen[1:]):
        if labels[a][0] == labels[b][0] and labels[b][1] - labels[a][1] != b - a:
            if labels[b][1] <= b - a:
                # the numbering starts again at 1 on a page between (each 의원's answers numbered
                # from 1 in a 질의답변서, the TOC restarting with them — measured): a new part,
                # not a page out of order; a wrong TOC page there still shows as a page error
                continue
            breaks.append((a, b))
    return labels, how, breaks


def toc_split(ln):
    m = re.match(rf"^(.*?\S)\s*{LEADER}{{2,}}\s*({PTOK})$", ln.text, re.I)
    if m:
        # only leader on this line: a long title wrapped above it ('제20조(… 통지)' / '······50' —
        # 법령집, measured) — no title of its own, not a lone '·'
        if re.fullmatch(rf"(?:{LEADER}|\s)+", m.group(1)):
            return "", m.group(2)
        return m.group(1).strip(), m.group(2)
    # one dot as the leader, then a space and the page ('2. 비급여 관리 필요 · 7', '… 초과 심각· 19'
    # — a 질의답변서 TOC, measured; the wide-gap rule below missed the long titles)
    m = re.match(rf"^(.*?\S)\s*[·∙•ㆍ]\s+({PTOK})$", ln.text, re.I)
    if m and T.key(m.group(1)):
        return m.group(1).strip(), m.group(2)
    m = re.match(rf"^(.*\S)\s+({PTOK})$", ln.text, re.I)
    if m:
        xs = [x for x in ln.xs if not x[0].isspace()]
        tl = len(m.group(2))
        if len(xs) > tl and xs[-tl][1] - xs[-tl - 1][2] > 3 * ln.size:
            return m.group(1).strip(), m.group(2)
    return None


def strip_own_page(text: str, label) -> str:
    """A running line without the page's own printed number at its start or end
    ('… ○○의 이해 | 5'; the bar an unmapped glyph that comes as U+0002 — measured)."""
    t = T.spaced(re.sub(r"[\x00-\x08\x0b-\x1f]", " ", text))
    pt = re.escape(T.page_text(label))
    sep = r"[-–|·_]"           # 'Ⅰ. 서론 _3' (measured)
    return re.sub(rf"^{sep}?\s*{pt}\s*{sep}?\s+|\s+{sep}?\s*{pt}\s*{sep}?$", "", t).strip()


def blank_pages(path, pis):
    """The pages of pis (no body text on them) that draw nothing but a running head and thin rules: a blank back
    page. A 간지 set as a picture or in outlined letters is not one."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as C
    out, box = set(), [ctypes.c_float() for _ in range(4)]

    def draws(obj, h, depth):
        typ = C.FPDFPageObj_GetType(obj)
        if typ == C.FPDF_PAGEOBJ_TEXT:
            return False
        if typ == C.FPDF_PAGEOBJ_FORM and depth < 4:
            return any(draws(C.FPDFFormObj_GetObject(obj, k), h, depth + 1) for k in range(C.FPDFFormObj_CountObjects(obj)))
        if not C.FPDFPageObj_GetBounds(obj, *[ctypes.byref(x) for x in box]):
            return True
        l, b, r, t = (x.value for x in box)
        if b >= 0.88 * h or t <= 0.12 * h:
            return False                # in the head or the foot
        return typ != C.FPDF_PAGEOBJ_PATH or min(r - l, t - b) > 5
    pdf = pdfium.PdfDocument(path)
    try:
        for pi in pis:
            pg = pdf[pi]
            h = pg.get_size()[1]
            if not pg.get_rotation() and not any(draws(C.FPDFPage_GetObject(pg.raw, k), h, 0)
                                                 for k in range(C.FPDFPage_CountObjects(pg.raw))):
                out.add(pi)
            pg.close()
    finally:
        pdf.close()
    return out


def _join_number_lines(lines):
    """PDF: the same as _join_numbers — a small '24 -' right over the big '01 …' it belongs to is one number."""
    out = []
    for ln in lines:
        a = out[-1] if out else None
        m = re.match(r"\d{1,2}(?=\s|$)", ln.text)
        if a is not None and m and re.fullmatch(r"\d{1,2}\s*[-‐–]", a.text) and a.frame == ln.frame and a.size <= ln.size \
                and -0.3 * ln.size <= a.y0 - ln.y1 <= ln.size:
            num = [x for x in ln.xs if not x[0].isspace()][:len(m.group())]
            if a.x0 < num[-1][2] and num[0][1] < a.x1:
                head = [x for x in a.xs if x[0].isdigit()]
                head.append(("-", head[-1][2], a.x1))
                xs = list(ln.xs)
                while xs and xs[0][0].isspace():
                    xs.pop(0)
                ln.holes = [h + len(head) - (len(ln.xs) - len(xs)) for h in ln.holes]
                ln.xs = head + xs
                ln.text = "".join(x[0] for x in head) + ln.text
                ln.x0, ln.y1 = min(a.x0, ln.x0), max(a.y1, ln.y1)
                out.pop()
        out.append(ln)
    return out


def read_pdf(path: str, progress=None) -> Doc:
    pages = read_pdf_lines(path, progress)
    for p in pages:
        p["lines"] = _join_number_lines(p["lines"])
    doc = Doc("pdf", path)
    doc.pages = pages
    doc.info["health"] = text_health(pages)
    run = running_elements(pages)
    doc.labels, doc.how, doc.breaks = page_labels(pages)
    for pi, p in enumerate(pages):
        for ln in p["lines"]:
            u = Unit()
            u.i = len(doc.units)
            u.raw = ln.text
            u.set_text(ln.text)
            u.note = ln.note
            u.page = pi
            u.line = ln
            u.where = ""
            u.container = ("P", pi)
            u.kind = "running" if (pi, ln.idx) in run else "body"
            u.style = f"{ln.font} {ln.size:g}pt"
            doc.units.append(u)
    # the first page of each stretch of pages a repeated line stands on: a question title
    # repeated at the top of every page of its answer (국감 답변서) is a running element, but
    # its first page is where the heading is — a weak place for a heading, never a pass
    # The page's own number read into a running line ('1장 연구개요 3', '부록 169' — measured) is
    # taken off first, so the line reads the same on every page
    for u in doc.units:
        if u.kind == "running" and doc.labels is not None and doc.labels[u.page] is not None:
            bare = strip_own_page(u.raw, doc.labels[u.page])
            if bare != u.raw and T.key(bare):
                u.raw = bare
                u.set_text(bare)
    on_pages = collections.defaultdict(set)
    for u in doc.units:
        if u.kind == "running" and len(u.key) >= 2 and re.search(r"[가-힣A-Za-z]", u.key):
            on_pages[u.key].add(u.page)
    for u in doc.units:
        # (a head on odd pages only skips a page)
        if u.kind == "running" and u.key in on_pages and not on_pages[u.key] & {u.page - 1, u.page - 2}:
            u.first_run = True
    # body text per page (not running heads / page numbers): a page with almost none is a
    # picture page — a heading on it cannot be read
    chars = [0] * len(pages)
    for u in doc.units:
        if u.kind == "body":
            chars[u.page] += len(u.key)
    doc.info["page_chars"] = chars
    doc.info["blank"] = blank_pages(path, [pi for pi, n in enumerate(chars) if not n])
    return doc
