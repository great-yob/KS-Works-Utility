"""목차 검토 — one alignment of each TOC list with the body.

Each list (the 본문 / 표 / 그림 entries, in order; a list that starts again — its pages go down —
on its own) is aligned with the body in two passes:

  1. the chain: places of the same title (the same text, or but for punctuation, brackets, the
     number's form or box) in TOC order and reading order, the most
     entries placed, then the TOC's page (a few pages agreeing outweigh one entry left out),
     then the kind of place. The weights are measured; the chain is the anchors.
  2. the gaps: entries the chain left out take, in order and none twice, the closest heading
     between their neighbours' anchors — by one score: the title (core without the number),
     the number (its scheme is the level: '나.' is not '(1)'), the look the level's anchors share
     (a 간지 repeating the title is not the heading), the page a little, then how much the
     place reads as a heading (a table cell with the title's words is not one). A TOC that left
     one item out lists '5. X' where the body has '5. Y' then '6. X': '5. X' is '6. X' with
     another number, not '5. Y' with another title (pairing each entry on its own with the same
     number gave 14 '제목 글자 다름' for one missing item).

`assign` sets e.hit / e.span / e.why (the chain) and e.near — the pair an entry takes in the gaps
(a title with a difference). What is said about them is toc_check's: nothing close is
'본문에 없는 제목'.
"""

import collections
import re

import toc_text as T

# the chain: what each kind of place costs against the same text (thousandths of a pair);
# a place on the TOC's page adds 0.3 of a pair
PENALTY = {"": 0, "rev": 0, "lead": 1, "cell": 1, "near": 3, "near-lead": 4, "range": 1, "range-lead": 1,
           "decor": 4, "form": 5, "label": 5, "form-near": 7, "form-bare": 8, "words": 8, "inner": 9, "running": 15}
PAGE_CHAIN, AFTER_TOC = 0.3, 0.02

# the gaps: one score per heading, 0–1
TITLE = 0.7                     # × similarity of the titles (cores when both are numbered)
SAME_LEVEL, SAME_NUMBER = 0.1, 0.2
NO_NUMBER = 0.15                # the entry is numbered, the line is not: another level
PAGE_SAME = 0.2                 # at the TOC's page — less than a clear difference in the title
PAGE_FAR = 0.1                  # known and more than 2 pages off: a so-so title there is no pair
LOOK = 0.05                     # set like the level's anchors (+) or not (−): chooses, never pairs
HEAD = 0.2                      # × how much the block reads as a heading: chooses, never pairs
PAIR = 0.5                      # a heading worth less (without its look) is no pair


DECOR = re.compile(r"[\W_]")


def _kind(how):
    return how.replace("-rev", "").replace("-cell", "")


def _page_off(e, u, pages):
    """Pages between the TOC's page and the place's (None where either is unknown)."""
    if e.pv is None or pages is None:
        return None
    v = pages.of(u).get("value")
    if v is None or not (v[0] == e.pv[0] or "n" in (v[0], e.pv[0])) \
            or not isinstance(v[1], int) or not isinstance(e.pv[1], int):
        return None         # ('n', v) is 한글's number without its format: arabic or roman (T.same_page)
    return abs(v[1] - e.pv[1])


def _scheme(text):
    s2, n2, c2 = T.scheme(text)
    if s2 == "dec" and re.match(r"(19|20)\d\d\.", n2):
        return "", "", T.key(text)          # a date ('2025. 02. ○○로보틱스 대표이사'), not a number
    return s2, n2, c2


def near_score(e, sim, text, numbered=True, whole=False):
    """A heading whose title differs from the entry's: the title first, then the number — where
    the TOC's numbers are the body's (`numbered`: its anchors carry them). A TOC numbering its
    items on its own ('1. 2025년 제43차 임시이사회 …', '제3호. …' over unnumbered headings)
    is compared by title only. `whole`: the whole TOC title opens this heading, which goes on
    (fuzzy_in's rank 2) — the title is all there."""
    s2, n2, c2 = _scheme(text)
    if whole:
        sim = 1.0
    if not numbered:
        t = T.similarity(e.core or e.key, c2 or T.key(text)) if (e.core or e.key) else 0.0
        return TITLE * max(t, sim, 0.0)
    bare = False
    if not s2 and e.sch:
        # a bare number before the title ('3 세부계획 수립·시행' for '3. 세부계획 수립ㆍ시행')
        mb = re.match(r"^\s*(\d{1,2})\s+(\S.*)$", T.spaced(text))
        if mb and mb.group(1) == e.num:
            s2, n2, c2, bare = e.sch, mb.group(1), T.key(mb.group(2)), True
    if e.sch and s2:
        t = T.similarity(e.core, c2) if e.core and c2 else max(sim, 0.0)
        if e.core:
            # the number may have taken part of the title ('제2호 안건 : …' read as 호 2)
            t = max(t, T.similarity(e.core, T.key(text)))
        if e.core and c2 and len(e.core) >= 4 and c2 != e.core and c2.startswith(e.core):
            # the title, then a note on the line ('5. 공시 유의사항 ★ [불성실공시와 직결되므로 …]')
            t = max(t, 0.75)
        elif bare and e.core and c2 and len(e.core) >= 4 and DECOR.sub("", c2).startswith(DECOR.sub("", e.core)):
            t = max(t, 0.75)
        if whole:
            # '… 리스트와 각 원본' over '… 리스트와 각' / '원본(정부합동 …)': the first line alone
            # only looks closer (measured: it was paired, then told as 제목 글자 다름)
            t = 1.0
        s = TITLE * t
        if s2 == e.sch:
            s += SAME_LEVEL + (SAME_NUMBER if n2 == e.num else 0.0)
        elif n2 == e.num:
            s += SAME_NUMBER        # the same number written another way ('2.' ↔ 'Ⅱ.')
        return s
    if e.sch and not s2:
        t = T.similarity(e.core, T.key(text)) if e.core else 0.0
        return TITLE * max(t, sim, 0.0) - NO_NUMBER
    return TITLE * max(sim, 0.0)


def assign(entries, body, listing, pages, above):
    """e.hit / e.span / e.why as the old chain set them, and e.near: the heading an entry left out
    of the chain takes in order (a title with a difference) — [(strong, sim, k, span, text)]."""
    import toc_check
    # a list that starts again ('요약 목차' then '세부 목차' read as one list) on its own. Not each
    # TOC section on its own: the sub-TOCs of a book's parts, one after another, keep each other
    # in order (alone, the part on p.105 took the same titles of the first part on p.27 — measured)
    toc_check.split_segments(entries)
    segs = collections.defaultdict(list)
    for ei, e in enumerate(entries):
        segs[e.seg].append(ei)
    for idx in segs.values():
        _chain(entries, idx, body, listing, pages, above)
    looks = level_looks(entries, body)
    numbered = numbers_kept(entries, body)
    for idx in segs.values():
        _gaps(entries, idx, body, listing, pages, looks, numbered)


def look_of(body, k):
    u = body.units[k]
    return u.style if body.pdf_pages is not None else (u.style, u.outline)


def level_looks(entries, body):
    """{numbering scheme: the look most of its anchors share} — where three or more anchors of a
    level agree on one look (6 in 10). A section's 간지 repeats its title in another look two
    pages before the heading: the heading is the one set like its level ('제1절 …' on 161, not
    the 간지 on 159 — a 경영 report, measured)."""
    by = collections.defaultdict(collections.Counter)
    for e in entries:
        if e.hit is not None and _kind(e.why) not in ("running", "words", "inner"):
            by[e.sch][look_of(body, e.hit)] += 1
    out = {}
    for sch, c in by.items():
        n = sum(c.values())
        lk, m = c.most_common(1)[0]
        if n >= 3 and m >= 0.6 * n:
            out[sch] = lk
    return out


def _chain(entries, idx, body, listing, pages, above):
    pairs = []
    for ei in idx:
        e = entries[ei]
        for (i, n, how) in e.cands + e.nears + e.alts:
            if i in listing:
                continue
            u = body.joined(i, n, how)[0][0]
            w = 1.0 - 0.001 * (PENALTY[_kind(how)] + ("-cell" in how))
            if u.i > body.toc_end:
                w += AFTER_TOC
            if e.pv is not None and pages is not None and T.same_page(e.pv, pages.of(u)["value"]):
                # a place on the TOC's own page is strong evidence: a few of them outweigh one entry
                # left out (one heading drawn as a picture made a whole 공시 매뉴얼 chain jump to the
                # overview table listing every item — measured)
                w += PAGE_CHAIN
            pairs.append((ei, i, n, how, w))
    pairs.sort(key=lambda p: (p[0], p[1]))
    best, prev = [0.0] * len(pairs), [-1] * len(pairs)
    for a in range(len(pairs)):
        best[a] = pairs[a][4]
        for b in range(a):
            if pairs[b][0] < pairs[a][0] and (pairs[b][1] < pairs[a][1] or above(body, pairs[b][1], pairs[a][1])) \
                    and best[b] + pairs[a][4] > best[a]:
                best[a], prev[a] = best[b] + pairs[a][4], b
    chosen = {}
    if pairs:
        a = max(range(len(pairs)), key=lambda k: (best[k], -pairs[k][1]))
        while a != -1:
            chosen[pairs[a][0]] = pairs[a]
            a = prev[a]
    for ei in idx:
        e = entries[ei]
        e.near = []
        if ei in chosen:
            _, i, n, how, _ = chosen[ei]
            e.hit, e.span, e.why = i, n, how
        else:
            e.hit = None
            allc = e.cands + e.nears + e.alts
            has_real = any(c[0] not in listing for c in allc)
            e.why = "order" if has_real else ("listing-only" if allc else "not-found")


def numbers_kept(entries, body):
    """{numbering scheme: whether the body's headings carry the TOC's numbers} from the anchors of
    that scheme (half or more carry the entry's number, in any form); a scheme with fewer than two
    anchors is taken as numbered."""
    by = collections.defaultdict(lambda: [0, 0])
    for e in entries:
        if e.hit is not None and e.sch:
            text = " ".join(u.spaced for u in body.units[e.hit:e.hit + e.span])
            s2, n2, _ = _scheme(text)
            by[e.sch][0] += n2 == e.num
            by[e.sch][1] += 1
    return {sch: n >= 0.5 * tot for sch, (n, tot) in by.items() if tot >= 2}


def _gaps(entries, idx, body, listing, pages, looks, numbered):
    """Entries left out, in runs between two anchors: each takes the closest heading of the gap,
    all in order and none twice (a weighted chain again, over the gap's near headings)."""
    import toc_check
    block_of = getattr(body, "block_of", {})
    used = set()
    for ei in idx:
        e = entries[ei]
        if e.hit is not None:
            used.update(range(e.hit, e.hit + e.span))
    run = []
    for ei in idx + [None]:
        # no place of its title, places out of order or each another entry's heading (each chapter
        # has its '추진체계'), only a 간지 line: the heading between the neighbours may be it
        if ei is not None and entries[ei].hit is None:
            run.append(ei)
            continue
        if run:
            lo, _ = toc_check.window(entries, run[0], body)
            _, hi = toc_check.window(entries, run[-1], body)
            pairs = []
            for ei2 in run:
                e = entries[ei2]
                for x in toc_check.off_list(toc_check.fuzzy_in(body, e, lo, hi, limit=6, used=used),
                                            e, body, pages, listing):
                    strong, sim, k, span, text = x
                    if sim == -1.0:
                        continue        # an opening-line hint, never a pair (a 간지's title line may be)
                    s = near_score(e, sim, text, numbered.get(e.sch, True), whole=strong == 2)
                    d = _page_off(e, body.units[k], pages)
                    # a so-so title far from the TOC's page is told as missing, with it as the
                    # closest text — not as a heading with its title and its page wrong (a table
                    # of voltage bands read as a TOC took rows 900 pages on — measured)
                    s += PAGE_SAME if d == 0 else -PAGE_FAR if d is not None and d > 2 else 0.0
                    if s < PAIR:
                        continue
                    if e.sch in looks:
                        s += LOOK if look_of(body, k) == looks[e.sch] else -LOOK
                    blk = block_of.get(body.units[k].i)
                    if blk is not None:
                        # a heading over a table cell or a line of text with the title's words
                        # ('소속/직위 ○○ 인더스트리 전)회장' under '1.1 ○○○ 후보자 주요 인적사항')
                        s += HEAD * (blk.head or 0.0)
                    pairs.append((ei2, k, s, x))
            pairs.sort(key=lambda p: (p[0], p[1]))
            best, prev = [0.0] * len(pairs), [-1] * len(pairs)
            for a in range(len(pairs)):
                best[a] = pairs[a][2]
                for b in range(a):
                    if pairs[b][0] < pairs[a][0] and pairs[b][1] + pairs[b][3][3] <= pairs[a][1] \
                            and best[b] + pairs[a][2] > best[a]:
                        best[a], prev[a] = best[b] + pairs[a][2], b
            if pairs:
                a = max(range(len(pairs)), key=lambda k: (best[k], -pairs[k][1]))
                while a != -1:
                    entries[pairs[a][0]].near = [pairs[a][3]]
                    a = prev[a]
            run = []
