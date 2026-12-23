"""toc_both.py - 목차 검토, 둘 다 mode: the HWP and the PDF of one book laid side by side once, letter by
letter.

The PDF breaks the HWP's paragraphs into lines, draws some of them as pictures, reads some letters as
others and prints tables in another order; the text itself runs the same way. So the two are aligned
as two long strings of letters (no spaces, marks or brackets):

  1. lines of the PDF that stand once in both are anchors, the longest run of them in order is kept;
  2. each anchor grows as far as the letters agree;
  3. between two anchors, the same again with shorter pieces.

`where(u)` then tells for any HWP paragraph where the PDF prints it — or, when it does not, between
which printed letters it should be: its sheet is known although its title is a picture there."""

import bisect
import collections
import re

import toc_text as T

PIECES = (12, 6)                # letters of an anchor: over the whole book, then between two anchors
GAP = 6000                      # a gap wider than this is not searched with the short pieces

_MARKS = re.compile(r"[\W_]")


def letters(s):
    """What is compared: folded letters and digits, no marks (a dash or dot the PDF font does not map
    to a letter would cut every line in two)."""
    return _MARKS.sub("", T.fold(s))


class Stream:
    """One document as one string of letters, and back from a letter to its unit."""

    def __init__(self, units):
        self.units, self.start, parts, n = [], [], [], 0
        for u in units:
            t = letters(u.key)
            if t:
                self.units.append(u)
                self.start.append(n)
                parts.append(t)
                n += len(t)
        self.text = "".join(parts)
        self.start.append(n)
        self.at = {u.i: k for k, u in enumerate(self.units)}

    def span(self, u):
        k = self.at.get(u.i)
        return None if k is None else (self.start[k], self.start[k + 1])

    def unit(self, x):
        """The unit letter x belongs to."""
        return self.units[max(0, min(bisect.bisect_right(self.start, x) - 1, len(self.units) - 1))]


def _rising(pairs):
    """The longest run of (h, p) pairs rising in both."""
    pairs = sorted(pairs)
    tails, last, prev = [], [], [-1] * len(pairs)
    for k, (_, p) in enumerate(pairs):
        n = bisect.bisect_left(tails, p)
        if n == len(tails):
            tails.append(p)
            last.append(k)
        else:
            tails[n], last[n] = p, k
        prev[k] = last[n - 1] if n else -1
    out, k = [], last[-1] if last else -1
    while k != -1:
        out.append(pairs[k])
        k = prev[k]
    return out[::-1]


def _anchors(H, P, h0, h1, p0, p1, n, step):
    """Pieces of n letters of P[p0:p1], one every `step` letters, that stand once in each range."""
    at = {}
    for p in step(p0, p1):
        if p + n <= p1:
            at.setdefault(P[p:p + n], p)
    seen = collections.Counter()
    found = {}
    for h in range(h0, h1 - n + 1):
        w = H[h:h + n]
        if w in at:
            seen[w] += 1
            found[w] = h
    twice = set()
    if any(c == 1 for c in seen.values()):
        count = collections.Counter()
        for p in range(p0, p1 - n + 1):
            w = P[p:p + n]
            if w in found:
                count[w] += 1
        twice = {w for w, c in count.items() if c > 1}
    return [(found[w], at[w]) for w, c in seen.items() if c == 1 and w not in twice]


def _grow(H, P, pairs, h0, h1, p0, p1):
    """Anchors grown both ways into blocks (h, p, length), in order and not over each other."""
    out = []
    hi, pi = h0, p0
    for h, p in pairs:
        if h < hi or p < pi:
            continue            # inside the block before it
        a = 0
        while h - a > hi and p - a > pi and H[h - a - 1] == P[p - a - 1]:
            a += 1
        b = 0
        while h + b < h1 and p + b < p1 and H[h + b] == P[p + b]:
            b += 1
        out.append((h - a, p - a, a + b))
        hi, pi = h + b, p + b
    return out


def _grow_each(H, P, pairs):
    """Anchors out of order, each grown on its own; blocks (h, p, length) by h, the longer one where two meet."""
    out = []
    for h, p in sorted(pairs):
        if out and h < out[-1][0] + out[-1][2] and p - h == out[-1][1] - out[-1][0]:
            continue            # the same piece of text
        a = b = 0
        while h - a > 0 and p - a > 0 and H[h - a - 1] == P[p - a - 1]:
            a += 1
        while h + b < len(H) and p + b < len(P) and H[h + b] == P[p + b]:
            b += 1
        if out and h - a < out[-1][0] + out[-1][2]:
            if a + b <= out[-1][2]:
                continue
            out.pop()
        out.append((h - a, p - a, a + b))
    return out


class Aligned:
    def __init__(self, hdoc, pdoc):
        self.H = Stream(u for u in hdoc.units if u.kind == "body")
        self.P = Stream(u for u in pdoc.units if u.kind == "body" or getattr(u, "first_run", False))
        H, P = self.H.text, self.P.text
        starts = self.P.start
        lines = lambda a, b: (s for s in starts if a <= s < b)
        found = _anchors(H, P, 0, len(H), 0, len(P), PIECES[0], lines)
        run = _rising(found)
        big = _grow(H, P, run, 0, len(H), 0, len(P))
        blocks, h, p = [], 0, 0
        for bh, bp, n in big + [(len(H), len(P), 0)]:
            if h < bh <= h + GAP and p < bp <= p + GAP:
                blocks += _grow(H, P, _rising(_anchors(H, P, h, bh, p, bp, PIECES[1], range)), h, bh, p, bp)
            if n:
                blocks.append((bh, bp, n))
            h, p = bh + n, bp + n
        self.blocks = blocks
        self.h = [b[0] for b in blocks]
        # text boxes and tables the PDF prints in another order: a piece that stands once in both is
        # that text wherever it stands
        kept = set(run)
        self.moved = _grow_each(H, P, [x for x in found if x not in kept])
        self.mh = [b[0] for b in self.moved]
        self.share = sum(b[2] for b in blocks) / max(1, min(len(H), len(P)))

    def range(self, a, b):
        """HWP letters a…b → (letters matched, their pieces [(h, p, n)], the PDF letters lo…hi the
        unmatched ones must stand between)"""
        k = max(0, bisect.bisect_right(self.h, a) - 1)
        parts, lo, hi = [], 0, len(self.P.text)
        for bh, bp, n in self.blocks[k:]:
            if bh >= b:
                hi = bp
                break
            x, y = max(a, bh), min(b, bh + n)
            if x < y:
                parts.append((x, bp + (x - bh), y - x))
            if bh + n <= a:
                lo = bp + n
        return self._near(parts, a, b), lo, hi

    def _near(self, parts, a, b):
        """The longest piece and the pieces near it, grown over the letters another piece took: the
        first digits of '142.3.4 …' stand at the end of the text before as well, the title itself a
        page on (measured)."""
        if not parts:
            return []
        m = max(range(len(parts)), key=lambda i: parts[i][2])
        i = j = m
        near = 10 + (b - a) // 2
        while i and 0 <= parts[i][1] - (parts[i - 1][1] + parts[i - 1][2]) <= near:
            i -= 1
        while j + 1 < len(parts) and 0 <= parts[j + 1][1] - (parts[j][1] + parts[j][2]) <= near:
            j += 1
        out = parts[i:j + 1]
        H, P = self.H.text, self.P.text
        h, p, n = out[0]
        while h > a and p > 0 and H[h - 1] == P[p - 1]:
            h, p, n = h - 1, p - 1, n + 1
        out[0] = (h, p, n)
        h, p, n = out[-1]
        while h + n < b and p + n < len(P) and H[h + n] == P[p + n]:
            n += 1
        out[-1] = (h, p, n)
        return out

    def where(self, us, first=None):
        """HWP units in a row (only their first `first` letters) → {share: of their letters printed,
        unit: the first PDF unit of them — or of the gap they must be in —, pages: first and last
        sheet, text: the letters printed there (from letter `at` on), letters: theirs}. None: nothing to
        go by."""
        spans = [s for s in map(self.H.span, us) if s]
        if not spans or not self.blocks:
            return None
        a, b = spans[0][0], spans[-1][1]
        if first:
            b = min(b, a + first)
        if b <= a:
            return None
        parts, lo, hi = self.range(a, b)
        got = sum(n for _, _, n in parts)
        if got < 0.5 * (b - a) and self.moved:
            for bh, bp, n in self.moved[max(0, bisect.bisect_right(self.mh, a) - 1):]:
                if bh >= b:
                    break
                x, y = max(a, bh), min(b, bh + n)
                if y - x > got:
                    parts = self._near([(x, bp + (x - bh), y - x)], a, b)
                    got = sum(n for _, _, n in parts)
        if got < 0.5 * (b - a) and b - a >= 8:
            at = self._printed_near(a, b, lo, hi)
            if at is not None:
                parts, got = [(a, at, b - a)], b - a
        P = self.P
        if got >= 0.5 * (b - a):
            (h0, p0, _), (h1, p1, n1) = parts[0], parts[-1]
            x, y = p0, p1 + n1
            lo, hi = max(0, p0 - (h0 - a)), min(len(P.text), y + (b - (h1 + n1)))
        else:
            x, y = lo, hi
            k = bisect.bisect_left(P.start, lo)
            if k < len(P.units) and P.start[k] < hi:
                x = P.start[k]                  # the gap starts at the end of the line before
        u, v = P.unit(x), P.unit(max(x, y - 1))
        return {"share": got / (b - a), "unit": u, "pages": (u.page, v.page), "gap": hi - lo, "at": lo,
                "text": P.text[lo:hi] if hi - lo <= 400 else "", "letters": self.H.text[a:b], "span": (x, max(x + 1, y))}

    def _printed_near(self, a, b, lo, hi):
        """Where the PDF prints the HWP letters a…b (a heading in a floating table, met in another order; its
        text twice in the book, the TOC and here) within two sheets of the gap lo…hi: a line, no TOC line and no
        running head, opens with them, its number before them at most. None if there is no such line."""
        P, want, best = self.P, self.H.text[a:b], None
        p0, p1 = P.unit(lo).page - 2, P.unit(max(lo, hi - 1)).page + 2
        x = P.text.find(want, P.start[self._sheet(p0)])
        while x >= 0:
            u = P.unit(x)
            if u.page > p1:
                break
            if not u.toc and u.kind != "running" and x - P.span(u)[0] <= 3:
                far = max(lo - x, x - hi, 0)
                if best is None or far < best[0]:
                    best = (far, x)
            x = P.text.find(want, x + 1)
        return best[1] if best else None

    def _sheet(self, page):
        """The first unit of the PDF stream on this sheet or after it"""
        if "_pages" not in self.__dict__:
            self._pages = [u.page for u in self.P.units]
        return min(bisect.bisect_left(self._pages, page), len(self.P.units) - 1)

    def lines(self, w):
        """The PDF units of a place"""
        x, y = w["span"]
        i = bisect.bisect_right(self.P.start, x) - 1
        j = bisect.bisect_left(self.P.start, y)
        return self.P.units[max(0, i):max(i + 1, j)]

    def same_line(self, us):
        """Does the PDF print these HWP units with the same letters — the same digits in the same order,
        the same letters (a chapter's number box before or after its title)?"""
        w = self.where(us)
        if w is None:
            return False
        if w["share"] == 1:
            return True
        cut = lambda t: (re.sub(r"\D", "", t), collections.Counter(re.sub(r"\d", "", t)))
        return w["share"] >= 0.5 and cut(w["text"]) == cut(w["letters"])

    def in_hwp(self, us):
        """Do all letters of these PDF units stand in the HWP, at the place of the alignment?"""
        if "_ps" not in self.__dict__:
            bs = sorted((p, n) for _, p, n in self.blocks + self.moved)
            self._ps, self._pe, top = [p for p, _ in bs], [], 0
            for p, n in bs:
                top = max(top, p + n)
                self._pe.append(top)
        for u in us:
            s = self.P.span(u)
            if s is None:
                continue
            x = s[0]
            while x < s[1]:
                k = bisect.bisect_right(self._ps, x) - 1
                if k < 0 or self._pe[k] <= x:
                    return False
                x = self._pe[k]
        return True
