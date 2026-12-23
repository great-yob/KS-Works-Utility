"""목차 검토 — TOCs found by checking them.

A TOC is a list of titles with the pages they stand on, and a reader knows one by going to
those pages. So, with no layout thresholds of its own:
  * every block that ends — or starts — with a page reference is a candidate entry. Page
    references: a number, a Roman number, 'P.7', 'p. 3', '/ 17', '- 7 -'; before it any run
    of repeated punctuation (a leader of any character), a tab, a wide gap, one dot, or a
    plain space (weak: only what checks counts);
  * candidates close together are a region (lines between them allowed: an author, a speaker,
    a notice number, a wrapped title's first line, a part heading without a page);
  * a region is a TOC when its entries are found again as headings in the body — at the
    printed page they name (PDF, ± 2 pages), in their order (HWP: only 한글 knows its pages):
    half of the region or three entries, two under a TOC title;
  * a line between entries goes where it checks best: the first line of the next entry, a
    heading of its own (kept as a page-less entry of the region), or an attachment of the
    entry before (an author — not compared);
  * a region whose titles check but whose numbers point at the wrong pages throughout is a
    list by another number (paragraph numbers of a 기준서): its pages are not judged;
  * a region that repeats one found before (a 간지's list of its chapter) is a listing.

`find(doc, blocks)` → [Section]; `apply(doc, sections)` puts the TOC sections' entries in
`doc.entries` and marks the TOC units; `attach(doc)` does both.
"""

import bisect
import collections
import difflib
import re

import toc_text as T

# ─────────────────────── page references ───────────────────────

_LEAD = "·.…‥․∙•ㆍ⋅⦁◦∘_\\-･・‧⋯─—–~"
_PT = r"(?:\d{1,4}|[ivxlcdm]{1,7}|[IVXLC]{1,7}|[ⅰ-ⅻⅠ-Ⅻ])"
_PAGE = rf"(?:[Pp]\s*\.?\s*{_PT}|/\s*{_PT}|[-–]\s*{_PT}\s*[-–]|\d{{1,4}}\s*(?:쪽|페이지)|{_PT}|별첨|별책|부록)"
_TAIL = re.compile(rf"^(?P<title>.*?\S)(?P<sep>[ \t]*(?:[{_LEAD}][ \t]*){{2,}}|[ \t]*\t[ \t{_LEAD}]*"
                   rf"|[ \t]*[·∙•ㆍ･・][ \t]+|[ \t]+[·∙•ㆍ･・…⋯][ \t]*|[ \t]+)(?P<page>{_PAGE})[ \t]*$", re.S)
_HEAD = re.compile(rf"^[ \t]*(?P<page>\d{{1,3}})(?P<sep>\t+[ \t]*|[ \t]+)(?P<title>\S.*?)\s*$", re.S)
# the page first, then leaders ('01 ··········· 제목')
_HEAD_LEAD = re.compile(rf"^\s*(?P<page>\d{{1,3}})\s*(?:[{_LEAD}]\s*){{4,}}(?P<title>[^\s{_LEAD}].*?)\s*$", re.S)
_BULLET = re.compile(r"\s*[•●○◦∙▪■□▶※◆◇]\s*\S")
_ODD_SPACE = re.compile(r"[\u00a0\u2000-\u200b\u3000]")
_TRAIL_LEAD = re.compile(rf"[\s{_LEAD}]+$")
# a line of its own under its title: only leaders and the page ('…………… 3쪽')
_PAGE_LINE = re.compile(rf"^\s*(?:[{_LEAD}]\s*){{3,}}(?P<page>{_PAGE})\s*$")
_PAGE_WORD = re.compile(r"\s*(?:쪽|페이지)$")
STRONG = {"leader", "tab", "gap", "col"}
# what only a TOC line has before its page: a tab, or a row of dots (a table's empty cells are '- - -')
_ROW_OF_DOTS = re.compile(r"\t|(?:[·.․∙•ㆍ⋅･・‧]\s*){5}|(?:[…‥⋯]\s*){2}")


def page_token(tok: str) -> str:
    """'P.7' / 'p. 3' / '/ 17' / '- 7 -' / '7쪽' → '7' (as the printed page reads)."""
    t = re.sub(r"^[Pp]\s*\.?\s*|^/\s*|^[-–]\s*|\s*[-–]$", "", _PAGE_WORD.sub("", tok.strip()))
    return t.strip()


# a title that is a label and its number ('부록 2', '과제 1', 'Chapter 3'), or ends with a year
_LABEL_TITLE = (r"[\[<〈【(（]?\s*(?:[가-힣]{1,4}|[A-Za-z]{1,4}|Chapter|CHAPTER|Section|SECTION|Lesson|Module)"
                r"\s*\d{1,2}\s*[\]>〉】)）]?|.*\b(?:19|20)\d\d")


_WORD_ONLY = re.compile(r"\W*(?:chapter|part|section|session|step|lesson|module|unit|vol(?:ume)?|no)\W*", re.I)


def split_end(text: str):
    """(title, page token, separator kind) when text ends with a page reference; else None."""
    m = _TAIL.match(_ODD_SPACE.sub(" ", text))
    if not m:
        return None
    title = _TRAIL_LEAD.sub("", m.group("title")).strip()
    sep = m.group("sep")
    if not _titled(title, bool(_ROW_OF_DOTS.search(sep))) or title[-1] in "☎☏📞":
        return None                     # ('담당 : ○○○ ☎ 1234': an extension, no page)
    if "\t" in sep:
        kind = "tab"
    elif sum(sep.count(c) for c in _LEAD) >= 2:
        kind = "leader"
    elif any(c in sep for c in "·∙•ㆍ･・…⋯"):
        kind = "dot"
    else:
        kind = "space"
    tok = page_token(m.group("page"))
    if re.fullmatch(r"0+", tok):
        return None                     # a form's blank TOC ('Ⅰ. 연구개발 개요 …… 0'): no page
    if kind == "space" and _WORD_ONLY.fullmatch(title):
        return None                     # 'Chapter 3' in a box beside a title: its number, no page
    if kind == "space" and re.fullmatch(r"[ivxlcdmIVXLC]{1,7}", tok) and not re.fullmatch(r"[ivxIVX]{1,4}", tok):
        return None                     # a word's last letters, not a Roman page
    return title, tok, kind


_YEAR = re.compile(r"\W*(?:19|20)\d\d\s*(?:년도?|학년도)?\W*")
_FIGURE = re.compile(r"(?:^|(?<=\s))[-△▲∆]?\d{1,3}(?:,\d{3})+(?=\s|$)")


def _titled(title: str, dots=False) -> bool:
    """Text that can be a title: letters, and no figure at its end ('관내여비 432 … 50' is a
    table's row: figures, not a title and a page) unless a label's number ('부록 2') or a year, or
    the page stands behind a row of dots or a tab ('우수사례 발표 1 ········ 81', '모듈(안) 1, 2, 3<tab>9')."""
    if not re.search(r"[가-힣A-Za-z]", title) or len(T.key(title)) < 2:
        return False
    if _YEAR.fullmatch(title):
        return False                    # a table's years ('2023년 | 33')
    if len(_FIGURE.findall(title)) >= 2:
        return False                    # '5,041 4,002 2,534 무형자산 … 103': a table's row
    return dots or not re.search(r"(?:^|\s)[\d,.]*\d[\d,.]*$", title) or bool(re.fullmatch(_LABEL_TITLE, title))


def split_head(text: str):
    """(title, page token, 'first') for a line that opens with its page ('01<tab>제목')."""
    m = _HEAD_LEAD.match(text)
    if m and _titled(m.group("title")):
        return m.group("title").strip(), m.group("page"), "first"
    m = _HEAD.match(text)
    if not m or not re.search(r"[가-힣A-Za-z]", m.group("title")) or "\t" not in m.group("sep"):
        return None
    return m.group("title").strip(), m.group("page"), "first"


def _gap_before_page(ln, tok):
    """PDF: the gap (in ems) before the page token at the end of line ln."""
    xs = [x for x in ln.xs if not x[0].isspace()]
    word = _PAGE_WORD.search(ln.text.rstrip())
    n = len(re.sub(r"\s", "", tok)) + (len(word.group().strip()) if word else 0)
    if len(xs) <= n or not ln.size:
        return 0.0
    return (xs[-n][1] - xs[-n - 1][2]) / ln.size


# ─────────────────────── candidates ───────────────────────

class Cand:
    __slots__ = ("units", "title", "ptok", "pv", "sep", "pos", "page", "block", "alts", "x1", "chosen", "score",
                 "match", "page_ok", "prefix", "cell", "row", "whole")

    def __init__(self, units, title, ptok, sep, pos, page, block):
        self.units, self.title, self.ptok, self.sep = list(units), T.spaced(title), ptok, sep
        self.pv = T.page_value(ptok)
        self.pos, self.page, self.block = pos, page, block
        self.alts = []          # other readings of the same line: (title, units)
        self.x1 = None
        self.chosen = self.title
        self.score, self.match, self.page_ok, self.prefix = 0.0, None, None, []
        self.cell = None        # a TOC set as a table: the text of the title column alone (_title_cells)
        self.row = []           # … and the row's other cells
        self.whole = self.title # … and the whole row, once the title is that column (_by_column)

    def __repr__(self):
        return f"<Cand {self.pos} {self.sep} {self.title[:30]!r} … {self.ptok}>"


def _after_gap(ln, title):
    """PDF: the title's text after its last gap of 2 ems or more (None without one)."""
    if not ln.size:
        return None
    xs = [x for x in ln.xs if not x[0].isspace()]
    n = len(re.sub(r"\s", "", title))
    cut = None
    for j in range(1, min(n, len(xs))):
        if (xs[j][1] - xs[j - 1][2]) / ln.size >= 2.0:
            cut = j
    if cut is None:
        return None
    k = -1
    for i, ch in enumerate(title):
        if not ch.isspace():
            k += 1
            if k == cut:
                rest = title[i:].strip()
                return rest if _titled(rest) else None
    return None


def _pdf_cells(reg, units):
    """PDF: a list whose lines all have a gap at one same place, left of the page column, is set in columns: the
    text right of the last such gap is the title column (c.cell), the text left of it the row's other cells (c.row).
    Page by page (a table may sit elsewhere on the next). Rows the blocks have cut already (toc_blocks._segments)
    count along: what their line has left of the title is their row."""
    by_page = collections.defaultdict(list)
    for c in reg:
        ln = c.units[-1].line
        if len(c.units) == 1 and ln is not None and ln.size and c.sep != "first" and c.cell is None:
            xs = [x for x in ln.xs if not x[0].isspace()]
            n = len(re.sub(r"\s", "", c.title))
            if 1 < n < len(xs) and "".join(x[0] for x in xs[:n]) == re.sub(r"\s", "", c.title):
                by_page[c.page].append((c, xs[:n], [(xs[j - 1][2], xs[j][1], j) for j in range(1, n)
                                                    if xs[j][1] - xs[j - 1][2] >= 0.6 * ln.size]))

    def parts_of(xs, cuts, text):
        parts, k = [""] * (len(cuts) - 1), -1
        for ch in text:
            k += not ch.isspace()
            parts[next(p for p in range(len(parts)) if max(k, 0) < cuts[p + 1])] += ch
        return [p.strip() for p in parts]

    whole = {u.i: u for u in units}
    lettered = lambda ps: len(re.findall(r"[가-힣A-Za-z]", "".join(ps))) >= 2
    for page, rows in by_page.items():
        if len(rows) < 3:
            continue
        free = lambda x, r: x < r[1][0][1] or any(a < x < b for a, b, _ in r[2])
        ats = sorted({a + 0.01 for _, _, gaps in rows for a, _, _ in gaps}, reverse=True)
        depth = {x: sum(free(x, r) for r in rows) for x in ats}
        cut = {x: sum(any(a < x < b for a, b, _ in r[2]) for r in rows) for x in ats}
        at = next((x for x in ats if depth[x] >= 0.9 * len(rows) and cut[x] >= 3), None)
        if at is not None:
            # columns are centred: the spot in the same gap that most rows leave free
            same = [x for x in ats if x <= at
                    and 2 * sum(any(a < x and at < b for a, b, _ in r[2]) for r in rows) > cut[at]]
            at = max(same, key=lambda x: (depth[x], x))
        for c, xs, gaps in rows:
            size = c.units[-1].line.size
            wide = [(abs((a + b) / 2 - at), j) for a, b, j in gaps if b - a >= size] if at is not None else []
            j = next((j for a, b, j in gaps if at is not None and a < at < b), None) or \
                (min(wide)[1] if wide and xs[0][1] < at else None)
            if j is not None:
                cuts = [0] + [n for a, b, n in gaps if n == j or n < j and b - a >= size] + [len(xs)]
                *left, cell = parts_of(xs, cuts, c.title)
                if _titled(cell) and lettered(left):
                    c.cell, c.row = cell, [p for p in left if p]
                continue
            u, left = whole.get(c.units[-1].i), []
            if u is not None and u is not c.units[-1]:
                ux = [x for x in u.line.xs if not x[0].isspace()]
                n = sum(x[2] <= xs[0][1] for x in ux)
                if 0 < n < len(ux):
                    cuts = [0] + [k for k in range(1, n) if ux[k][1] - ux[k - 1][2] >= size] + [n, len(ux)]
                    left = parts_of(ux, cuts, u.spaced)[:-1]
            if lettered(left):
                c.cell, c.row = c.title, [p for p in left if p]
    new = [c for rows in by_page.values() for c, _, _ in rows if c.cell]
    if new and not _columns([c.cell for c in new], [c.row for c in new]):
        for c in new:
            c.cell, c.row = None, []


def _columns(titles, rows):
    """Is it a table of a title column and others? The titles are all different, and the other cells' texts come again
    or have no number in them. ('1. 경영 ⁞ 현황', '2. 설비 ⁞ 현황': one spread title. '의결 안건 제1호 ⁞ : …',
    '[그림 3-1] ⁞ …': the entry's own number.)"""
    parts = collections.Counter(T.key(p) for row in rows for p in row if len(re.findall(r"[가-힣A-Za-z]", p)) >= 2)
    plain = sum(n for p, n in parts.items() if n > 1 or not re.search(r"[\dⅠ-ⅻ①-⑳]", p))
    return len({T.key(t) for t in titles}) >= 0.7 * len(titles) and 2 * plain >= sum(parts.values())


_CELL = re.compile(r"(표 \d+) \((\d+)행 (\d+)열\)")
_ANGLE = re.compile(r"^\s*[<〈\[【]\s*\d{1,2}(?:\s*-\s*\d{1,2})*\s*[>〉\]】]\s*\S")


def _under_title(b, prev, text):
    """The entry of a line holding only leaders and the page, its title on the line above: (title units, page
    token, the title's block), else None. prev: the block above."""
    m = _PAGE_LINE.match(text)
    if not m or re.fullmatch(r"0+", page_token(m.group("page"))):
        return None
    if len(b.units) == 1 and (prev is None or prev.page != b.page or prev.units[-1].container != b.units[0].container):
        return None
    own = b.units[:-1] or prev.units
    if not _titled(" ".join(u.spaced for u in own), bool(_ROW_OF_DOTS.search(text))) \
            or split_end(own[-1].text) or _PAGE_LINE.match(own[-1].text):
        return None
    return own, page_token(m.group("page")), b if len(b.units) > 1 else prev


def _pdf_cands(doc, blocks, pos):
    out, prev = [], None
    for b in blocks:
        if b.kind != "body":
            continue
        ln = b.units[-1].line
        above, prev = prev, b
        ut = _under_title(b, above, ln.text)
        if ut:
            own, tok, tb = ut
            c = Cand(own + b.units[-1:], " ".join(u.spaced for u in own), tok, "leader", pos[b.units[-1].i], b.page, tb)
            if len(own) > 1:
                c.alts.append((own[-1].spaced, own[-1:] + b.units[-1:]))
            xs = [x for x in ln.xs if not x[0].isspace()]
            c.x1 = round(xs[-1][2]) if xs else None
            out.append(c)
            continue
        sp = split_end(ln.text)
        how = None
        if sp:
            title, tok, kind = sp
            if kind == "space" and _gap_before_page(ln, tok) >= 2.0:
                kind = "gap"
            own = b.units
            j = max((n for n, u in enumerate(own) if _ANGLE.match(u.spaced)), default=0)
            if j and _ANGLE.match(own[0].spaced):
                own = own[j:]           # '<3> 제도 및 감독' (no page) over '<4-1> …': an entry of its own
            head = " ".join(u.spaced for u in own[:-1])
            if len(_FIGURE.findall(head + " " + title)) >= 2:
                continue
            c = Cand(own, (head + " " + title).strip(), tok, kind, pos[b.units[-1].i], b.page, b)
            if head and not (b.numbox and len(b.units) == b.numbox + 1):
                c.alts.append((title, b.units[-1:]))
            # a column left of the title, set apart by a wide gap: a part label ('1부 ⁞ 1부 시작하기')
            rest = _after_gap(ln, title)
            if rest:
                c.alts.append((rest, b.units[-1:]))
            xs = [x for x in ln.xs if not x[0].isspace()]
            c.x1 = round(xs[-1][2]) if xs else None
            out.append(c)
            continue
        m = _HEAD_LEAD.match(b.units[0].line.text)
        if m and _titled(m.group("title")):
            rest = " ".join([m.group("title")] + [u.spaced for u in b.units[1:]])
            out.append(Cand(b.units, rest, m.group("page"), "first", pos[b.units[-1].i], b.page, b))
            continue
        # page first, set apart by a wide gap ('01   세대를 연결하는 조직소통 전략')
        m = re.match(r"^\s*(\d{1,3})\s+(\S.*)$", b.units[0].line.text)
        if m and re.search(r"[가-힣A-Za-z]", m.group(2)):
            l0 = b.units[0].line
            xs = [x for x in l0.xs if not x[0].isspace()]
            n = len(m.group(1))
            if len(xs) > n and l0.size and (xs[n][1] - xs[n - 1][2]) / l0.size >= 2.0:
                rest = " ".join([m.group(2)] + [u.spaced for u in b.units[1:]])
                out.append(Cand(b.units, rest, m.group(1), "first", pos[b.units[-1].i], b.page, b))
    return out


def _hwp_cands(doc, blocks, pos):
    out, by_unit, prev = [], {}, None
    for b in blocks:
        if b.kind != "body" or not any(u.key for u in b.units):
            continue
        last = b.units[-1]
        raw = T.visible((last.raw or "").replace("\u00ad", ""))
        above, prev = prev, b
        ut = _under_title(b, above, raw)
        if ut:
            own, tok, tb = ut
            c = Cand(own + [last], " ".join(u.spaced for u in own), tok, "leader", pos[last.i], None, tb)
            out.append(c)
            by_unit[last.i] = c
            continue
        sp = split_end(raw) or split_head(raw)
        if not sp:
            continue
        title, tok, kind = sp
        head = " ".join(u.spaced for u in b.units[:-1])
        c = Cand(b.units, (head + " " + title).strip(), tok, kind, pos[last.i], None, b)
        if head and not (b.numbox and len(b.units) == b.numbox + 1):
            c.alts.append((title, [last]))
        out.append(c)
        by_unit[last.i] = c
    # a TOC set as a table: title cells and a last cell holding only the page number, or a
    # cell 'title<tab>page' after cells holding its number
    rows = collections.defaultdict(list)
    for u in doc.units:
        if u.kind != "body" or not u.key or u.caption:
            continue
        cells = list(_CELL.finditer(u.where or ""))
        if cells:
            m = cells[-1]
            rows[(u.sec, u.where[:m.start()] + m.group(1), int(m.group(2)))].append((int(m.group(3)), u))
    blk = {}
    for b in blocks:
        for u in b.units:
            blk.setdefault(u.i, b)
    only_lead = re.compile(rf"[\s{_LEAD}]+")
    tables = collections.defaultdict(list)
    for row in rows.values():
        row.sort(key=lambda cu: (cu[0], cu[1].i))
        cells = [(c, u) for c, u in row if u.key]
        if len(cells) < 2:
            continue
        last_col, last = cells[-1]
        prev = [u for c, u in cells if c < last_col and not only_lead.fullmatch(u.spaced)]
        # a label cell the title cell repeats ('1부' | '1부 시작하기' | 2): once
        prev = [u for n, u in enumerate(prev) if not (n + 1 < len(prev) and prev[n + 1].key.startswith(u.key))]
        # a cell that is a whole entry itself (a 법 | 시행령 TOC: two entries in one row)
        k = max((n for n, u in enumerate(prev) if u.i in by_unit), default=-1)
        prev = prev[k + 1:]
        if last.i in by_unit:
            c = by_unit[last.i]
            if prev and c.block.units[-1] is last and len(c.block.units) == 1:
                c.alts.append((c.title, [last]))
                c.title = T.spaced(" ".join(u.spaced for u in prev) + " " + c.title)
                c.units = prev + [last]
        elif (re.fullmatch(_PAGE, last.spaced.strip()) and not re.fullmatch(r"0+", page_token(last.spaced))
              and prev and not all(T.page_value(u.spaced) for u in prev)
              and _titled(" ".join(u.spaced for u in prev))):
            c = Cand(prev + [last], _TRAIL_LEAD.sub("", " ".join(u.spaced for u in prev)), page_token(last.spaced), "tab",
                     pos[last.i], None, blk.get(last.i))
            out.append(c)
            by_unit[last.i] = c
            cols = collections.defaultdict(list)
            for col, u in cells:
                if any(u is x for x in prev):
                    cols[col].append(u)
            tables[_table(last)[0]].append((c, cols))
    for rows_ in tables.values():
        _title_cells(rows_)
    out.sort(key=lambda c: c.pos)
    return out


def _title_cells(rows):
    """A TOC set as a table of several columns ('연번 | 부서 | 목표 | 과제 | 사업명 | 쪽'): the title is the column
    whose text changes from row to row — a department, a goal, a category comes again and again. c.cell ← its text,
    with a number standing right before it. rows: [(candidate, {column: its units})]."""
    texts = collections.defaultdict(list)
    for _, cols in rows:
        for col, us in cols.items():
            if len(re.findall(r"[가-힣A-Za-z]", " ".join(u.spaced for u in us))) >= 2:
                texts[col].append("".join(u.key for u in us))
    if len(rows) < 3 or len(texts) < 2:
        return
    best = max(texts, key=lambda c: (len(set(texts[c])), sum(map(len, texts[c]))))
    if len(set(texts[best])) < 0.7 * len(rows):
        return
    done = []
    for c, cols in rows:
        us = cols.get(best)
        title = " ".join(u.spaced for u in us or [])
        if not us or not _titled(title):
            continue
        before = [u for col in sorted(cols) if col < best for u in cols[col]][-1:]
        num = before if before and T.numbering_only(before[0].spaced) else []
        c.cell = " ".join([u.spaced for u in num] + [title])
        c.row = [u.spaced for u in c.units[:-1] if not any(u is x for x in us + num)]
        done.append(c)
    if done and not _columns([c.cell for c in done], [c.row for c in done]):
        for c in done:
            c.cell, c.row = None, []


def _by_column(reg, checks):
    """The region's rows are read whole or by their title column, all alike: by the column where more of them check
    that way (checks: title → does the body have it at the entry's page?)."""
    rows = [c for c in reg if c.cell]
    if len(rows) >= 3 and 2 * len(rows) >= len(reg) and \
            sum(checks(c, c.cell) for c in rows) > sum(checks(c, c.whole) for c in rows):
        for c in rows:
            c.title = c.chosen = T.spaced(c.cell)
            c.alts = []
    else:
        for c in rows:
            c.title = c.chosen = c.whole


# ─────────────────────── the body to check against ───────────────────────

_NUM_LEAD = re.compile(r"^\s*[\[<〈【(（]?\s*(?:(?:참고|부록|별첨|붙임|첨부|별표|서식|사례|보론|[Cc]hapter|CHAPTER|[Pp]art|PART|[Ss]ection|SECTION|[Ss]tep|STEP|발제|발표|토론|강연|세션)\s*\d{0,2}|제\s*\d+\s*(?:[장절관조편부]|호(?:\s*(?:안건|의안))?)|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVX]{1,4}|\d{1,2}(?:\s*[.\-]\s*\d{1,2})*"
                       r"|[가-하]|[A-Z](?=\s*[.)])|[①-⑳])\s*(?:[.)\]>〉】）:：]|\s)\s*")


# a label and a colon before a numbered title ('질의요지: 1. …')
_COLON_LEAD = re.compile(r"^\s*[가-힣]{2,8}\s*[:：]\s*(?=\d{1,2}\s*[.)])")
# a short bracketed tag before a title: its kind, not its words ('(발표) …', '[특강] …')
_TAG_LEAD = re.compile(r"^\s*[\[<〈【(（]\s*[가-힣A-Za-z]{1,6}\s*[\]>〉】)）]\s*")


def cut_lead(text: str):
    """(number, the title after it as written) — see bare()."""
    t = _COLON_LEAD.sub("", T.spaced(text))
    num = ""
    for _ in range(2):
        m = _NUM_LEAD.match(t + " ") or _TAG_LEAD.match(t)
        if not m or not T.key(t[m.end():]):
            break
        num += T.key(m.group())
        t = t[m.end():]
    return num, t


def bare(text: str):
    """(number, the title without it): a heading's number, label or tag in any form, up to two
    of them ('1 chapter …', '붙임1. …', '(발표) …'), so '1. 개요', '1 개요' and 'Ⅰ. 개요' read
    alike — the number is compared apart."""
    num, t = cut_lead(text)
    return num, T.key(t)


class Body:
    """Blocks a TOC entry can point at, indexed for exact, near and fuzzy look-up."""

    def __init__(self, blocks, skip):
        self.blocks = [b for b in blocks if b.i not in skip and (b.kind == "body" or b.unit.first_run)]
        self.by2 = collections.defaultdict(list)
        self.fold = collections.defaultdict(list)
        self.by_page = collections.defaultdict(list)
        self.bare = {}
        self.bynum = collections.defaultdict(list)
        for b in self.blocks:
            self.bare[b.i] = bare(b.text)
            if self.bare[b.i][0]:
                self.bynum[re.sub(r"[^\d.\-]", "", self.bare[b.i][0]).strip(".")].append(b)
            ks = {b.key[:2], _core(b)[:2], self.bare[b.i][1][:2]}
            for k in ks:
                if k:
                    self.by2[k].append(b)
            self.fold[T.fold(b.key)].append(b)
            if b.page is not None:
                self.by_page[b.page].append(b)

    def matches(self, title, pages=None):
        """[(block, score)] for blocks that read as this title: 1.0 the same text (whole, or the
        block's start up to a cut), 0.9 equal but for punctuation or the number's form, below
        that edit similarity (≥ 0.8). pages: physical pages to look at for fuzzy ones."""
        key = T.key(title)
        if len(key) < 2:
            return []
        core = T.scheme(title)[2] or key
        tnum, tbare = bare(title)
        out = {}

        def put(b, s):
            if s > out.get(b.i, (None, 0))[1]:
                out[b.i] = (b, s)
        for b in self.by2.get(key[:2], []) + self.by2.get(core[:2], []) + self.by2.get(tbare[:2], []):
            bnum, bbare = self.bare[b.i]
            if b.starts(key):
                put(b, 1.0)
            elif len(core) >= 2 and (_core(b) == core or b.key == core):
                put(b, 0.9)
            elif len(tbare) >= 2 and bbare == tbare:
                # the number written another way ('1.' / '1', 'Ⅰ.' / '1.') or in no box at all
                put(b, 0.9 if not tnum or not bnum or _numval(tnum) == _numval(bnum) else 0.85)
            elif (b.key.startswith(key) and len(key) >= 4) or (len(tbare) >= 4 and bbare.startswith(tbare)):
                put(b, 0.85)    # the heading runs on ('1. ○○광역시' / '○○광역시 경제현황')
            elif (len(bbare) >= 6 and tbare.startswith(bbare) and len(bbare) < len(tbare)
                  and (len(bbare) >= 0.5 * len(tbare) or tbare[len(bbare)] in "(（[<〈-–—:：")):
                put(b, 0.8)     # the TOC adds a subtitle ('… 의 이해 (1) ○○시 … 사례' / '02 … 의 이해')
        fk = T.fold(key)
        for b in self.fold.get(fk, []):
            put(b, 0.9)
        pool = []
        if pages:
            for p in pages:
                pool += self.by_page.get(p, [])
            if tnum:
                # at the page it names (or, pages unseen, a number of several parts: '1.2'), a
                # heading with the same number that opens alike ('1.2
                # 故○○○ ○○처 초대장관' / '1.2 故○○○ 후보자 주요 인적사항'): the entry points
                # there — how its title differs is for the verdict
                for b in pool:
                    bnum, bbare = self.bare[b.i]
                    if b.i not in out and bnum and _numval(bnum) == _numval(tnum) and (
                            _opens_alike(tbare, bbare) or min(len(tbare), len(bbare)) >= 4 and (tbare in bbare or bbare in tbare)):
                        put(b, 0.8)
        elif pages is None and re.search(r"\d\s*[.\-]\s*\d", tnum):
            for b in self.bynum.get(re.sub(r"[^\d.\-]", "", tnum).strip("."), []):
                if b.i not in out and _opens_alike(tbare, self.bare[b.i][1]):
                    put(b, 0.8)
        else:
            pool = self.by2.get(key[:2], []) + self.by2.get(core[:2], [])
        for b in pool:
            if b.i in out:
                continue
            bk = b.key[:len(key) + 4]
            r = difflib.SequenceMatcher(None, key, bk, autojunk=False).ratio()
            rc = difflib.SequenceMatcher(None, core, _core(b)[:len(core) + 4], autojunk=False).ratio() if core != key else 0
            r = max(r, rc)
            if r >= 0.8:
                put(b, round(min(0.84, r), 3))
        return list(out.values())


def _opens_alike(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n >= 2 and n >= min(3, 0.3 * min(len(a), len(b)))


_ROMAN = {c: k + 1 for k, c in enumerate("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ")}


def _numval(num):
    """A heading number's value, whatever its form ('1.', '제1장', 'Ⅰ', 'I', '①')."""
    k = re.sub(r"[^\dⅠ-ⅫIVX①-⑳가-하]", "", num)
    if re.fullmatch(r"\d+", k):
        return int(k)
    if k and all(c in _ROMAN for c in k):
        return sum(_ROMAN[c] for c in k)
    if re.fullmatch(r"[IVX]+", k):
        return T.roman_value(k)
    if len(k) == 1 and "①" <= k <= "⑳":
        return ord(k) - ord("①") + 1
    m = re.search(r"\d+", k)
    letter = re.fullmatch(r"\W*([A-Z])\W*", num)
    return int(m.group()) if m else letter.group(1) if letter else k


def _core(b):
    return b.core if b.numbox else (b.core or b.key)


# ─────────────────────── regions and checking ───────────────────────

class Section:
    __slots__ = ("cands", "extra", "role", "titled", "checked", "pages_ok", "why", "lo", "hi")
    # role: 'toc', 'listing' (repeats a TOC found before), 'unchecked' (its pages have no text)

    def __init__(self, cands):
        self.cands = cands
        self.extra = []         # headings of their own between entries (no page)
        self.role = "toc"       # 'toc' | 'listing'
        self.titled = False
        self.checked = 0
        self.pages_ok = True
        self.why = ""
        self.lo = self.hi = None

    def __repr__(self):
        return f"<Section {self.role} {len(self.cands)} entries, {self.checked} checked, titled={self.titled}>"


def _own_numbers(cands):
    """The candidates without labels that end with their own number: '발제 1' … '발제 2' among entries on pages
    15, 17, 35 (one label numbered on, a plain space before the number, the pages' rise broken)."""
    runs = collections.defaultdict(list)
    for k, c in enumerate(cands):
        if c.sep == "space" and c.pv and c.pv[0] == "a" and 1 <= c.pv[1] <= 20 and len(T.key(c.title)) <= 8:
            runs[T.key(c.title)].append(k)
    off = set()
    for ks in runs.values():
        run = [ks[0]]
        for k in ks[1:] + [None]:
            if k is not None and k - run[-1] <= 15 and cands[k].pv[1] == cands[run[-1]].pv[1] + 1:
                run.append(k)
                continue
            before = [(cands[j], cands[j - 1]) for j in run if j and cands[j - 1].sep in STRONG and cands[j - 1].pv]
            if len(run) >= 2 and any(p.pv[0] == "a" and p.pv[1] > c.pv[1] and c.pos - p.pos <= 8 for c, p in before):
                off |= set(run)
            run = [k]
    return [c for k, c in enumerate(cands) if k not in off] if off else cands


def _positions(doc):
    """unit index → its place among the non-empty body units (gaps counted in these)."""
    pos, n = {}, 0
    for u in doc.units:
        if u.key and u.kind == "body":
            n += 1
        pos[u.i] = n
    return pos


def _rising(reg):
    """Entries whose pages go up from the one before (a list of one page over and over is no
    TOC: a table's column of 2s)."""
    vals = [c.pv for c in reg]
    up = sum(1 for a, b in zip(vals, vals[1:]) if a and b and a[0] == b[0] and b[1] >= a[1])
    distinct = len({v for v in vals if v})
    return up if distinct >= 0.5 * len(reg) else 0


def _regions(cands, doc, pos, toc_titles):
    out, cur = [], []
    for c in cands:
        if cur:
            p = cur[-1]
            gap = c.pos - p.pos
            far_page = c.page is not None and p.page is not None and c.page - p.page > 2
            restart = (p.pv and c.pv and p.pv[0] == c.pv[0] and c.pv[1] < p.pv[1]
                       and any(p.pos < t <= c.pos for t in toc_titles))
            if gap > 8 or far_page or restart:
                out.append(cur)
                cur = []
        cur.append(c)
    if cur:
        out.append(cur)
    return _said_again(out)


class _Again(list):
    """A region whose lines were all said before: never a TOC."""


def _said_again(regions):
    """The TOC's last page runs on into the first chapter's 간지: its own list there ('1. 연구배경 … / 3'), every
    line of it a TOC line said before (in this list or one above), is a list of its own."""
    out, seen = [], set()
    for reg in regions:
        first = {}
        for k, c in enumerate(reg):
            first.setdefault((T.key(c.title), c.ptok), k)
        j = len(reg)
        while j > 1 and ((T.key(reg[j - 1].title), reg[j - 1].ptok) in seen
                         or first[(T.key(reg[j - 1].title), reg[j - 1].ptok)] < j - 1):
            j -= 1
        split = len(reg) - j >= 2 and all((T.key(c.title), c.ptok) in seen or first[(T.key(c.title), c.ptok)] < j
                                          for c in reg[j:])
        out += [reg[:j], _Again(reg[j:])] if split else [reg]
        seen.update(first)
    return out


def _lis(options):
    """options: per entry, the block indices it may stand at. → (length, chosen index per entry
    or None): the longest chain of entries whose blocks rise, one block each."""
    tails, tail_at, prev = [], [], {}
    for e, opts in enumerate(options):
        for bi in sorted(set(opts), reverse=True):
            k = bisect.bisect_left(tails, bi)
            node = (e, bi)
            prev[node] = tail_at[k - 1] if k else None
            if k == len(tails):
                tails.append(bi)
                tail_at.append(node)
            elif bi < tails[k]:
                tails[k] = bi
                tail_at[k] = node
    chosen = [None] * len(options)
    node = tail_at[-1] if tail_at else None
    while node is not None:
        chosen[node[0]] = node[1]
        node = prev.get(node)
    return len(tails), chosen


def _prefer(options, chosen, scores):
    """The chain keeps its length, but each entry moves to a better-scoring block close below
    the one it took, still before the next entry's (the chain takes the lowest block: a group
    label right above the heading, '(부록 210)', would win over the heading itself; a block far
    on is another place with the title — a 간지 and the same title pages later — and stays out)."""
    done = [k for k, bi in enumerate(chosen) if bi is not None]
    for j, k in enumerate(done):
        lo = chosen[done[j - 1]] if j else -1
        hi = chosen[done[j + 1]] if j + 1 < len(done) else float("inf")
        hi = min(hi, chosen[k] + 11)
        sc = scores[k]
        best = max((bi for bi in options[k] if lo < bi < hi), key=lambda bi: (sc.get(bi, 0.0), -bi))
        if sc.get(best, 0.0) > sc.get(chosen[k], 0.0):
            chosen[k] = best
    return chosen


def _lis_lists(reg, options, between=None, scores=None):
    """_lis per list (본문 / 표 / 그림): each list of a TOC keeps its own order in the body. (An
    entry whose title is the second line of a caption wrapped above it is in that caption's
    list: '<표 2-18> … 인구 천 명당 범죄' / '발생 건수 ····· 30'.)"""
    groups = collections.defaultdict(list)
    for k, c in enumerate(reg):
        g = T.group_of(c.title)
        above = (between or {}).get(id(c), [])
        if g == "본문" and not T.scheme(c.title)[0] and above and T.group_of(above[-1].text) != "본문":
            g = T.group_of(above[-1].text)
        groups[g].append(k)
    total, chosen = 0, [None] * len(reg)
    for ks in groups.values():
        n, ch = _lis([options[k] for k in ks])
        if scores is not None:
            ch = _prefer([options[k] for k in ks], ch, [scores[k] for k in ks])
        total += n
        for k, bi in zip(ks, ch):
            chosen[k] = bi
    return total, chosen


def find(doc, blocks):
    import toc_blocks
    if blocks is None:
        blocks = toc_blocks.build(doc)
    pos = _positions(doc)
    cands = _pdf_cands(doc, blocks, pos) if doc.fmt == "pdf" else _hwp_cands(doc, blocks, pos)
    if not any(c.pv and c.pv[0] == "a" and 1000 <= c.pv[1] < 1900 for c in cands):
        # a year, not a page ('생년 … 1957' in a table of a person, 'Research Project … 2023' — three books,
        # measured), unless the book has pages near it
        cands = [c for c in cands if not (c.pv and c.pv[0] == "a" and 1900 <= c.pv[1] <= 2100)]
    cands = _own_numbers(cands)
    titles = [u for u in doc.units if u.key and len(u.key) <= 60 and u.kind in ("body", "running")
              and T.is_toc_title(u.text)]
    # (HWP: a title on the 바탕쪽 stands, in reading order, at its section's start — the
    # 'Contents' a 교육 자료 draws over its TOC)
    title_pos = sorted(pos[u.i] for u in titles if u.kind == "body" or doc.fmt != "pdf")
    # the body: every block but strong TOC-like lines (a 'title … page' line is never a heading)
    skip = {c.block.i for c in cands if c.sep in STRONG and c.block is not None}
    body = Body(blocks, skip)
    inv = collections.defaultdict(list)
    if doc.fmt == "pdf" and doc.labels:
        for pi, lab in enumerate(doc.labels):
            if lab is not None:
                inv[lab].append(pi)
    ctx = {"order": [u for u in doc.units if u.key and u.kind == "body"],
           "titled_pages": {u.page for u in titles} if doc.fmt == "pdf" else set()}
    ctx["order_pos"] = [pos[u.i] for u in ctx["order"]]
    sections = []
    for reg in _regions(cands, doc, pos, title_pos):
        if len(reg) < 2 and not any(reg[0].pos - 12 <= t < reg[0].pos for t in title_pos):
            continue
        sec = _check(reg, doc, ctx, body, inv, pos, title_pos)
        if sec is not None and isinstance(reg, _Again):
            if sec.role != "toc":
                continue
            sec.role = "listing"
        if sec is not None:
            sections.append(sec)
    # a region that repeats one found before is a listing (a 간지's list of its chapter)
    seen = set()
    for s in sections:
        if s.role == "unchecked":
            continue
        keys = {(T.key(c.chosen), c.ptok) for c in s.cands}
        if seen and len(keys & seen) >= 0.6 * len(keys):
            s.role = "listing"
        if s.role == "toc":
            seen |= keys
    # a list of one entry is a book's TOC only where the book has no other, or right beside it (its first line)
    whole = [s for s in sections if s.role == "toc" and len(s.cands) > 1]
    if whole:
        sections = [s for s in sections if s.role != "toc" or len(s.cands) > 1
                    or any(min(abs(s.lo - x.hi), abs(x.lo - s.hi)) <= 60 for x in whole)]
    return sections


def _check(reg, doc, ctx, body, inv, pos, title_pos):
    import toc_blocks
    lo, hi = reg[0].pos, reg[-1].pos
    titled = any(lo - 12 <= t <= hi + 4 for t in title_pos)
    if doc.fmt == "pdf":
        # a TOC title on the region's page or the page before (a running '목 차' too)
        titled = titled or any(c.page in ctx["titled_pages"] or c.page - 1 in ctx["titled_pages"] for c in reg)
    if not titled and sum(1 for c in reg if c.sep == "first") >= 0.6 * len(reg):
        vals = [c.pv[1] for c in reg if c.pv]
        if sum(b - a == 1 for a, b in zip(vals, vals[1:])) >= 0.7 * (len(reg) - 1):
            return None                 # 1, 2, 3, … in front: the lines' own numbers (a table of names), no pages
    # lines between entries: each entry may take up to two of the lines right above it
    between = collections.defaultdict(list)
    inreg = {u.i for c in reg for u in c.units}
    k = 0
    a, z = bisect.bisect_left(ctx["order_pos"], lo - 2), bisect.bisect_right(ctx["order_pos"], hi)
    units = ctx["order"][a:z]
    for c in reg:
        first = c.units[0]
        while k < len(units) and units[k].i < first.i:
            u = units[k]
            k += 1
            if T.is_toc_title(u.text):
                between[id(c)] = []         # what stands above the TOC title is not the TOC's
            elif u.i not in inreg:
                between[id(c)].append(u)
        while k < len(units) and units[k].i <= c.units[-1].i:
            k += 1

    def pages_for(c):
        # PDF with printed page numbers: the pages that carry the entry's number, ± 2 (an
        # entry whose number no page carries checks nowhere: a table's figure, not a page)
        if doc.fmt != "pdf" or not inv:
            return None
        phys = inv.get(c.pv) if c.pv else None
        if not phys:
            return []
        return sorted({p + d for p in phys for d in (-2, -1, 0, 1, 2)})
    if doc.fmt == "pdf":
        _pdf_cells(reg, doc.units)
    _by_column(reg, lambda c, t: any(s >= 0.8 for p in [pages_for(c)] if p != [] for b, s in body.matches(t, p)
                                     if not lo - 2 <= pos[b.unit.i] <= hi))
    # the readings of each entry: alone, with the one or two lines above it, its last line alone
    options, readings = [], []
    for c in reg:
        rd = [(c.title, [])]
        above = [u for u in between.get(id(c), []) if c.page is None or u.page == c.page]   # not the cover's last line
        # a wrapped title's first line goes before an entry without a number of its own; a
        # numbered entry ('1. …') is whole — the line above it is a heading or a label
        if above and c.sep != "first" and not toc_blocks.numbered(c.title) and not _ANGLE.match(c.title) \
                and not _BULLET.match(c.title):
            rd.append((above[-1].spaced + " " + c.title, above[-1:]))
            if len(above) >= 2:
                rd.append((above[-2].spaced + " " + above[-1].spaced + " " + c.title, above[-2:]))
        rd += [(t, []) for t, _ in c.alts]
        if len(reg) == 1 and len(c.units) > 2:
            rd.append((c.units[-2].spaced, []))         # one row: 위원 | 질의요지 | 쪽
        pages = pages_for(c)
        best = []
        if pages == []:
            readings.append(best)
            continue
        for title, pre in rd:
            over = T.key(" ".join(u.spaced for u in pre))
            for b, s in body.matches(title, pages):
                if over.startswith(b.key) and any(not x[4] for x in best):
                    continue            # the lines above alone (a speaker, the book's title over the TOC): the line
                                        # itself is the title when it stands in the body
                if b.i in {x.i for x in ([c.block] if c.block is not None else [])}:
                    continue
                if lo - 2 <= pos[b.unit.i] <= hi:
                    continue            # inside the region itself
                ok = None
                if pages is not None:
                    ok = b.page in pages
                best.append((s, ok, b, title, pre))
        # a wrapped title's last line alone ('옳지 않다고 생각하는데, …') only where it reads clearly better than
        # the whole: the body wraps elsewhere, and both are close there
        whole = max((x[0] for x in best if x[3] == c.title and x[1] is not False), default=0.0)
        if whole >= 0.8:
            best = [x for x in best if x[3] == c.title or x[4] or x[0] > whole + 0.1]
        readings.append(best)
    # pages: with printed labels an entry checks only at its page; with none, at a steady offset
    use_pages = doc.fmt == "pdf" and bool(inv)
    scores = []
    for c, best in zip(reg, readings):
        opts = [x for x in best if x[0] >= 0.8 and (not use_pages or x[1])]
        options.append([x[2].i for x in opts])
        sc = {}
        for x in opts:
            sc[x[2].i] = max(sc.get(x[2].i, 0.0), x[0])
        scores.append(sc)
    n_ok, chosen = _lis_lists(reg, options, between, scores)
    n_ok = _distinct(reg, chosen)
    if use_pages and n_ok < 2:
        # titles that check but not at their pages: a list by another number
        anywhere = [[x for x in _matches_anywhere(c, body, lo, hi, pos) if x[0] >= 0.85] for c in reg]
        loose = [[x[2].i for x in xs] for xs in anywhere]
        n_loose, ch2 = _lis_lists(reg, loose, between, [{x[2].i: x[0] for x in xs} for xs in anywhere])
        n_loose = _distinct(reg, ch2)
        rising = _rising(reg)
        if (titled and len(reg) >= 4 and n_loose >= 0.5 * len(reg) and rising >= 0.8 * (len(reg) - 1)
                and sum(1 for c in reg if c.sep in STRONG) >= 0.6 * len(reg)):
            readings = [_matches_anywhere(c, body, lo, hi, pos) for c in reg]
            sec = Section(reg)
            sec.pages_ok = False
            sec.why = "목차의 번호가 쪽번호와 맞지 않습니다 (문단 번호 등 다른 번호로 보임) — 쪽은 대조하지 않았습니다"
            _settle(sec, readings, ch2, between, body, lo, hi, pos)
            sec.checked, sec.titled = n_loose, titled
            sec.lo, sec.hi = lo, hi
            return sec
    n = len(reg)
    rising = _rising(reg)
    # three entries and half of them check — two under a TOC title. Where the pages cannot be
    # seen (HWP), an untitled list must also go up its pages, all but one step in ten: a
    # table's names and figures ('6 ○○복합 … 597', a score sheet's 10 · 15 · 30 · 5) stand
    # in the body in order too
    sure = use_pages or titled or (rising >= (n - 1) - (n - 1) // 10 and not _part_of_table(reg, doc))
    # (a TOC of one entry under its title: a 답변서 of one question)
    one = n == 1 and n_ok == 1 and reg[0].sep in STRONG and scores[0].get(chosen[0], 0.0) >= 0.9
    if not (((titled and (n_ok >= 2 or one)) or (n_ok >= 3 and n_ok >= 0.5 * n)) and sure):
        # a list set as a TOC whose pages carry no text (headings drawn as pictures): it
        # cannot be checked — said as such, never as no TOC
        # A list set plainly as a TOC (leaders or a page column, pages rising) whose entries do
        # not check is said, never dropped: its headings are pictures, or it is not this book's
        chars = doc.info.get("page_chars") or []
        blank = sum(1 for c in reg if c.pv and inv.get(c.pv)
                    and all(chars[p] < 15 for p in inv[c.pv] if p < len(chars)))
        leaders = sum(1 for c in reg if c.sep == "leader")
        if (n >= 3 and sum(1 for c in reg if c.sep in STRONG) >= 0.6 * n
                and (blank >= 0.5 * n or (rising >= 0.8 * (n - 1) and (titled or (n >= 4 and leaders >= 0.6 * n))))):
            sec = Section(reg)
            sec.role, sec.titled, sec.checked, sec.lo, sec.hi = "unchecked", titled, n_ok, lo, hi
            sec.why = ("목차가 가리키는 쪽에 글자가 없어 (제목이 그림) 목차를 본문과 대조하지 못했습니다"
                       if blank >= 0.5 * n else "목차로 보이는 목록의 제목을 본문에서 찾지 못했습니다")
            return sec
        return None
    a, z = _ends_off(reg, chosen) if not titled else (0, n)
    if a or z < n:
        reg, readings, chosen = reg[a:z], readings[a:z], chosen[a:z]
        lo, hi, n = reg[0].pos, reg[-1].pos, len(reg)
    sec = Section(reg)
    _settle(sec, readings, chosen, between, body, lo, hi, pos)
    # weak lines (a plain space before the number) stay entries only where the region is set
    # that way or they checked: a stray 'name 3' in a leader TOC is an attachment
    strong = sum(1 for c in reg if c.sep in STRONG)
    if strong >= 0.5 * n:
        col = collections.Counter(c.x1 for c in reg if c.sep in STRONG and c.x1 is not None).most_common(1)
        col = col[0][0] if col else None
        sec.cands = [c for c in reg if c.sep in STRONG or c.match is not None
                     or (col is not None and c.x1 is not None and abs(c.x1 - col) <= 2)]
    sec.checked, sec.titled = n_ok, titled
    sec.lo, sec.hi = lo, hi
    return sec


def _ends_off(reg, chosen):
    """(from, to) of the region without lines at its ends that checked nowhere, stand on another page (HWP: another
    table or box) than the entries next to them and break the pages' rise: a table's last rows ('기 타 … 922') above
    a chapter's list."""
    ok = [k for k, bi in enumerate(chosen) if bi is not None]
    if not ok:
        return 0, len(reg)

    def off(cs, x, sign):
        return all(c.page != x.page if c.page is not None else c.units[-1].container != x.units[-1].container for c in cs) \
            and any(c.pv and x.pv and c.pv[0] == x.pv[0] and sign * (c.pv[1] - x.pv[1]) > 0 for c in cs)
    a, z = ok[0], ok[-1] + 1
    return a if off(reg[:a], reg[a], 1) else 0, z if off(reg[z:], reg[z - 1], -1) else len(reg)


def _table(u):
    """The innermost table a HWP unit stands in: (key, its row), or None."""
    cells = list(_CELL.finditer(u.where or ""))
    return ((u.sec, u.where[:cells[-1].start()] + cells[-1].group(1)), int(cells[-1].group(2))) if cells else None


def _part_of_table(reg, doc):
    """HWP: the list is some rows of a table most of whose rows are no entries (the plants of a list of plants
    whose last cell is a figure). A TOC set as a table is entries from top to bottom."""
    at = [_table(c.units[-1]) for c in reg]
    if doc.fmt == "pdf" or not all(at) or len({t for t, _ in at}) != 1:
        return False
    here = [_table(u) for u in doc.units if u.key and u.kind == "body" and u.sec == at[0][0][0]]
    rows = {x[1] for x in here if x and x[0] == at[0][0]}
    return len({row for _, row in at}) < 0.5 * len(rows)


def _distinct(reg, chosen):
    """Entries that checked, but not one that repeats the title right above it: a table repeats
    one name down its rows ('60227 KS IEC … 01', '… 02') and checks over and over against itself.
    (A TOC repeats titles too, but under each chapter: '1. 개념 및 목적' in every 과제.)"""
    keys = [T.key(c.title) for c in reg]
    return sum(1 for k, bi in enumerate(chosen) if bi is not None and not (k and keys[k] == keys[k - 1]))


def _matches_anywhere(c, body, lo, hi, pos):
    out = []
    for b, s in body.matches(c.title):
        if not (lo - 2 <= pos[b.unit.i] <= hi):
            out.append((s, None, b, c.title, []))
    return out


def _settle(sec, readings, chosen, between, body=None, lo=None, hi=None, pos=None):
    """Each entry takes the reading its chosen block came from; lines above it that no entry
    took and that stand as a heading in the body become page-less entries (`extra`)."""
    taken = set()
    for c, best, bi in zip(sec.cands, readings, chosen):
        if bi is None:
            continue
        x = max((x for x in best if x[2].i == bi), key=lambda x: (x[0], -len(x[4])))
        title = x[3]
        if not x[4] and title != c.title:
            num, rest = bare(c.title)
            if num and rest == T.key(title) and not bare(title)[0]:
                title = c.title     # the reading only left out the entry's number ('Ⅰ ⁞ 일반현황'): keep it
        c.score, c.match, c.page_ok, c.chosen, c.prefix = x[0], x[2], x[1], T.spaced(title), x[4]
        taken |= {id(u) for u in x[4]}
    for c in sec.cands:
        for u in between.get(id(c), []):
            if id(u) in taken or body is None:
                continue
            # a heading of its own: it stands again, the same, outside the TOC
            if any(s >= 0.9 and not (lo - 2 <= pos[b.unit.i] <= hi) for b, s in body.matches(u.text)):
                sec.extra.append(u)


# ─────────────────────── sections → doc.entries ───────────────────────

def apply(doc, sections):
    """doc.entries ← the TOC sections' entries (toc_doc.Entry, in order); TOC units marked."""
    import toc_doc
    for u in doc.units:
        u.toc = False
    entries = []
    for si, s in enumerate(sections):
        if s.role != "toc":
            continue
        for c in s.cands:
            e = toc_doc.Entry(toc_doc.clean_title(c.chosen), c.ptok, c.prefix + c.units)
            e.sec, e.fmatch, e.fscore, e.fpage_ok = si, c.match, c.score, c.page_ok
            e.row = list(c.row) if c.cell and c.title == T.spaced(c.cell) else []
            entries.append(e)
        lo = min(u.i for c in s.cands for u in c.prefix + c.units)
        hi = max(u.i for c in s.cands for u in c.units)
        if doc.fmt == "pdf":
            # a TOC page's lines from its first entry line to its last
            at = collections.defaultdict(list)
            for c in s.cands:
                for u in c.prefix + c.units:
                    at[u.page].append(u.i)
            for u in doc.units:
                if u.page in at and min(at[u.page]) <= u.i <= max(at[u.page]) and u.kind == "body" \
                        and not T.is_toc_title(u.text):
                    u.toc = True
        else:
            for u in doc.units[lo:hi + 1]:
                if u.kind == "body" and u.key and not T.is_toc_title(u.text):
                    u.toc = True
    for n, e in enumerate(entries):
        e.n = n
    doc.entries = entries
    doc.info["toc_titles"] = [u.spaced for u in doc.units if u.kind == "body" and u.key and len(u.key) <= 14
                              and T.is_toc_title(u.text)]
    if doc.fmt == "pdf":
        doc.info["toc_pages"] = sorted({u.page for u in doc.units if u.toc})
    return entries


def attach(doc):
    """Read the document's TOCs: doc.blocks, doc.entries (apply), and doc.unchecked — lists plainly set
    as a TOC that nothing in the body answers to (told, never dropped): (why, first unit, entries)."""
    import toc_blocks
    doc.blocks = toc_blocks.build(doc)
    _put(doc, find(doc, doc.blocks))
    return doc


def _put(doc, sections):
    doc.sections = sections
    apply(doc, sections)
    doc.unchecked = [(s.why, s.cands[0].units[0], len(s.cands)) for s in sections if s.role == "unchecked"]
    doc.info["find"] = [{"role": s.role, "n": len(s.cands), "checked": s.checked, "why": s.why} for s in sections]


def _row_ends(pdoc, u, tok):
    """The PDF prints tok at the end of u's line or row: the list itself, not its titles somewhere else (a TOC
    drawn as a picture, the titles again in a programme table — measured)."""
    ends = re.compile(rf"(?<!\d){re.escape(tok)}\W*$")
    mid = (u.line.y0 + u.line.y1) / 2
    return any(x.line is not None and x.line.y0 <= mid <= x.line.y1 and ends.search(x.spaced)
               for x in _on_page(pdoc, u.page))


def _on_page(pdoc, page):
    if "by_page" not in pdoc.info:
        by = pdoc.info["by_page"] = collections.defaultdict(list)
        for x in pdoc.units:
            by[x.page].append(x)
    return pdoc.info["by_page"][page]


def as_printed(hdoc, pdoc, aligned):
    """Combined mode: a list the HWP takes for a TOC (titles in order, pages rising: it cannot see the pages) and
    the PDF, which can, does not — a price table of a report, the 3-line lists of forms bound into a
    book (measured) — is what the PDF says it is: no TOC, or one that cannot be checked. Only lists
    whose lines the PDF prints (half or more), only a PDF with page numbers, never the last TOC left."""
    if not any(how == "seen" for how in pdoc.how):
        return
    role = collections.defaultdict(list)        # PDF page → the lists read on it
    for s in pdoc.sections:
        for pg in {c.page for c in s.cands}:
            role[pg].append(s)
    new = {}
    for s in hdoc.sections:
        if s.role != "toc":
            continue
        ws = [(c, aligned.where([c.units[-1]])) for c in s.cands]
        on = [w["unit"] for c, w in ws if w is not None and w["share"] >= 0.9 and _row_ends(pdoc, w["unit"], c.ptok)]
        said = [x for pg in sorted({u.page for u in on}) for x in role[pg]]
        if len(on) < 2 or 2 * len(on) < len(s.cands) or any(x.role == "toc" for x in said):
            continue
        new[id(s)] = said[0] if said else None
    if not new or all(id(s) in new for s in hdoc.sections if s.role == "toc"):
        return
    for s in hdoc.sections:
        if id(s) in new:
            p = new[id(s)]
            s.role, s.why = (p.role, p.why) if p is not None else ("none", "")
    _put(hdoc, hdoc.sections)
