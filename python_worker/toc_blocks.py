"""목차 검토 — the block model: a book as the pieces of text a reader takes in at once.

A block is one HWP/HWPX paragraph, or the PDF lines of one paragraph. Lines are joined into
blocks here and nowhere else (joined where they were needed, in six places with six limits,
every new book broke one of them).

How text becomes blocks (one rule set for both formats):
  * PDF lines are first cut into their cells: a table row is not a line, its cells are. A cut
    is a gap of 1.5 em, or of 1 em that is far wider than the line's other gaps — never where
    every gap is alike (letter-spaced titles), never leaving one character alone, never before
    a page number that ends the line (a TOC line without leaders). A line none of whose cells
    joined anything above or below is one line again, its cell borders kept as `cell` cuts
    (a title spread over the width: '1. 결산      현황');
  * a number / label / ID box ('제1장', '01', '[참고]', '전략과제 2', 'SFR-001', 'PART' over 'Ⅰ')
    joins the block after it — in another cell or text box, beside, below or centred under —
    or, when that one has a number of its own, the display title just before it (a 간지 that
    prints the number under it);
  * PDF: a cell joins the block right above it in its column when it is the same frame and
    kind, less than a blank line below (1.5 × the line pitch measured on that page at that
    size, never more than 2 × the size), no rule between (a table border), the same size
    (± 0.5 pt), weight and Hangul font, aligned with it (left, hanging under the text after a
    number, centred or right), without a number or bullet of its own, under a line that ends
    no sentence and no TOC page reference — and that line really goes on: the cell's first
    word would not have fitted on it, a bracket is open, it ends inside a phrase (',' '및' …),
    both are display type (set bigger than the text, where titles are broken by hand), a
    centred line wraps under a centred line, or it is the start of a numbered item. Whatever
    the look: the rest of a line the reader split where its size changes (same baseline, no
    gap), a bracket opened above that closes here, a bracketed aside under a short title;
  * HWP: a paragraph is already whole; display-type paragraphs broken by hand join like PDF
    display lines, and a bracketed aside joins the title above it.

What a block knows: its text, its units (PDF: one per cell), physical page, look (font,
size, bold, style, outline level), container / cell / box, bbox, numbering (number and
title apart when the number has its own box), the places a heading that opens the block can
end (`cuts`: line ends, a field-marked heading's end, an article's closing bracket, the
start of a law's amendment note) — such a heading is matched as the block's start, never as
a candidate kind of its own — and how much it looks like a heading (`head`, 0–1, the reasons
in `feats`).

Printed pages are not stored: `toc_check.Pages.of(block.unit)` answers for the block's title
unit as for any unit (a PDF cell keeps its line's page).
"""

import collections
import copy
import re

import toc_text as T

# ─────────────────────── text rules the blocks use ───────────────────────

# a sentence with its full stop; 개조식 endings without one ('… 포함', '… 선임' are nouns too)
# count only under a line that does not reach the column's edge
SENTENCE_END = re.compile(r"(다|요|음|함|임|됨)\s*[.。]\s*$")
SOFT_END = re.compile(r"(함|됨|음|임)\s*$")
# HWP: a heading marked by a field at the paragraph's start (한글's 차례 표시, what its TOC is
# made from): U+E003 heading U+E004 text — KS-Tracker's CH_FIELD_BEGIN / END stand-ins
FIELD_LEAD = re.compile(r"^[\s\ue000-\ue002\ue005-\ue01f]*\ue003([^\ue003\ue004]+)\ue004(.*)$", re.S)
# a law's amendment note after a heading ('제27조 삭제 <2024. 5. 1.>', '… <개정 2011. 5. 9.>',
# '[본조신설 2019. 12. 30.]', '부칙 <제10465호, 2011. 3. 29.>'): history, never in a TOC
_DATE = r"\d{4}\s*\.\s*\d{1,2}\s*\.(?:\s*\d{1,2}\s*\.?)?"
AMEND_TAIL = re.compile(rf"(?:\s*[<\[〈]\s*(?:(?:개정|신설|삭제|본조신설|전문개정|제목개정|타법개정|일부개정|시행일)\s*)?"
                        rf"(?:(?:법률|대통령령|총리령|[가-힣]{{1,8}}부령|[가-힣]{{1,12}}고시|[가-힣]{{1,12}}훈령)?\s*제\s*[\d-]+\s*호\s*,\s*)?"
                        rf"{_DATE}(?:\s*,\s*{_DATE})*\s*[>\]〉])+\s*$")
ID_BOX = re.compile(r"[A-Z]{2,6}[-‐–_]?\d{1,4}(?:[-.]\d{1,3})?")
# a word and a number alone in a box: '전략과제 2', '과제 1', 'STEP 01', '강의 3'
_WORD_NUM = re.compile(r"[\[<〈【(]?\s*[가-힣A-Za-z]{1,8}\s*(?:\d{1,2}|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ])\s*[\]>〉】)]?")
_WORD = re.compile(r"[가-힣A-Za-z]{1,8}")
_ARTICLE = re.compile(r"^제\s*\d+\s*조(?:\s*의\s*\d+)?\s*\(")
# a new item: a bullet, a circled number, or any symbol (a symbol-font glyph, '▢', 'ㅇ') and a space
_BULLET = re.compile(rf"^\s*(?:[{re.escape(T.BULLETS)}□■◦▪▢▣❍◯\-–]|[①-⑳⑴-⒇❶-❿]"
                     r"|[\ue000-\uf8ff\U000f0000-\U0010fffd]|ㅇ\s|[^\w\s(\[<〈《「『【（\"'‘“]\s)")
# the line above goes on: it ends inside a phrase
_GOES_ON = re.compile(r"(?:[,，·ㆍ･/\-–(\[「『〈《【（]|및|또는|와|과|의)\s*$")
_HEADING_STYLE = re.compile(r"개요|제목|장|절|간지|heading|title|chapter", re.I)
_CELL = re.compile(r"(표 \d+) \((\d+)행 (\d+)열\)")
PTOK = r"(?:\d{1,4}|[ivxlcdm]{1,7}|[ⅰ-ⅻⅠ-Ⅻ])"
_LEADER = "·.…‥․∙•ㆍ⋅⦁◦∘_\\-･・‧⋯─—–~"


# a line that opens with a label and its number: '부록 2. …', '[참고 1] …', '과제 3: …'
_LABEL_NUM = re.compile(r"^\s*[\[<〈【(（]?\s*[가-힣A-Za-z]{1,8}\s*\d{1,2}\s*(?:[.．:：)\]>〉】）]|$)")


def numbered(text: str) -> bool:
    """The text opens with a number of its own — a new item, never the rest of the line above."""
    return bool(T.scheme(text)[0] or _LABEL_NUM.match(text))


def aside(above: str, text: str) -> bool:
    """text is one bracketed aside under a short title that ends no sentence — the speaker's
    affiliation, a subtitle: '○○○ 고문' / '(전 ○○부, ○○법인 고문)'. It belongs to the title
    (a TOC lists it or leaves it out; a block that holds it is found either way)."""
    t = T.spaced(text)
    if len(T.key(above)) > 40 or len(T.key(t)) > 60 or not t or t[0] not in "(（[" or _ends(above):
        return False
    close = {"(": ")", "（": "）", "[": "]"}[t[0]]
    depth = 0
    for k, ch in enumerate(t):
        if ch == t[0]:
            depth += 1
        elif ch == close:
            depth -= 1
            if depth == 0:
                return k == len(t) - 1
    return False


def is_numbox(text: str) -> bool:
    """A box holding only a heading number, a label or an ID code — designs put these in a
    box of their own beside or above the title."""
    t = T.spaced(text)
    return bool(T.numbering_only(t) or T.label_only(t) or ID_BOX.fullmatch(T.key(t)) or _WORD_NUM.fullmatch(t))


def _unclosed(text: str) -> bool:
    return sum(text.count(c) for c in "([{（「『〈《【") > sum(text.count(c) for c in ")]}）」』〉》】")


def _closes(above: str, text: str) -> bool:
    """text closes a bracket left open above ('… 감면 연장(○○○Ⅳ, ○○○Ⅱ 의원안, 정부안' /
    '제81조)'): the rest of one heading, whatever its look or its start says."""
    if not _unclosed(above):
        return False
    m = re.search(r"[(\[{（「『〈《【)\]}）」』〉》】]", text)
    return bool(m) and m.group() in ")]}）」』〉》】"


def word_and_number(word: str, num: str) -> bool:
    """A label word in one box and a number in the next ('PART' over a big 'Ⅰ', '과제' / '01'):
    together one number box."""
    return bool(_WORD.fullmatch(T.key(word)) and T.numbering_only(num) and is_numbox(word + " " + num))


# ─────────────────────── the block ───────────────────────

class Block:
    __slots__ = ("i", "units", "unit", "lines", "text", "spaced", "key", "kind", "toc", "page", "frame",
                 "bbox", "where", "container", "caption", "font", "size", "bold", "style", "outline",
                 "sch", "num", "core", "numbox", "rev", "cuts", "cells", "lead", "tail", "head", "feats",
                 "gap_above", "gap_below")

    def __init__(self, units, numbox=0, rev=False):
        # units in reading order of the text: the number box first — `numbox` units of it ('PART' |
        # 'Ⅰ'), 0 without one (rev: it stood after the title)
        self.units = list(units)
        self.numbox, self.rev = int(numbox), rev
        self.unit = self.units[self.numbox] if 0 < self.numbox < len(self.units) else self.units[0]   # the title unit
        u = self.unit
        self.lines = [x.line for x in self.units if getattr(x, "line", None) is not None]
        self.spaced = " ".join(x.spaced for x in self.units if x.spaced)
        self.text = self.spaced
        self.key = "".join(x.key for x in self.units)
        self.kind = u.kind
        self.toc = any(x.toc for x in self.units)
        self.page = u.page
        self.frame = getattr(u.line, "frame", 0) if getattr(u, "line", None) is not None else None
        self.where, self.container, self.caption = u.where, u.container, u.caption
        self.font, self.size, self.bold = u.font, u.size, u.bold
        self.style, self.outline = u.style, u.outline
        self.sch, self.num, self.core = T.scheme(self.text)
        if numbox:
            # the number from its box, the title from the rest ('01' | '○○의 이해': a
            # TOC may list the title without the number)
            nb = " ".join(x.text for x in self.units[:self.numbox])
            s = T.scheme(nb)
            self.sch, self.num = (s[0], s[1]) if s[0] else ("label", T.key(nb))
            self.core = "".join(x.key for x in self.units[self.numbox:])
        self.bbox = None
        self.cuts = {}
        self.cells = ()         # PDF: key offsets of cell borders inside the block's one line
        self.lead = ""
        self.tail = None
        self.head, self.feats = 0.0, {}
        self.gap_above = self.gap_below = None

    def __repr__(self):
        return f"<Block {self.i} p{self.page} {len(self.units)}u {self.text[:40]!r}>"

    def starts(self, key: str):
        """How key opens this block: 'whole', 'title' (the block without its number box), or
        the kind of the cut it ends at ('line', 'cell', 'field', 'article', 'note'); None."""
        if key == self.key:
            return "whole"
        n = len(key)
        if n < len(self.key) and self.key.startswith(key) and n in self.cuts:
            return self.cuts[n]
        if self.numbox and key == self.core:
            return "title"
        return None


class Blocks:
    """doc.blocks + the unit → blocks map, built once per document."""

    def __init__(self, doc):
        self.doc = doc
        if doc.fmt == "pdf":
            for u in doc.units:
                if u.key and u.size is None:
                    u.size, u.bold, u.font = u.line.size, u.line.bold, _face(u.line.font)
        self.body_size = _body_size(doc)
        self.blocks = _pdf_blocks(doc, self.body_size) if doc.fmt == "pdf" else _hwp_blocks(doc, self.body_size)
        self.of = collections.defaultdict(list)
        for k, b in enumerate(self.blocks):
            b.i = k
            for u in b.units:
                if not self.of[u.i] or self.of[u.i][-1] is not b:
                    self.of[u.i].append(b)
            _cuts(b)
            _tail(b)
        _headness(self.blocks, self.body_size, doc.fmt)

    def __iter__(self):
        return iter(self.blocks)

    def __len__(self):
        return len(self.blocks)


def build(doc) -> Blocks:
    return Blocks(doc)


def _body_size(doc):
    """The size most body characters are set in."""
    w = collections.Counter()
    for u in doc.units:
        if u.kind == "body" and u.size:
            w[round(u.size * 2) / 2] += len(u.key)
    return w.most_common(1)[0][0] if w else None


def _display(size, body):
    return bool(size and body and size >= body + 1.5)


def _rev(blocks, body, near):
    """A number box left alone (the block after it has a number of its own, or there is none)
    belongs to the display title just before it: some 간지 print the number under the title."""
    out = []
    for b in blocks:
        if (len(b.units) == 1 and b.kind == "body" and is_numbox(b.text) and out and not out[-1].numbox
                and not (len(out[-1].units) == 1 and word_and_number(out[-1].text, b.text))
                and out[-1].kind == "body" and not out[-1].sch and not is_numbox(out[-1].text)
                and len(out[-1].key) <= 40 and near(out[-1], b)
                and not re.search(r"\t\s*\d{1,4}\s*$", b.units[0].raw or "")):       # '부록<tab>63': a TOC line
            prev = out.pop()
            nb = Block(b.units + prev.units, numbox=1, rev=True)        # title unit: prev's first
            nb.kind = prev.kind
            out.append(nb)
            continue
        out.append(b)
    return out


# ─────────────────────── HWP / HWPX ───────────────────────

def _cell(where):
    """(table, row) of the innermost table cell, or None."""
    m = list(_CELL.finditer(where or ""))
    return (where[:m[-1].start()] + m[-1].group(1), m[-1].group(2)) if m else None


def _hwp_blocks(doc, body):
    units = [u for u in doc.units if u.key]
    out, k = [], 0
    while k < len(units):
        u = units[k]
        k += 1
        cur, numbox = [u], 0
        if (u.kind == "body" and k + 1 < len(units) and units[k].kind == "body" and units[k].i - u.i <= 2
                and word_and_number(u.text, units[k].text) and _cell(u.where) is None and _cell(units[k].where) is None):
            cur.append(units[k])        # 'PART' | 'Ⅰ': one number box of two
            k += 1
        if u.kind == "body" and is_numbox(" ".join(x.text for x in cur)) and k < len(units):
            nxt = units[k]
            same_row = _cell(u.where) is None or _cell(u.where) == _cell(nxt.where)
            # the number box and its title: the next paragraph, in its own cell or box too —
            # but in a table only the next cell of the same row (a number column is not a title)
            if nxt.kind == "body" and not is_numbox(nxt.text) and not numbered(nxt.text) and same_row \
                    and nxt.i - u.i <= 3:
                cur.append(nxt)
                k += 1
                numbox = len(cur) - 1
        more = _hwp_more(units, k, cur[-1], body)
        cur += more
        k += len(more)
        out.append(Block(cur, numbox=numbox))

    def near(prev, b):
        u, p = b.units[0], prev.units[-1]
        return u.i - p.i <= 2 and _cell(u.where) is None and (_display(u.size, body) or _display(p.size, body))
    return _rev(out, body, near)


def _hwp_more(units, k, last, body):
    """Display paragraphs broken by hand that go on from `last` (one title over several
    paragraphs of one box: '전략과제 2' / '스크랩고도화를' / '위한' …) — never a TOC line."""
    import toc_doc
    more = []
    while k < len(units):
        u = units[k]
        if (u.kind == last.kind == "body" and u.container == last.container and u.i == last.i + 1
                and aside(last.text, u.text) and (not u.size or not last.size or u.size <= last.size + 0.5)):
            more.append(u)          # the bracketed aside ends the title
            break
        if not (u.kind == last.kind == "body" and u.container == last.container and u.i == last.i + 1
                and _display(u.size, body) and _display(last.size, body) and u.bold == last.bold
                and (not u.font or not last.font or u.font == last.font)
                and abs(u.size - last.size) <= 0.5 and len(u.key) <= 40 and len(last.key) <= 40
                and not numbered(u.text) and not _BULLET.match(u.text) and not is_numbox(u.text)
                and not _ends(last.text) and not T.is_toc_title(last.text)
                and not toc_doc.entry_split(last.raw or "") and not toc_doc.entry_split(u.raw or "")):
            break
        more.append(u)
        last = u
        k += 1
    return more


# ─────────────────────── PDF ───────────────────────

def _face(font):
    """A PDF font name without its subset tag ('ABCDEF+HYGothic-Medium')."""
    return re.sub(r"^[A-Z]{6}\+", "", font or "")


def _segments(u):
    """A PDF line cut into its cells → [Unit] (the line's own unit when it has none). A cell
    is a copy of the unit with its own Line (toc_doc._cut_line), same page and index."""
    import toc_doc
    ln = u.line
    xs = ln.xs
    vis = [k for k, x in enumerate(xs) if not x[0].isspace()]
    if len(vis) < 4 or not ln.size:
        return [u]
    em = ln.size
    gaps = [(xs[b][1] - xs[a][2], b, n + 1) for n, (a, b) in enumerate(zip(vis, vis[1:]))]
    for g, b, left in gaps:
        others = [o for o, c, _ in gaps if c != b and o > 0.05 * em]
        if not (g >= 1.5 * em or (others and g >= 1.0 * em and g >= 1.8 * max(others))):
            continue
        if others and g <= 2 * sorted(others)[len(others) // 2]:
            continue                    # every gap alike: a letter-spaced title
        rest = "".join(x[0] for x in xs[b:]).strip()
        if left < 2 or len(vis) - left < 2 or re.fullmatch(rf"[\s{_LEADER}]*{PTOK}(?:\s*(?:쪽|페이지))?", rest, re.I):
            continue                    # a TOC line's leader and page belong to its title
        head, tail = toc_doc._cut_line(ln, b)
        out = []
        for part in (head, tail):
            v = copy.copy(u)
            v.line = part
            v.raw = part.text
            v.set_text(part.text)
            v.note = part.note
            out.append(v)
        return out[:1] + _segments(out[1])
    return [u]


def _pdf_blocks(doc, body):
    import toc_doc
    by_page = collections.defaultdict(list)
    for u in doc.units:
        if u.key:
            by_page[u.page].append(u)
    out = []
    for pi in sorted(by_page):
        p = doc.pages[pi]
        origin, segs = {}, []
        for u in by_page[pi]:
            for s in _segments(u):
                if s.key:
                    origin[id(s)] = u
                    segs.append(s)
        box = {id(s): toc_doc.read_box(p, s.line) for s in segs}
        kind = {id(s): _kind(s, p, body) for s in segs}
        pitch = _pitches(segs, box)
        rules = {fr: _hrules(p, fr) for fr in {s.line.frame for s in segs}}
        page = []
        for s in segs:
            for X in reversed(page[-12:]):
                if _joins(X, s, box, pitch, segs, body, kind, rules):
                    X.append(s)
                    break
            else:
                page.append([s])
        page = _beside(page, box, kind)
        page = _items(page, box, pitch, kind, rules)
        page = _whole_lines(page, origin, box, kind, p, body)
        for X in page:
            b = Block(X, numbox=_numbox_len(X))
            b.kind = kind[id(b.unit)]
            b.cells = getattr(X, "cells", ())
            out.append(b)
        for b in out[len(out) - len(page):]:
            bs = [box[id(s)] for s in b.units]
            b.bbox = (min(x[0] for x in bs), min(x[1] for x in bs), max(x[2] for x in bs), max(x[3] for x in bs))

    def near(prev, b):
        lu, lp = b.units[0].line, prev.units[-1].line
        if b.page != prev.page or lu.frame != lp.frame:
            return False
        em = max(lu.size, lp.size)
        return 0 < lp.y0 - lu.y0 <= 3 * em and (_display(lu.size, body) or _display(lp.size, body))
    out = _rev(out, body, near)
    for b in out:
        if b.bbox is None:
            xs = [toc_doc.read_box(doc.pages[b.page], ln) for ln in b.lines]
            b.bbox = (min(x[0] for x in xs), min(x[1] for x in xs), max(x[2] for x in xs), max(x[3] for x in xs))
    _gaps(out)
    return out


def _beside(page, box, kind):
    """A number box in the middle beside a title of two lines or more ('24-04' ⁞ '○○ 기능을 갖춘 … 시스템' / '개발'):
    level with neither line, so _joins leaves it alone. One block, the number first."""
    out = []
    for X in page:
        a = out[-1] if out else None
        if a is not None and len(a) == 1 and len(X) > 1 and is_numbox(a[0].text) and re.search(r"\d|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]", a[0].text) \
                and a[0].line.frame == X[0].line.frame and kind[id(a[0])] == kind[id(X[0])] == "body" \
                and not is_numbox(X[0].text) and not numbered(X[0].text):
            A, Bs, em = box[id(a[0])], [box[id(s)] for s in X], X[0].line.size
            top, foot = max(b[3] for b in Bs), min(b[1] for b in Bs)
            if 0 <= min(b[0] for b in Bs) - A[2] <= 12 * em and abs((A[1] + A[3]) / 2 - (top + foot) / 2) <= 0.5 * em \
                    and a[0].line.size >= 0.8 * em:
                out[-1] = a + X
                continue
        out.append(X)
    return out


def _numbox_len(X):
    """How many of the block's first cells are its number box (0, 1, or 2: 'PART' | 'Ⅰ')."""
    if len(X) > 2 and word_and_number(X[0].text, X[1].text) and not is_numbox(X[2].text):
        return 2
    return 1 if len(X) > 1 and is_numbox(X[0].text) and not is_numbox(X[1].text) else 0


class _Line(list):
    """A block of one whole line whose cells joined nothing (`cells`: the borders)."""
    cells = ()


def _whole_lines(page, origin, box, kind, p, body):
    """A line cut into cells none of which joined a cell above or below is one line again — a
    title spread over the width ('1. 결산      현황'), a table row read across — with its cell
    borders kept as places a heading that opens it can end."""
    import toc_doc
    out, k = [], 0
    while k < len(page):
        X = page[k]
        u = origin[id(X[0])] if len(X) == 1 else None
        if u is not None and X[0] is not u:
            j = k
            while j < len(page) and len(page[j]) == 1 and origin[id(page[j][0])] is u:
                j += 1
            run = [page[m][0] for m in range(k, j)]
            if len(run) > 1 and "".join(s.key for s in run) == u.key:
                L = _Line([u])
                acc, cells = 0, []
                for s in run[:-1]:
                    acc += len(s.key)
                    cells.append(acc)
                L.cells = tuple(cells)
                box[id(u)] = toc_doc.read_box(p, u.line)
                kind[id(u)] = _kind(u, p, body)
                out.append(L)
                k = j
                continue
        out.append(X)
        k += 1
    return out


class _Box:
    __slots__ = ("x0", "y0", "x1", "y1", "frame")

    def __init__(self, x0, y0, x1, y1):
        self.x0, self.y0, self.x1, self.y1, self.frame = x0, y0, x1, y1, 0


def _hrules(p, frame):
    """The page's horizontal rules (x0, y, x1) in the reading space of lines of that frame."""
    import toc_doc
    out = []
    for x0, y, x1 in p.get("rules", ()):
        if frame:
            bx = toc_doc._to_frame(frame, (x0, y, x1, y), p.get("cw", p["w"]), p.get("ch", p["h"]))
        else:
            bx = toc_doc.view_box(p, _Box(x0, y, x1, y))
        if bx[2] - bx[0] >= 8 and bx[3] - bx[1] <= 2.5:
            out.append((bx[0], (bx[1] + bx[3]) / 2, bx[2]))
    return out


def _ruled(A, B, rules, em):
    """A rule runs between box A and box B below it (a table border, a box edge) — not A's
    own underline (just under it, no wider than it)."""
    for x0, y, x1 in rules:
        if B[3] - 0.5 <= y <= A[1] + 0.5 and x0 < min(A[2], B[2]) and x1 > max(A[0], B[0]):
            if abs(y - A[1]) <= 0.25 * em and x0 >= A[0] - em and x1 <= A[2] + em:
                continue
            return True
    return False


def _kind(s, p, body):
    """A running head or foot is repeated text in the top or bottom margin, or small print: a
    line the reader found repeated at one place but set bigger than the text in the page's body
    ('전략과제 #' at 50 pt mid-page on every 간지, '제#장') is a heading part."""
    import toc_doc
    if s.kind != "running":
        return s.kind
    _, y0, _, y1 = toc_doc.view_box(p, s.line)
    band = y1 > 0.88 * p["h"] or y0 < 0.12 * p["h"]
    return "running" if band or not body or s.line.size <= body + 0.25 else "body"


def _pitches(segs, box):
    """size → the page's line pitch at that size (the baseline drop from a line to the next
    one below it in its column), measured on this page; the page's median pitch / size ratio
    stands in for sizes not measured."""
    drops = collections.defaultdict(list)
    ratios = []
    for k, a in enumerate(segs):
        la = a.line
        if not la.size:
            continue
        A = box[id(a)]
        for b in segs[k + 1:k + 6]:
            lb = b.line
            if la.frame != lb.frame or abs(la.size - lb.size) > 0.5:
                continue
            B = box[id(b)]
            d = A[1] - B[1]
            if 0.9 * la.size < d < 3.0 * la.size and min(A[2], B[2]) - max(A[0], B[0]) > 0:
                drops[round(la.size * 2) / 2].append(d)
                ratios.append(d / la.size)
                break
    med = {s: sorted(v)[len(v) // 2] for s, v in drops.items() if len(v) >= 2}
    ratio = sorted(ratios)[len(ratios) // 2] if ratios else 1.7

    def pitch(size):
        # a paragraph's lines are never set wider apart than twice their size; a page of tables
        # measures its row height instead (9 pt text, 21.5 pt rows — a 직무 report, measured)
        return min(med.get(round(size * 2) / 2) or ratio * size, 2.0 * size)
    return pitch


def _first_word(ln):
    """Width of the line's first word (up to its first space)."""
    xs = ln.xs
    k0 = next((k for k, x in enumerate(xs) if not x[0].isspace()), None)
    if k0 is None:
        return 0
    k1 = k0
    while k1 + 1 < len(xs) and not xs[k1 + 1][0].isspace():
        k1 += 1
    return xs[k1][2] - xs[k0][1]


def _title_x(ln):
    """Where the text after the line's heading number starts (x in the line's own space)."""
    n = len(T.key(ln.text)) - len(T.key(T.after_numbering(ln.text)))
    vis = [x for x in ln.xs if not x[0].isspace()]
    return vis[n][1] if 0 < n < len(vis) else ln.x0


def _right_edge(a, b, box, segs, pitch):
    """The right edge of the column a and b stand in: the furthest right end of the other cells
    near them that start where a starts (the same box) — None when there are none (a line
    alone in its box: whether it wrapped cannot be seen from its width)."""
    A = box[id(a)]
    em = a.line.size
    far = 15 * pitch(em)
    r = None
    for s in segs:
        if s is a or s is b or s.line.frame != a.line.frame:
            continue
        X = box[id(s)]
        if abs(X[0] - A[0]) <= 1.0 * em and abs(X[1] - A[1]) <= far:
            r = X[2] if r is None else max(r, X[2])
    return r


def _joins(X, b, box, pitch, segs, body, kind, rules):
    """Does cell b go on the block X (cells so far) — see the module doc."""
    import toc_doc
    a = X[-1]
    la, lb = a.line, b.line
    if la.frame != lb.frame or kind[id(a)] != kind[id(b)] or kind[id(a)] not in ("body", "running"):
        return False
    A, B = box[id(a)], box[id(b)]
    em = max(la.size, lb.size)
    drop = A[1] - B[1]
    h = min(A[3] - A[1], B[3] - B[1])
    beside = abs((A[1] + A[3]) / 2 - (B[1] + B[3]) / 2) < 0.5 * h
    if beside and abs(A[1] - B[1]) <= 0.3 * min(la.size, lb.size) and -0.2 * em <= B[0] - A[2] <= 0.8 * min(la.size, lb.size):
        return True                 # one line the reader split where its size changes ('… 감면 배' | '제(… 신설)')
    centred = abs((A[0] + A[2]) / 2 - (B[0] + B[2]) / 2) <= 1.0 * em
    if len(X) == 1 and word_and_number(a.text, b.text):
        # 'PART' and a big 'Ⅰ' under or beside it: one number box
        return (beside and 0 <= B[0] - A[2] <= 3 * em) or (0 < drop <= 3 * em and (centred or abs(B[0] - A[0]) <= em))
    if (len(X) == 1 and is_numbox(a.text)) or (len(X) == 2 and word_and_number(X[0].text, a.text)):
        # a number box and its title: beside it on its line, or below it in its column
        if is_numbox(b.text) or numbered(b.text):
            return False
        below = 0 < drop <= 3 * em and (A[0] - 3 * em <= B[0] <= A[2] + 6 * em or centred)
        return (beside and 0 <= B[0] - A[2] <= 12 * em) or below
    text = " ".join(x.text for x in X)
    if (_closes(text, b.text) and lb.size <= la.size + 0.5 and 0.6 * lb.size <= drop <= 1.5 * pitch(la.size)
            and A[0] - 0.6 * em <= B[0] <= max(A[0] + 3 * em, _title_x(la) + 1.0 * em)
            and not _ruled(A, B, rules.get(la.frame, ()), em)):
        return True                 # the bracket opened above closes here (often set smaller)
    if (aside(a.text, b.text) and lb.size <= la.size + 0.5 and 0.6 * lb.size <= drop <= 1.5 * pitch(em)
            and (centred or abs(B[0] - A[0]) <= 0.6 * em) and not _ruled(A, B, rules.get(la.frame, ()), em)):
        return True                 # a bracketed aside under a title, often smaller
    if abs(la.size - lb.size) > 0.5 or la.bold != lb.bold or _font_differs(la, lb):
        return False
    if not (0.6 * em <= drop <= 1.5 * pitch(la.size)):
        return False
    if _ruled(A, B, rules.get(la.frame, ()), em):
        return False
    if B[0] >= A[2] or B[2] <= A[0]:
        return False
    if numbered(b.text) or _BULLET.match(b.text) or is_numbox(b.text):
        return False
    if SENTENCE_END.search(a.text) or toc_doc.toc_split(la):
        return False
    edge = _right_edge(a, b, box, segs, pitch)
    full = edge is not None and A[2] + _first_word(lb) > edge - 0.3 * em
    if SOFT_END.search(a.text) and not full:
        return False
    # left, or a hanging indent (내어쓰기 — a fixed width, up to past a wide number: '41-3. ')
    hang = A[0] - 0.6 * em <= B[0] <= max(A[0] + 3 * em, _title_x(la) + 1.0 * em)
    indent = full and A[0] - 3 * em <= B[0] < A[0]          # a paragraph's first line set in
    right = abs(A[2] - B[2]) <= 0.6 * em
    if not (hang or indent or centred or right):
        return False
    display = _display(la.size, body)
    # centred text is one box (a title, a caption under a picture): its next line, centred on
    # the same axis and no wider, is the wrapped rest — its column edge cannot be seen
    centred_wrap = centred and B[2] - B[0] <= A[2] - A[0] + 0.5 * em and not _ends(b.text)
    return full or display or centred_wrap or _unclosed(text) or bool(_GOES_ON.search(a.text))


def _under(a, b, box, pitch, kind, rules):
    """b stands right under a as the next line of one box would: same frame, kind and look,
    less than a blank line below, no rule between, left-aligned or hanging, no number or bullet
    of its own, not under a TOC line."""
    import toc_doc
    la, lb = a.line, b.line
    if la.frame != lb.frame or kind[id(a)] != kind[id(b)] or kind[id(a)] not in ("body", "running"):
        return False
    if toc_doc.toc_split(la):
        return False
    if abs(la.size - lb.size) > 0.5 or la.bold != lb.bold or _font_differs(la, lb):
        return False
    A, B = box[id(a)], box[id(b)]
    em = max(la.size, lb.size)
    if not (0.6 * em <= A[1] - B[1] <= 1.5 * pitch(la.size)) or _ruled(A, B, rules.get(la.frame, ()), em):
        return False
    if not (A[0] - 0.6 * em <= B[0] <= max(A[0] + 3 * em, _title_x(la) + 1.0 * em)):
        return False
    return not (numbered(b.text) or _BULLET.match(b.text) or is_numbox(b.text))


def _ends(text):
    """A sentence with its full stop. (Without one, '… 책임', '… 선임', '… 포함' are nouns as often
    as 개조식 endings — measured; those count only under a PDF line short of its column's edge.)"""
    return bool(SENTENCE_END.search(text))


def _items(page, box, pitch, kind, rules):
    """The rest of a numbered item: a block of one or two lines right under a numbered line,
    ending in no sentence ('8. (○○진흥원)' / '○○ 해외진출 성과관리 부실' in one table
    cell). A paragraph under a heading set like the text is not ('113.1 일반 사항' / '안전을 위한
    보호의 …' over several lines, or one sentence); a caption goes on only where it wraps."""
    k = 0
    while k < len(page):
        X = page[k]
        sch0 = T.scheme(X[0].text)[0]
        if len(X) <= 2 and (sch0 or is_numbox(X[0].text)) and sch0 not in ("표", "그림") and not _ends(X[-1].text):
            for j in range(k + 1, min(k + 8, len(page))):
                Y = page[j]
                if len(Y) <= 2 and not _ends(Y[-1].text) and _under(X[-1], Y[0], box, pitch, kind, rules):
                    X.extend(Y)
                    del page[j]
                    break
        k += 1
    return page


def _font_differs(la, lb):
    """Two lines set in other Hangul fonts (a heading font over the text font). Lines without
    Hangul say nothing."""
    fa, fb = _face(getattr(la, "hfont", "")), _face(getattr(lb, "hfont", ""))
    return bool(fa and fb and fa != fb)


def _gaps(blocks):
    """PDF: the blank space above and below each block (in ems), to the nearest block of the
    page above / below it in its column."""
    by_page = collections.defaultdict(list)
    for b in blocks:
        by_page[b.page].append(b)
    for bs in by_page.values():
        for b in bs:
            x0, y0, x1, y1 = b.bbox
            above = [o.bbox[1] - y1 for o in bs if o is not b and o.frame == b.frame and o.bbox[1] >= y1 - 1
                     and min(o.bbox[2], x1) - max(o.bbox[0], x0) > 0]
            below = [y0 - o.bbox[3] for o in bs if o is not b and o.frame == b.frame and o.bbox[3] <= y0 + 1
                     and min(o.bbox[2], x1) - max(o.bbox[0], x0) > 0]
            em = b.size or 10
            b.gap_above = min(above) / em if above else None
            b.gap_below = min(below) / em if below else None


# ─────────────────────── cuts, tail, heading look ───────────────────────

def _key_len(s):
    return len(T.key(s))


def _same_line(a, b):
    la, lb = getattr(a, "line", None), getattr(b, "line", None)
    return (la is not None and lb is not None and la.frame == lb.frame
            and abs(la.y0 - lb.y0) <= 0.3 * min(la.size or 10, lb.size or 10))


def _cuts(b):
    """Places inside the block where a heading that opens it could end."""
    cuts = {}
    off = 0
    for c in b.cells:
        cuts[c] = "cell"
    for n, u in enumerate(b.units):
        if n and off and not _same_line(b.units[n - 1], u):
            cuts.setdefault(off, "line")
        if getattr(u, "line", None) is None:
            # a line break inside an HWP paragraph
            acc = 0
            for part in T.visible(u.raw or "").split("\n")[:-1]:
                acc += _key_len(part)
                if acc and acc < len(u.key):
                    cuts.setdefault(off + acc, "line")
        off += len(u.key)
    head = b.unit
    lead_off = sum(len(x.key) for x in b.units[:b.units.index(head)])
    m = FIELD_LEAD.match(head.raw or "")
    if m and T.key(m.group(1)) and T.key(m.group(2)):
        b.lead = T.spaced(m.group(1))
        cuts[lead_off + _key_len(m.group(1))] = "field"
    vis = T.visible(" ".join(x.raw or "" for x in b.units))
    m = AMEND_TAIL.search(vis)
    if m and m.start() > 0 and T.key(vis[:m.start()]):
        cuts[_key_len(vis[:m.start()])] = "note"
        b.lead = b.lead or T.spaced(vis[:m.start()])
    if _ARTICLE.match(b.text):
        depth = 0
        for k, ch in enumerate(b.text):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    cuts.setdefault(_key_len(b.text[:k + 1]), "article")
                    break
    b.cuts = {k: v for k, v in sorted(cuts.items()) if 0 < k < len(b.key)}


def _tail(b):
    """(title, page token) when the block ends like a TOC line: a leader or a tab, then a page."""
    import toc_doc
    if b.lines:
        sp = toc_doc.toc_split(b.lines[-1])
    else:
        sp = toc_doc.entry_split(b.units[-1].raw or "")
    if sp:
        head = " ".join(x.spaced for x in b.units[:-1])
        b.tail = ((head + " " + sp[0]).strip(), sp[1])


def _headness(blocks, body, fmt):
    """How much each block looks like a heading, 0–1, from what a reader sees — short, no
    sentence end, set bigger or bolder than the text, numbered, standing apart. One formula
    for every book (weights to be set on the tuning sets in the alignment step, never per book)."""
    for b in blocks:
        L = len(b.key)
        f = {}
        f["short"] = 1.0 if L <= 30 else max(0.0, (80 - L) / 50)
        f["noend"] = 0.0 if SENTENCE_END.search(b.text) or b.text.rstrip().endswith((",", "，")) else 1.0
        big = 0.0
        if b.size and body:
            big = min(1.0, max(0.0, (b.size - body) / 2.0))
        if b.bold:
            big = max(big, 0.6)
        f["big"] = big
        f["num"] = 1.0 if (b.sch and b.sch != "번호") or b.numbox else 0.0
        if fmt == "pdf":
            alone = sum(1 for g in (b.gap_above, b.gap_below) if g is None or g > 0.9) / 2
            f["alone"] = alone if len(b.units) <= 3 else 0.0
        else:
            f["alone"] = 1.0 if b.outline or _HEADING_STYLE.search(b.style or "") else 0.0
        b.feats = f
        b.head = round(0.25 * f["short"] + 0.2 * f["noend"] + 0.2 * f["big"] + 0.2 * f["num"] + 0.15 * f["alone"], 3)
