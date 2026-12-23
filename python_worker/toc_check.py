"""목차 검토 — `hwp_worker.exe --toc-check <job.json>`.

job: {"hwp": path or "", "pdf": path or ""}. Prints NDJSON: progress, hwpPid (the 한글
we started, so 취소 can kill it), and one `result` with the summary, the findings
(doubts only) and the requests for the other format.

Rules and measured facts: docs/modules/toc-check.md. The short version:
  * report only doubts, each with a reason and the place (owner's rule);
  * every uncertainty resolves toward reporting;
  * the text comparison is a whitelist (toc_text);
  * HWP pages come from the page 한글 draws the text on (toc_pages), PDF pages from
    the printed page labels; with both, the PDF is what gets printed.
"""

import bisect
import collections
import functools
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time

import toc_align
import toc_blocks
import toc_both
import toc_find
import toc_text as T


_out_lock = threading.Lock()


def emit(obj):
    # UTF-8 bytes, not sys.stdout.write: a frozen exe's stdout is the console code page (cp949).
    # Locked: the 한글 scan thread reports progress and its PID too.
    text = json.dumps(obj, ensure_ascii=False)
    # any UTF-16 half left in a text (pairs joined, a lone one as U+FFFD): a surrogate cannot be
    # written as UTF-8 and would lose the whole result
    text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    line = text.encode("utf-8") + b"\n"
    with _out_lock:
        sys.stdout.buffer.write(line)
        sys.stdout.buffer.flush()


def progress(stage, text, pct=None):
    emit({"event": "progress", "stage": stage, "text": text, "pct": pct})


# ═══════════════════════ pages ═══════════════════════

class Pages:
    """Where a unit of the primary document is printed. Sources: PDF printed labels
    (the print truth) and 한글's drawn page. Each answer says whether it is sure."""

    def __init__(self, doc, hangul=None, pdf=None, pdfmap=None, hangul_name=""):
        self.doc = doc
        self.hangul = hangul          # unit.i → (printed, physical)
        self.pdf = pdf                # PDF Doc used for pages (the primary itself in PDF mode)
        self.pdfmap = pdfmap or {}    # HWP unit.i → PDF unit (combined mode)
        self.hangul_name = hangul_name
        self._hg_pages = None
        self.total = None           # 한글's sheet count (pictures-only pages at the end too)
        self.aligned = None           # toc_both.Aligned (combined mode): HWP letters ↔ PDF letters
        self.printed = {}             # combined mode: printed_at(PDF)
        self.pdf_told = {}

    def map_span(self, us, hbody):
        """A heading of several HWP boxes (number box + title box) that the PDF prints as one
        line: pair the joined text, by the same counting rule as map_to_pdf."""
        if self.pdf is None or self.doc.fmt == "pdf" or len(us) < 2:
            return
        big = max(us, key=lambda u: len(u.key))
        if self.aligned is not None and big.i in self.pdfmap and len(big.key) > 4:
            # the number box after its title in the HWP, its letters met again on the next page: with the title
            for u in us:
                if len(u.key) <= 4:
                    self.pdfmap[u.i] = self.pdfmap[big.i]
        if any(u.i in self.pdfmap for u in us):
            return
        w = self.aligned.where(us) if self.aligned is not None else None
        if w is not None and w["share"] == 1:
            for u in us:
                self.pdfmap[u.i] = w["unit"]
            return
        if getattr(self, "_pbody", None) is None:
            self._pbody = Body(self.pdf)
            self._pbody.set_units([u for u in self.pdf.units if u.kind == "body" and u.key])
        key = "".join(u.key for u in us)
        pcs = [i for i, n, how in self._pbody.exact(key) if not how]
        hs = [i for i, n, how in hbody.exact(key) if not how]
        k = hbody.pos.get(us[0].i)
        if pcs and len(pcs) == len(hs) and k in hs:
            for u in us:
                self.pdfmap[u.i] = self._pbody.units[pcs[hs.index(k)]]

    def map_lead(self, u, key, hbody):
        """A heading that opens its paragraph ('제1조(목적) 이 법은 …'): the PDF line that opens
        with the same heading — k-th such paragraph ↔ k-th such line, counts equal."""
        if self.pdf is None or self.doc.fmt == "pdf" or u.i in self.pdfmap or not key:
            return
        if self.aligned is not None:
            w = self.aligned.where([u], first=len(toc_both.letters(key)))
            if w is not None and w["share"] == 1:
                self.pdfmap[u.i] = w["unit"]
                return
        if getattr(self, "_pbody", None) is None:
            self._pbody = Body(self.pdf)
            self._pbody.set_units([x for x in self.pdf.units if x.kind == "body" and x.key])
        pb = self._pbody

        def opens(b, art):
            i2, _ = b.index["key"]
            # not the TOC's own line ('제5조(…) ·········6' opens with the key too — measured)
            return sorted({j for j in i2.get(key[:2], []) if not b.units[j].toc
                           and ((len(b.keys[j]) > len(key) and b.keys[j].startswith(key)) or (art and b.lead_at(j, key)))})
        pcs, hs = opens(pb, True), opens(hbody, False)
        k = hbody.pos.get(u.i)
        if pcs and len(pcs) == len(hs) and k in hs:
            self.pdfmap[u.i] = pb.units[pcs[hs.index(k)]]

    def _pdf_unit(self, u):
        if self.doc.fmt == "pdf":
            return u
        return self.pdfmap.get(u.i)

    def _around(self, pi):
        """The printed numbers nearest to an unnumbered PDF page, up to three sheets away: ((sheet, label) before or
        None, (sheet, label) after or None)."""
        lb, how = self.pdf.labels, self.pdf.how
        seen = lambda ks: next(((k, lb[k]) for k in ks if how[k] == "seen" and lb[k] is not None), None)
        return seen(range(pi - 1, max(-1, pi - 4), -1)), seen(range(pi + 1, min(len(lb), pi + 4)))

    def uncounted(self, u):
        """The numbers printed before and after an unnumbered page the numbering does not count ('- 62 -', a
        chapter's 간지, '- 63 -'): the TOC may name either. () for any other page."""
        pu = self._pdf_unit(u)
        if pu is None or self.pdf is None or self.pdf.labels is None or self.pdf.how[pu.page] in ("seen", "sandwich"):
            return ()
        a, b = self._around(pu.page)
        if a is None or b is None or a[1][0] != b[1][0] or not 0 <= b[1][1] - a[1][1] < b[0] - a[0]:
            return ()
        return a[1], b[1]

    def _counts_with(self, pi, n):
        """한글's number n for an unnumbered PDF page goes on from the numbers printed around it (or none is near)."""
        near = [x for x in self._around(pi) if x is not None and x[1][0] == "a"]
        return not near or any(x[1][1] - n == x[0] - pi for x in near)

    def of(self, u):
        """{'value': ('a'|'r'|'n', n) or None, 'text', 'phys', 'src', 'sure', 'why', 'alt'}"""
        out = {"value": None, "text": "?", "phys": None, "src": "", "sure": False, "why": "", "alt": None}
        pu = self._pdf_unit(u)
        hg = self.hangul.get(u.i) if self.hangul else None
        if pu is not None and self.pdf is not None and self.pdf.labels is not None:
            lab, how = self.pdf.labels[pu.page], self.pdf.how[pu.page]
            if hg is not None and how not in ("seen", "sandwich") and self._counts_with(pu.page, hg[0]):
                # the PDF page number is not printed as text there (or only guessed): 한글's
                # drawn page is the better witness; the PDF page stays as the place to look.
                # Not where it counts otherwise than the print does right there (a cover counted in)
                out.update(value=("n", hg[0]), text=str(hg[0]), phys=hg[1], src="한글", sure=True,
                           alt={"value": None, "text": "?", "phys": pu.page + 1, "src": "PDF"})
                return out
            out.update(value=lab, text=T.page_text(lab), phys=pu.page + 1, src="PDF", sure=how in ("seen", "sandwich"))
            if lab is None:
                out["why"] = "PDF에서 이 쪽의 쪽번호를 찾지 못함"
            elif not out["sure"]:
                out["why"] = "PDF에서 이 쪽의 쪽번호가 보이지 않아 앞뒤 쪽 번호로 추정함"
            if hg is not None:
                out["alt"] = {"value": ("n", hg[0]), "text": str(hg[0]), "phys": hg[1], "src": "한글"}
            return out
        if hg is not None:
            out.update(value=("n", hg[0]), text=str(hg[0]), phys=hg[1], src="한글", sure=True)
            return out
        if self.doc.fmt != "pdf" and self.hangul is None:
            out["why"] = "한글로 쪽을 확인하지 못함"
        elif self.doc.fmt != "pdf":
            out["why"] = "한글이 그린 쪽과 이 문단을 짝지을 수 없음"
        return out


def printed_on(pages, e):
    """The PDF page printed e.pv holds the entry's words on some line(s), decoration aside —
    a 간지 the HWP body does not have as text (its 바탕쪽, a picture: '개인정보 보호법령' /
    '2단비교표' / '｜법-시행령｜' on page 5 for '… 2단비교표(법-시행령) … 5', the table's
    title on page 20 — 법령집, measured). → the PDF page (1-based) or None."""
    pdf = pages.pdf
    if pdf is None or getattr(pdf, "labels", None) is None or e.pv is None:
        return None
    wants = {DECOR.sub("", x) for x in (e.key, e.core or "", toc_find.bare(e.title)[1])}
    wants = [w for w in wants if len(w) >= 4]
    if not wants:
        return None
    for pi, lab in enumerate(pdf.labels):
        if lab is None or not T.same_page(lab, e.pv):
            continue
        keys = [DECOR.sub("", T.key(ln.text)) for ln in pdf.pages[pi]["lines"]]
        for a in range(len(keys)):
            acc = ""
            for b in range(a, min(a + 6, len(keys))):
                acc += keys[b]
                if acc in wants:
                    return pi + 1
                if not any(w.startswith(acc) for w in wants):
                    break
    return None


def textless(pages, pv):
    """Is the printed page pv a page without body text (a picture page)? True / False / None
    (cannot tell). PDF: the pages printed pv have (almost) no body characters. 한글 only: no
    paragraph of the body starts on a page printed pv."""
    if pv is None:
        return None
    pdf = pages.pdf
    if pdf is not None and pdf.labels is not None and pdf.info.get("page_chars"):
        pis = [pi for pi, lab in enumerate(pdf.labels) if lab is not None and T.same_page(pv, lab)]
        if pis:
            return all(pdf.info["page_chars"][pi] < 15 for pi in pis)
        # the PDF does not say which page is printed pv (numbers drawn as pictures): ask 한글
    if pages.hangul:
        if pages._hg_pages is None:
            # body pages only: the front matter has its own printed 3 (the TOC page itself)
            end = front_toc_end(pages.doc)
            pages._hg_pages = {pages.hangul[u.i][0] for u in pages.doc.units
                               if u.i > end and u.kind == "body" and len(u.key) >= 2 and u.i in pages.hangul}
        if not pages._hg_pages or pv[1] > last_drawn(pages):
            return None
        return pv[1] not in pages._hg_pages
    return None


def blank_page(pages, pv):
    """Is the page printed pv a blank one (nothing drawn on it but a running head)? Only a PDF can tell."""
    pdf = pages.pdf
    if pv is None or pdf is None or pdf.labels is None:
        return False
    pis = [pi for pi, lab in enumerate(pdf.labels) if lab is not None and T.same_page(pv, lab)]
    return bool(pis) and all(pi in (pdf.info.get("blank") or ()) for pi in pis)


def two_on(pv, at):
    """Is the page `at` two pages after the TOC's? (한글 does not say which kind of figure it prints: "n")"""
    return at is not None and (pv[0] == at[0] or {pv[0], at[0]} == {"a", "n"}) and at[1] - pv[1] == 2


def divider_before(pages, u, pv, at):
    """Is pv a 간지 (a few letters only), its back blank, and the title u on the page after them, `at`? By sheets: a
    leaflet of eight pages has too few numbers to number them all."""
    pdf, pu = pages.pdf, u if pages.doc.fmt == "pdf" else pages.pdfmap.get(u.i)
    if not two_on(pv, at) or pdf is None or pu is None or pu.page < 2 \
            or pu.page - 1 not in (pdf.info.get("blank") or ()):
        return False
    return 1 <= sum(len(T.key(x.text)) for x in pdf.pages[pu.page - 2]["lines"]) <= 40


def unreadable(pages, pv):
    """Is the page printed pv one whose letters cannot be read (a font without a letter table: control
    characters where the letters should be)? Such a page's headings are not missing — 20 false
    '본문에 없는 제목' on one report, measured."""
    pdf = pages.pdf
    if pv is None or pdf is None or pdf.labels is None or not getattr(pdf, "pages", None):
        return False
    share = pages.__dict__.setdefault("_unread", {})
    pis = [pi for pi, lab in enumerate(pdf.labels) if lab is not None and T.same_page(pv, lab)]
    for pi in pis:
        if pi not in share:
            t = "".join(T.visible(x.text) for x in pdf.pages[pi]["lines"])
            t = re.sub(r"\s", "", t)
            share[pi] = len(_UNREAD.findall(t)) / len(t) if len(t) >= 15 else 0.0
    return bool(pis) and all(share[pi] >= 0.15 for pi in pis)


_UNREAD = re.compile(r"[\x01-\x08\x0e-\x1f\ufffd]")


def last_drawn(pages):
    """The last page number 한글 counts: that of the last paragraph's page, and of the sheets after it
    that hold no paragraph (papers put in as pictures)."""
    last = max(v[0] for v in pages.hangul.values())
    n, sheet = max(pages.hangul.values(), key=lambda v: (v[1] or 0, v[0]))[:2]
    return max(last, n + pages.total - sheet) if pages.total and sheet and pages.total > sheet else last


def last_printed(pages):
    """The last printed page number of the document (arabic), or None: the PDF's printed
    labels when it has any, else 한글's drawn pages."""
    if pages is None:
        return None
    pdf = pages.pdf
    if pdf is not None and pdf.labels is not None:
        seen = [lab[1] for lab, how in zip(pdf.labels, pdf.how) if lab and lab[0] == "a" and how in ("seen", "sandwich")]
        if seen:
            return max(seen)
    if pages.hangul:
        return last_drawn(pages)
    if pdf is not None and pdf.labels:
        return len(pdf.labels)          # no printed number anywhere: a page past the last sheet is past it
    return None


def loc(u, pages, text=None):
    """A place a person can go to: printed page, physical page, where, the text."""
    if u is None:
        return None
    p = pages.of(u)
    d = {"text": text if text is not None else u.spaced, "page": p["text"], "phys": p["phys"], "src": p["src"],
         "sure": p["sure"], "where": u.where or ""}
    if p.get("alt"):
        d["alt"] = {"page": p["alt"]["text"], "phys": p["alt"]["phys"], "src": p["alt"]["src"]}
    return d


# ═══════════════════════ matching ═══════════════════════

def front_toc_end(doc):
    """The last unit of the TOC at the front. Chapter mini-TOCs with page numbers later in
    the book (on 간지) are entries too, but the body starts after the first TOC: a run of
    more than 80 body lines between two TOC lines ends it."""
    last, gap = -1, 0
    for u in doc.units:
        if u.toc:
            if last >= 0 and gap > 80:
                break
            last, gap = u.i, 0
        elif last >= 0 and u.kind == "body" and u.key:
            gap += 1
    return last


_FIELD_LEAD = re.compile(r"^[\s\ue000-\ue002\ue005-\ue01f]*\ue003([^\ue003\ue004]+)\ue004(.*)$", re.S)
# a law's amendment note after a heading ('제27조 삭제 <2024. 5. 1.>', '… 기준 <개정 2011. 5. 9.>',
# '[본조신설 2019. 12. 30.]'): history, never in a TOC — a date in brackets, nothing else
_DATE = r"\d{4}\s*\.\s*\d{1,2}\s*\.(?:\s*\d{1,2}\s*\.?)?"
_AMEND_TAIL = re.compile(rf"(?:\s*[<\[〈]\s*(?:(?:개정|신설|삭제|본조신설|전문개정|제목개정|타법개정|일부개정|시행일)\s*)?"
                         rf"(?:(?:법률|대통령령|총리령|[가-힣]{{1,8}}부령|[가-힣]{{1,12}}고시|[가-힣]{{1,12}}훈령)?\s*제\s*[\d-]+\s*호\s*,\s*)?"
                         rf"{_DATE}(?:\s*,\s*{_DATE})*\s*[>\]〉])+\s*$")


_ID_BOX = re.compile(r"[A-Z]{2,6}[-‐–_]?\d{1,4}(?:[-.]\d{1,3})?")


# numbering made of digits only: a number of one may be compared with a number of another
_NUMERIC = {"dec", "절", "항", "목", "번호"}


class Body:
    """The units a heading can be: body text, not TOC lines, not running heads, not
    notes, not hidden."""

    def __init__(self, doc):
        # (PDF: the first page of a repeated line too — a weak place, see find_candidates)
        self.set_units([u for u in doc.units if u.key and not u.toc and (u.kind == "body" or u.first_run)])
        self._sch = {}
        self.toc_end = front_toc_end(doc)
        self.pdf_pages = doc.pages if doc.fmt == "pdf" else None

    def set_units(self, units):
        self.units = units
        self._fz = {}
        self.pos = {u.i: k for k, u in enumerate(units)}
        self.keys = [u.key for u in units]
        self.fkeys = [T.fold(u.key) for u in units]
        self.dkeys = [DECOR.sub("", u.key) for u in units]
        # HWP: a heading marked by a field at a paragraph's start ('[field]제1조(목적)[/field] 이 법은
        # …' — 한글 차례 표시, what the TOC was made from; 규정집, measured): key → positions
        self.leads, self.lead_text, self._lead_cut = collections.defaultdict(list), {}, {}
        self.notes = set()          # leads that are a heading with an amendment note: heading look
        for k, u in enumerate(units):
            m = _FIELD_LEAD.match(u.raw or "")
            if m and T.key(m.group(1)) and T.key(m.group(2)):
                self.leads[T.key(m.group(1))].append(k)
                self.lead_text[k] = m.group(1)
                continue
            vis = T.visible(u.raw or "")
            m = _AMEND_TAIL.search(vis)
            if m and m.start() > 0 and T.key(vis[:m.start()]):
                self.leads[T.key(vis[:m.start()])].append(k)
                self.lead_text[k] = vis[:m.start()].strip()
                self.notes.add(k)
        # PDF: a line holding several table cells (same baseline): where a wide gap splits it
        # ('2. 비급여 관리 필요   ○○총괄과 ○○○과장' — a 질의답변서, measured)
        self.gaps, self._cell_text, self.heads = {}, {}, {}
        for k, u in enumerate(units):
            ln = getattr(u, "line", None)
            if ln is None or not getattr(ln, "xs", None):
                continue
            xs = [x for x in ln.xs if not x[0].isspace()]
            if len(xs) != len(u.key) or len(xs) < 3:
                continue
            g = [xs[n][1] - xs[n - 1][2] for n in range(1, len(xs))]
            # a gap of 1.5 em, or of 1 em in a line whose other gaps are all far narrower (a big
            # title font set tight: '요약 | 시정 역점사업 추진 (…)' at 18pt, gap 1.1 em — measured)
            cuts = [n for n in range(1, len(xs)) if g[n - 1] > 1.5 * ln.size or
                    (g[n - 1] > 1.0 * ln.size and g[n - 1] > 1.8 * max(g[:n - 1] + g[n:]))]
            if cuts:
                self.gaps[k] = cuts
            # a label cell in front of a heading on its line ('단위목표①   고유사업 강화 (…)',
            # '평가내용②   혁신성과 과제 목표의 도전성' — a 성과보고서's boxed labels, measured): the
            # first wide gap within 8 characters, wider than every word gap after it
            if len(xs) >= 4:
                for n in range(1, min(9, len(xs) - 1)):
                    if g[n - 1] > 1.0 * ln.size:
                        if g[n - 1] > 1.6 * max(g[n:]):
                            label = "".join(x[0] for x in ln.xs[:ln.xs.index(xs[n])]).strip()
                            rest = "".join(x[0] for x in ln.xs[ln.xs.index(xs[n]):]).strip()
                            s3 = T.scheme(rest)
                            self.heads[k] = (label, rest, T.key(rest), s3[2] if s3[0] else "")
                        break
        self.index = {}
        for name, keys in (("key", self.keys), ("fold", self.fkeys), ("decor", self.dkeys)):
            i2, i1 = collections.defaultdict(list), collections.defaultdict(list)
            for k, x in enumerate(keys):
                (i2[x[:2]] if len(x) >= 2 else i1[x]).append(k)
            self.index[name] = (i2, i1)

    def scheme(self, k):
        if k not in self._sch:
            self._sch[k] = T.scheme(self.units[k].text)
        return self._sch[k]

    def numonly(self, k):
        if ("n", k) not in self._sch:
            self._sch[("n", k)] = T.numbering_only(self.units[k].text)
        return self._sch[("n", k)]

    def prefix(self, k):
        """A heading number or a label ('참고') in its own box, joined to the next box."""
        if ("p", k) not in self._sch:
            # or an ID code in its own box ('SFR-001' | '임상시험 실시기관 체험하기' — measured)
            self._sch[("p", k)] = self.numonly(k) or T.label_only(self.units[k].text) or \
                bool(_ID_BOX.fullmatch(self.units[k].key))
        return self._sch[("p", k)]

    def wraps(self, k):
        """Unit k+1 is the next line of the heading on unit k ('16-1. 임원 및 사무직 명단 - 성명, …
        입사일 및' / '주요 경력' — a 국정감사 book, measured): PDF lines of one box, look and page,
        right below (under 0.6 em apart, not left of it), no number of their own, unit k ending
        no sentence. HWP: a paragraph is a whole heading."""
        if ("w", k) not in self._sch:
            ok = False
            if k + 1 < len(self.units):
                a, b = self.units[k], self.units[k + 1]
                la, lb = getattr(a, "line", None), getattr(b, "line", None)
                ok = (la is not None and lb is not None and a.container == b.container and a.style == b.style
                      and a.page == b.page and b.kind != "running" and not self.scheme(k + 1)[0]
                      and not _SENTENCE_END.search(a.text)
                      and getattr(la, "frame", 0) == getattr(lb, "frame", 0)
                      and 0 <= la.y0 - lb.y1 <= 0.6 * la.size and la.x0 - 2 <= lb.x0 <= la.x0 + 3 * la.size)
            self._sch[("w", k)] = ok
        return self._sch[("w", k)]

    def run_end(self, k, most=6):
        """The last line of the heading that starts or goes on at unit k (k itself if none wraps)."""
        n = 0
        while n < most and self.wraps(k):
            k += 1
            n += 1
        return k

    def exact(self, target, max_join=6, fold=False):
        """[(position, n units, how)] where 1..6 consecutive units of one container spell
        target (a 간지 title at 44 pt runs over 4–5 PDF lines: '전략과제 2' / '스크랩고도화를' /
        '위한' / '2차연소기반' / '하이퍼전로 기술' — measured; only text that spells it exactly). A unit that is only a heading number ('제1절', '01') may sit in another box
        than its title, before it or — on some 간지 — after it (how 'rev').
        fold=True: target is a T.fold() key and units are compared folded (near-equal);
        fold="decor": brackets / dots / bullets taken out of both (DECOR)."""
        if not target:
            return []
        mode = "decor" if fold == "decor" else ("fold" if fold else "key")
        i2, i1 = self.index[mode]
        K = {"key": self.keys, "fold": self.fkeys, "decor": self.dkeys}[mode]
        starts = list(i2.get(target[:2], [])) + list(i1.get(target[:1], []))
        out = []
        U = self.units
        for i in sorted(set(starts)):
            acc, cont = "", U[i].container
            for k in range(max_join):
                j = i + k
                if j >= len(U):
                    break
                if k == 1 and self.prefix(i):
                    cont = U[j].container          # number / label box + title box
                elif k and U[j].container != cont:
                    break
                if j in self.gaps and target.startswith(acc):
                    # the heading ends at a cell border of this line: the rest is another cell
                    # (decor: only where no bracket/dot was taken out before the border)
                    n = len(target) - len(acc)
                    if n in self.gaps[j] and K[j][:n] == target[len(acc):] and \
                            (mode != "decor" or self.keys[j][:n] == K[j][:n]):
                        out.append((i, k + 1, "cell"))
                        self._cell_text[(i, k + 1)] = (n, j)
                        break
                acc += K[j]
                if acc == target:
                    out.append((i, k + 1, ""))
                    break
                if not target.startswith(acc):
                    break
            if i > 0 and self.numonly(i) and len(K[i]) < len(target) and target.startswith(K[i]) \
                    and K[i - 1] == target[len(K[i]):]:
                out.append((i - 1, 2, "rev"))       # title box, then its number box
        return out

    def lead_at(self, i, target, max_join=3, fold=False):
        """A heading that opens a paragraph: the units from i (1..max_join, one container) whose
        text starts with target and runs on; → (n units, heading text) or None. HWP: the
        field-marked start; else only a legal article ('제N조(…)' — its ')' ends the title).
        fold=True: compared T.fold()ed — equal but for punctuation (a near place, never a pass)."""
        F = T.fold if fold else (lambda x: x)
        tgt = F(target)

        def cut(text):
            # the shortest start of text whose (folded) key is the target
            if not F(T.key(text)).startswith(tgt):
                return None
            for n in range(len(tgt), len(text) + 1):
                if F(T.key(text[:n])) == tgt:
                    return text[:n]
            return None
        if i in self.lead_text:
            if F(T.key(self.lead_text[i])) == tgt:
                return 1, self.lead_text[i]
            if i not in self.notes:
                return None
            # a note after an article's text ('제2조(정의) 이 법에서 … 같다. <개정 2022. 1. 6.>'): the article rule
        if not (target.endswith(")") and T.scheme(target)[0] == "조"):
            return None
        acc, txt, U, K = "", "", self.units, (self.fkeys if fold else self.keys)
        for k in range(max_join):
            j = i + k
            if j >= len(U) or (k and U[j].container != U[i].container):
                return None
            acc += K[j]
            txt = (txt + " " + U[j].spaced) if k else U[j].spaced
            if acc == tgt:
                # the heading fills its paragraphs: a plain heading, not one opening a paragraph
                # ('제55조 (삭제)' then '제55조의2 (삭제)' — measured)
                return None
            if len(acc) > len(tgt) and acc.startswith(tgt):
                head = cut(txt)
                return (k + 1, head) if head else None
            if not tgt.startswith(acc):
                return None
        return None

    def leads_of(self, target, fold=False):
        """[(position, n units, 'lead')] for lead_at. fold=True: equal but for punctuation
        ('제5조의3(시･도 …)' in a TOC, '시ㆍ도' in the article — 법령집, measured) → 'near-lead'."""
        if not target:
            return []
        how = "near-lead" if fold else "lead"
        if fold:
            if not hasattr(self, "_fleads"):
                self._fleads = collections.defaultdict(list)
                for kk, ks in self.leads.items():
                    self._fleads[T.fold(kk)] += ks
            out = [(k, 1, how) for k in self._fleads.get(T.fold(target), [])]
        else:
            out = [(k, 1, how) for k in self.leads.get(target, [])]
        if target.endswith(")") and T.scheme(target)[0] == "조":
            seen = {k for k, _, _ in out}
            i2, i1 = self.index["fold" if fold else "key"]
            for i in sorted(set(i2.get((T.fold(target) if fold else target)[:2], []))):
                if i not in seen and (i not in self.lead_text or i in self.notes):
                    r = self.lead_at(i, target, fold=fold)
                    if r:
                        out.append((i, r[0], how))
                        self._lead_cut[(i, r[0])] = r[1]
        return sorted(out)

    def cell_text(self, j, n):
        """The first n visible characters of PDF line j, spaces kept (the first cell(s))."""
        xs = self.units[j].line.xs
        cnt, cut = 0, len(xs)
        for m, x in enumerate(xs):
            if not x[0].isspace():
                cnt += 1
                if cnt == n:
                    cut = m + 1
                    break
        return "".join(x[0] for x in xs[:cut]).strip()

    def joined(self, i, span, how=""):
        """The units of a heading in reading order of the heading (number first). A heading
        that opens a paragraph ('lead'): one unit standing for the heading's own text."""
        us = self.units[i:i + span]
        if "lead" in how:
            u = copy.copy(us[0])
            # the article rule's cut first: a line with a note has a lead_text that runs on
            text = self._lead_cut.get((i, span)) or self.lead_text.get(i) or " ".join(x.spaced for x in us)
            u.raw = text
            u.set_text(text)
            return [u], T.spaced(text)
        if how == "label" and i in self.heads:
            u = copy.copy(us[0])
            u.raw = self.heads[i][1]
            u.set_text(u.raw)
            u.label = self.heads[i][0]
            return [u], T.spaced(u.raw)
        if "cell" in how and (i, span) in self._cell_text:
            n, j = self._cell_text[(i, span)]
            last = copy.copy(self.units[j])
            text = self.cell_text(j, n)
            last.raw = text
            last.set_text(text)
            us = us[:-1] + [last]
        if "rev" in how:
            us = [us[-1]] + us[:-1]
        return us, " ".join(u.spaced for u in us)


# a TOC line for a run of repealed articles ('제48조의2 ~ 제48조의6 삭제' — the law itself has
# '제48조의2 삭제 <2023. 9. 12.>' … '제48조의6 삭제 <…>' one by one; 법령집, measured)
_RANGE = re.compile(r"^(제(\d+)조(?:의(\d+))?)[~∼～\-–—]+(제(\d+)조(?:의(\d+))?)(삭제|\(삭제\))$")


def range_candidates(e, body, m):
    """e.cands for a range entry: the first article of the run, as 'range'; e.range_miss[(i, n)]:
    the articles of the run not found as repealed after it, in order (the last one included)."""
    first, b1, s1, last, b2, s2, tail = m.groups()
    if b1 == b2 and s2:
        names = [f"제{b1}조" + (f"의{k}" if k > 1 else "") for k in range(int(s1 or 1), int(s2) + 1)]
    elif not s1 and not s2 and int(b1) < int(b2):
        names = [f"제{k}조" for k in range(int(b1), int(b2) + 1)]
    else:
        names = [first, last]
    if len(names) > 60:
        names = [first, last]

    def places(name):
        k = name + tail
        return sorted({i for i, n, how in body.exact(k) + body.leads_of(k) if how in ("", "lead")})
    at = [places(nm) for nm in names]
    e.range_miss = {}
    for i in at[0]:
        hows = [h for x, n, h in body.exact(names[0] + tail) + body.leads_of(names[0] + tail) if x == i and h in ("", "lead")]
        how = "range" + ("-lead" if hows and hows[0] == "lead" else "")
        prev, miss, got = i, [], []
        for nm, ps in zip(names[1:], at[1:]):
            nxt = [x for x in ps if x > prev]
            if nxt:
                prev = nxt[0]
                got.append(prev)
            else:
                miss.append(nm)
        e.cands.append((i, 1, how))
        e.range_miss[(i, 1)] = miss
        e.range_at[(i, 1)] = got          # the run's other articles: listed by this line


def find_candidates(entries, body):
    """e.cands: the exact text. e.nears: equal but for punctuation / symbol characters
    ('·' ↔ a symbol-font dot) — a location, never a pass (classify_near judges them).
    e.alts: the numbering written another way ('form'), with near title 'form-near'."""
    tails = collections.defaultdict(list)       # last letter of a line → the lines (30,000 in a big book)
    for k, fk in enumerate(body.fkeys):
        tails[fk[-1:]].append(k)
    for e in entries:
        e.on_page = set()       # places that count only on the page the TOC names (keep_on_page)
        e.cands = body.exact(e.key)
        # a heading that opens its paragraph: the HWP field around it, or a legal article's
        # '(…)' — as sure as a heading of its own (규정집: every 제N조 is one)
        e.cands += [c for c in body.leads_of(e.key) if (c[0], c[1]) not in {(i, n) for i, n, _ in e.cands}]
        m = _RANGE.match(e.key)
        if m and not e.cands:
            range_candidates(e, body, m)
        seen = {(i, n) for i, n, _ in e.cands}
        e.nears = [(i, n, "near" + ("-rev" if "rev" in how else "") + ("-cell" if "cell" in how else ""))
                   for i, n, how in body.exact(T.fold(e.key), fold=True) if (i, n) not in seen]
        seen |= {(i, n) for i, n, _ in e.nears}
        e.nears += [c for c in body.leads_of(e.key, fold=True) if (c[0], c[1]) not in seen]
        alt = []
        if e.sch and e.core:
            # numbering written another way ('제1절 개요' ↔ '1. 개요'): same number and title,
            # the number possibly in its own box before or after the title
            fcore = T.fold(e.core)
            core_hits = [(i, n, how, "form") for i, n, how in body.exact(e.core)]
            core_seen = {(i, n) for i, n, _, _ in core_hits}
            core_hits += [(i, n, how, "form-near") for i, n, how in body.exact(fcore, fold=True)
                          if (i, n) not in core_seen]
            for i, n, how, kind in core_hits:
                if "rev" in how:
                    continue
                before = i > 0 and body.numonly(i - 1)
                if before and body.scheme(i - 1)[1] == e.num:
                    alt.append((i - 1, n + 1, kind))
                    continue
                j = i + n
                after = j < len(body.units) and body.numonly(j)
                if after and body.scheme(j)[1] == e.num:
                    alt.append((i, n + 1, kind + "-rev"))
                    continue
                if kind == "form" and len(e.core) >= 2 and not before and not after and not body.scheme(i)[0]:
                    # the title alone: its number is not text here (한글 자동 번호, a picture,
                    # a separate drawing) — a doubt to look at, never a pass
                    alt.append((i, n, "form-bare"))
            dcore = DECOR.sub("", e.core)
            for i, n, how in (body.exact(dcore, fold="decor") if len(dcore) >= 3 else []):
                # … inside brackets of its own ('3. 회의 순서' ↔ '【 회의 순서 】')
                if how or (i, n) in core_seen or body.scheme(i)[0] or body.units[i].kind == "running" \
                        or (i > 0 and body.numonly(i - 1)) or (i + n < len(body.units) and body.numonly(i + n)):
                    continue
                if (i, n) not in {(x[0], x[1]) for x in alt}:
                    alt.append((i, n, "form-bare"))
                    e.on_page.add((i, n))
            for k in tails.get(fcore[-1:], ()):
                u = body.units[k]
                if body.fkeys[k].endswith(fcore) and len(u.key) <= len(e.core) + 12 and u.key != e.key:
                    s2, n2, c2 = body.scheme(k)
                    if s2 and n2 == e.num and T.fold(c2) == fcore:
                        alt.append((k, 1, "form" if c2 == e.core else "form-near"))
        if not e.sch:
            # a number no numbering form covers ('01 서론', '3 chapter 의료기기 임상', '발제 1 …')
            num, core = toc_find.bare(e.title)
            for i, n, how in (body.exact(core) if num and len(core) >= 2 else []):
                boxed = lambda k: 0 <= k < len(body.units) and (body.numonly(k) or re.fullmatch(r"[A-Z]", body.keys[k]))
                before = boxed(i - 1)
                if "rev" in how or body.scheme(i)[0] or body.units[i].kind == "running":
                    continue
                if not before and boxed(i + n) and toc_find._numval(num) == toc_find._numval(body.keys[i + n]):
                    alt.append((i, n + 1, "form-rev"))          # its number under the title, on a 간지
                elif not before:
                    alt.append((i, n, "form-bare"))
                    e.on_page.add((i, n))
                elif toc_find._numval(num) == toc_find._numval(T.key(body.units[i - 1].text)):
                    alt.append((i - 1, n + 1, "form"))
        # the title after a label cell on its line ('단위목표①   고유사업 강화 (연구 우수성 평가)' for
        # '가. 고유사업 강화 (연구 우수성 평가)'): a place, judged as a doubt naming the label
        if len(e.key) >= 4:
            taken = {(i, n) for i, n, _ in e.cands + e.nears + alt}
            fkey = T.fold(e.key)
            for k, (label, rest, rk, rcore) in body.heads.items():
                if T.numbering_only(label):
                    continue        # a number box ('2 | 조직 및 정원'): the numbering rules judge it
                if (k, 1) not in taken and (rk == e.key or (e.core and len(e.core) >= 4 and e.core in (rk, rcore))
                                            or T.fold(rk) == fkey):
                    # folded too: a dot the PDF could not read ('지표명 | 3. 조직￼인사￼예산 …' —
                    # measured); the text verdict then names the character
                    alt.append((k, 1, "label"))
        e.alts = sorted(set(alt))
        # a number-only difference ('1.' ↔ '1)') is a numbering form, not a character doubt
        alt_at = {(i, n) for i, n, _ in e.alts}
        e.nears = [c for c in e.nears if (c[0], c[1]) not in alt_at]
        # a repeated line's first page (PDF running element): only the exact text, as a weak
        # place that never passes on its own
        runs = [(i, n, "running") for i, n, how in e.cands if body.units[i].kind == "running" and not how]
        if not runs:
            # only decoration differs ('\uf09f\uf09f\uf09f 2. (○○ ○○구) …' in an odd-page head) —
            # looked up on its own, not only when another candidate is a running line
            dk = DECOR.sub("", e.key)
            runs = [(i, n, "running") for i, n, how in (body.exact(dk, fold="decor") if len(dk) >= 4 else [])
                    if body.units[i].kind == "running" and not how]
        if runs or any(body.units[c[0]].kind == "running" for c in e.cands + e.nears + e.alts):
            e.cands = [c for c in e.cands if body.units[c[0]].kind != "running"]
            e.nears = [c for c in e.nears if body.units[c[0]].kind != "running"]
            e.alts = [c for c in e.alts if body.units[c[0]].kind != "running"] + runs
        # only brackets / dots / bullets differ ('<○○○ 위원>' ↔ the 간지's '○○○ 위원'):
        # a place, judged as a decoration doubt
        dk = DECOR.sub("", e.key)
        if len(dk) >= 2:
            taken = {(i, n) for i, n, _ in e.cands + e.nears + e.alts}
            e.alts = sorted(set(e.alts) | {(i, n, "decor" + ("-cell" if "cell" in how else ""))
                                          for i, n, how in body.exact(dk, fold="decor")
                                          if "rev" not in how and (i, n) not in taken
                                          and body.units[i].kind != "running"})


_SENTENCE_END = re.compile(r"(다|음|함|임|됨|요)\s*[.。]?\s*$")
# a line that goes on from the one before: a lone particle first ('로 특허 분석 실시' — measured)
_GO_ON = re.compile(r"^\s*(로|으로|을|를|의|에|은|는|이|가|과|와|도|및)\s")


def inner_candidates(entries, body, pages):
    """PDF: a heading line on the TOC's own page, set bigger than the text, that holds the
    TOC title with more around it ('(1) 인건비(R&D) … 12' ↔ '연구소 인건비(R&D)
    (0000-000)' at 13 pt on page 12, while a table cell on page 16 read '인건비(R&D)' exactly —
    a 결산 report, measured). Only on the TOC's page (a wrong TOC page is never hidden by it)
    and only a heading-size line (a sentence naming the title is no heading); judged as a
    doubt ('본문 제목에 글자가 더 있음'), never a pass."""
    if "body_size" not in body.__dict__:
        sizes = collections.Counter()
        for pg in body.pdf_pages:
            for x in pg["lines"]:
                sizes[round(x.size * 2) / 2] += len(x.text)
        body.body_size = sizes.most_common(1)[0][0] if sizes else 0
    big = [(k, u) for k, u in enumerate(body.units) if k > body.toc_end_pos and u.kind == "body"
           and getattr(u, "line", None) is not None and u.line.size >= body.body_size + 0.5]
    for e in entries:
        need = e.core if e.sch and e.core else e.key
        if e.pv is None or len(need) < 5:
            continue
        taken = {(i, n) for i, n, _ in e.cands + e.nears + e.alts}
        for k, u in big:
            if (need not in u.key or (k, 1) in taken or u.key == e.key
                    or (u.key == need and not e.sch)
                    or len(u.key) > len(need) + max(20, len(need))
                    or _SENTENCE_END.search(u.raw) or _GO_ON.match(u.raw)):
                continue
            s2, n2, _ = body.scheme(k)
            if e.sch and s2 and n2 != e.num:
                continue
            p = pages.of(u)
            if p["value"] is not None and p.get("sure") and T.same_page(e.pv, p["value"]):
                # the title alone, its number not text (a case title on its picture page):
                # the numbering doubt, not 'more around it'
                e.alts.append((k, 1, "form-bare" if u.key == need else "inner"))
        e.alts = sorted(set(e.alts))


def words_candidates(entries, body, pages):
    """The title's words in another order on the TOC's own page ('1. ○○○ 위원 … 5' ↔ the
    간지's '위 원 ○ ○ ○' on p.5 — a 국정감사 book's 위원 list, measured). Only for an entry with
    no other place and only on the TOC's page (a wrong TOC page is never hidden by it); judged
    as a doubt ('제목 낱말 순서가 다름'), never a pass."""
    for e in entries:
        if e.cands or e.nears or e.alts or e.pv is None:
            continue
        keys = [k for k in (T.key(w) for w in (T.after_numbering(e.title) if e.sch else e.title).split()) if k]
        if len(keys) < 2 or sum(map(len, keys)) < 4:
            continue
        for rk in {"".join(keys[n:] + keys[:n]) for n in range(1, len(keys))} - {"".join(keys)}:
            for i, n, how in body.exact(rk):
                # (in the front too: the first 위원's 간지 comes before the first mini TOC ends)
                if how or body.units[i].kind == "running":
                    continue
                p = pages.of(body.units[i])
                if p["value"] is not None and p.get("sure") and T.same_page(e.pv, p["value"]):
                    e.alts.append((i, n, "words"))
        e.alts = sorted(set(e.alts))


_CELL_TAIL = re.compile(r"\s*\(\d+행 \d+열\)$")


def list_split(u):
    """A list line 'title ··· 12' → (title, page token): HWP text, or a PDF line by its layout
    (one dot then the page, a wide gap before it)."""
    import toc_doc
    sp = toc_doc.entry_split(u.raw)
    if sp is None and getattr(u, "line", None) is not None:
        sp = toc_doc.toc_split(u.line)
    return sp


def same_block(a, b):
    """One box, or rows of one table (a 회의순서 table lists '4. 사업추진 경과 보고' and
    '5. ○○○○원 검증 결과' in cells of their own rows — measured)."""
    if a.container == b.container:
        return True
    ta, tb = _CELL_TAIL.sub("", a.where or ""), _CELL_TAIL.sub("", b.where or "")
    return ta == tb and ta != (a.where or "")


def keep_on_page(entries, body, pages):
    """A title found without a number no numbering form covers, or inside brackets of its own, is the heading only
    on the page the TOC names: elsewhere it is a line of a table, a box, a bullet ('◦ 글로벌 네트워크
    강화 및 확대' in another chapter pushed eight entries out of the chain)."""
    for e in entries:
        if e.on_page:
            e.alts = [c for c in e.alts if (c[0], c[1]) not in e.on_page or (
                e.pv is not None and pages is not None and T.same_page(e.pv, pages.of(body.units[c[0]])["value"]))]


def detect_listings(groups, body, pages=None):
    """Units of 간지 / 요약 mini-TOCs: two sibling entries found on adjacent units of one
    container. They are not where the headings are."""
    import toc_doc
    listing = set()
    listed = {i + d for es in groups.values() for e in es for (i, k, _) in e.cands + e.nears + e.alts for d in range(k)}

    def on_toc_page(e, i):
        return e.pv is not None and pages is not None and T.same_page(e.pv, pages.of(body.units[i])["value"])

    def headings_here(entries, spans):
        """Short headings in a row ('제55조 (삭제)', '제55조의2 (삭제)' — a 규정's deleted
        articles, measured) are the headings, not a list of them, when they are the only places
        found, or stand on their own TOC pages with no other place on those pages. Lines side by
        side whose TOC pages are two or more apart are a list whatever else is found (the first volume
        of two: the summary list in front is the only place of the second volume's titles — 58 false
        쪽번호 다름, measured)."""
        pv = [e.pv for e in entries]
        if all(pv) and len({p[0] for p in pv}) == 1 and any(b[1] - a[1] >= 2 for a, b in zip(pv, pv[1:])) \
                and not all(on_toc_page(e, i) for e, (i, _) in zip(entries, spans)):
            return False
        for e, (i, _) in zip(entries, spans):
            others = [c for c in e.cands + e.nears + e.alts if not any(x <= c[0] < x + y for x, y in spans)]
            if others and not (on_toc_page(e, i) and not any(on_toc_page(e, c[0]) for c in others)):
                return False
        return True

    def mark(entries, spans):
        if not headings_here(entries, spans):
            for x, y in spans:
                listing.update(range(x, x + y))

    def after(x, y):
        """(x's span, y's span) pairs where y follows x on an adjacent unit of the same container.
        One line between is a list line too (a child entry, 'title ··· 12'), not a sentence:
        two short sections in a row ('1) 목적', one sentence, '2) 목표') are headings."""
        out = []
        # a heading that opens its paragraph and runs on into the text ('lead') is no list line
        # (a 규정's short articles stand in adjacent paragraphs — measured)
        for (i, k, h1) in x.cands + x.nears + x.alts:
            for (j, kk, h2) in y.cands + y.nears + y.alts:
                if "lead" in (h1, h2) or "inner" in (h1, h2) or "words" in (h1, h2):
                    # inner: a weak place on the TOC's page (a table's title row next to the
                    # caption above it made '[표 4-3]' a list line — measured)
                    continue
                if {h1, h2} == {"", "form-bare"}:
                    continue        # a list numbers all its lines or none: '1. 개요' over the book's own title
                gap = j - (i + k - 1)
                if not (0 < gap <= 2 and same_block(body.units[i], body.units[j])):
                    continue
                if gap == 2 and (i + k) not in listed and not list_split(body.units[i + k]):
                    continue
                out.append(((i, k), (j, kk)))
        return out

    for entries in groups.values():
        for n, (a, b) in enumerate(zip(entries, entries[1:])):
            if a.sch and a.sch == b.sch:
                for (i, k), (j, kk) in after(a, b):
                    mark((a, b), ((i, k), (j, kk)))
            elif not a.sch and not b.sch and n + 2 < len(entries) and not entries[n + 2].sch:
                # no numbering to tell siblings: three in a row (a chapter title right above its
                # first section title is two, of different schemes)
                c = entries[n + 2]
                for (i, k), (j, kk) in after(a, b):
                    for (j2, kk2), (m, km) in after(b, c):
                        if (j2, kk2) == (j, kk):
                            mark((a, b, c), ((i, k), (j, kk), (m, km)))
    if pages is not None and listing:
        # the list goes on over a page break or past a line of another level: the next entry's line
        # right under (or above) a list line, TOC pages two or more apart, not on its own page
        for entries in groups.values():
            pairs = list(zip(entries, entries[1:]))
            for a, b, down in [(x, y, True) for x, y in pairs] + [(y, x, False) for x, y in reversed(pairs)]:
                if not (a.pv and b.pv and a.pv[0] == b.pv[0] and abs(a.pv[1] - b.pv[1]) >= 2):
                    continue
                mine = [c for c in a.cands if c[0] in listing]
                if not mine or any(c[0] in listing for c in b.cands):
                    continue
                for (j, kk, how) in b.cands:
                    if how not in ("lead", "inner", "words") and not on_toc_page(b, j) and \
                            any(j == i + k if down else j + kk == i for (i, k, _) in mine):
                        listing.update(range(j, j + kk))
    return listing


def dense_runs(groups, body, pages):
    """Units of a summary table read as the headings: four or more entries in a row standing on a
    page or two, none on its TOC page, while the TOC spreads them over the book (two pages or more
    each, four times as wide as the places; all on one page: a page each is enough). A 안건 table
    before the TOC, a table of the provinces in front of a chapter on each, the year's eight tasks in
    a box before their pages — their titles are more exact there than on their own pages."""
    out = set()

    def flush(run):
        while run:
            k = 1
            while k < len(run) and abs(run[k][1] - run[k - 1][1]) <= 1:
                k += 1
            part, run = run[:k], run[k:]
            if len(part) >= 4:
                tp, pp = [e.pv[1] for e, _ in part], [p for _, p in part]
                wide = max(tp) - min(tp)
                if wide >= (2 if max(pp) > min(pp) else 1) * (len(part) - 1) and 4 * (max(pp) - min(pp)) <= wide:
                    for e, _ in part:
                        out.update(range(e.hit, e.hit + e.span))

    for entries in groups.values():
        run = []
        for e in entries:
            if e.hit is None or e.pv is None:
                continue
            p = pages.of(body.units[e.hit])["value"]
            if p and p[0] in (e.pv[0], "n") and isinstance(p[1], int) and isinstance(e.pv[1], int) and p[1] != e.pv[1] \
                    and (not run or (run[-1][0].seg == e.seg and run[-1][0].pv[0] == e.pv[0])):
                run.append((e, p[1]))
                continue
            flush(run)
            run = []
        flush(run)
    return out


def own_page(entries, body, pages, listing):
    """An entry the chain left out for its order alone, its title on the very page the TOC says: placed there, when
    those it is out of order with are of another level on that same page (a chapter title drawn after
    the first section under it) or off their own pages. Two of one level the other way round, or on
    two pages, stay a doubt about the order."""
    for ei, e in enumerate(entries):
        if e.hit is not None or e.why != "order" or e.pv is None:
            continue
        placed = [(xi, x) for xi, x in enumerate(entries) if x.hit is not None and x.seg == e.seg]
        used = {k for _, x in placed for k in range(x.hit, x.hit + x.span)}
        for c in e.cands + e.alts:
            p = pages.of(body.units[c[0]])
            if c[0] in listing or c[0] in used or body.units[c[0]].kind == "running" or not p["sure"] \
                    or not T.same_page(e.pv, p["value"]):
                continue

            def aside(x):
                q = pages.of(body.units[x.hit])["value"]
                if q is None or x.pv is None:
                    return False
                return x.sch != e.sch if T.same_page(e.pv, q) else not T.same_page(x.pv, q)
            if all(aside(x) for xi, x in placed if (xi < ei) != (x.hit < c[0])):
                e.hit, e.span, e.why = c
                break


def split_segments(entries):
    """e.seg: a list that starts again ('요약 목차' then '세부 목차' read as one list) is
    located on its own. A restart: the page goes down and the next two entries keep going
    up from there, still below the pages already listed (one wrong page number — 125, 29,
    131 — or two swapped entries do not restart the list)."""
    seg, top = 0, None
    for k, e in enumerate(entries):
        p = entries[k - 1].pv if k else None
        if (top is not None and e.pv and p and e.pv[0] == p[0] == top[0] and e.pv[1] < p[1]):
            nxt = [x.pv for x in entries[k + 1:k + 3]]
            if (len(nxt) == 2 and all(q and q[0] == e.pv[0] for q in nxt)
                    and e.pv[1] <= nxt[0][1] <= nxt[1][1] < top[1]):
                seg, top = seg + 1, None
        e.seg = seg
        # a front matter's Roman pages, then Arabic ones: the highest page starts over (kept at 'ⅶ', a
        # 표목차 read after the 목차 never counted as a new list — 22 false 순서 errors, measured)
        if e.pv and (top is None or e.pv[0] != top[0] or e.pv[1] > top[1]):
            top = e.pv


def _above(body, i, j):
    """PDF: unit i stands above unit j on the same page, in the same column — the order a reader
    sees where the page draws them the other way round (a table caption drawn after the caption
    below it: '<표 4-15>' read before '<표 4-14>' on one page of a 직무 report — measured)."""
    a, b = body.units[i], body.units[j]
    la, lb = getattr(a, "line", None), getattr(b, "line", None)
    if la is None or lb is None or a.page != b.page or body.pdf_pages is None:
        return False
    import toc_doc
    p = body.pdf_pages[a.page]
    if (getattr(la, "frame", 0) or 0) != (getattr(lb, "frame", 0) or 0):
        return False
    ax0, ay0, ax1, ay1 = toc_doc.read_box(p, la)
    bx0, by0, bx1, by1 = toc_doc.read_box(p, lb)
    return ay0 > by1 + 0.3 * lb.size and min(ax1, bx1) - max(ax0, bx0) > 0


def window(entries, ei, body):
    """(lo, hi) body positions between the neighbours' headings."""
    s = entries[ei].seg
    lo = next((entries[j].hit for j in range(ei - 1, -1, -1) if entries[j].hit is not None and entries[j].seg == s),
              body.toc_end_pos)
    hi = next((entries[j].hit for j in range(ei + 1, len(entries)) if entries[j].hit is not None and entries[j].seg == s),
              len(body.units))
    return lo, hi


_LETTER = re.compile(r"[가-힣A-Za-z]")
# brackets, dots, bullets — and symbol-font characters (Private Use Area: '\uf09f\uf09f\uf09f 2. (대구
# ○○구) …', a 사례집's heading decoration, measured)
# and box-drawing strokes set between an ID and its title ('SFR-001╻임상시험 …' in a TOC — measured),
# bars as brackets ('｜법-시행령｜' on a 간지 for the TOC's '(법-시행령)' — 법령집, measured)
# and control characters a PDF font's own brackets came as ('\x02채식주의자\x03' — measured)
DECOR = re.compile(r"[\x01-\x08\x0e-\x1f<>〈〉《》【】\[\]「」『』()（）·∙․‧･・ㆍ⋅⦁◦∘.．:：\-–—'\"‘’“”|｜¦\u2500-\u2775\u2794-\u27bf\u2b00-\u2bff\ue000-\uf8ff\U000f0000-\U0010fffd" + T.BULLETS + "]")


_ENCLOSE = re.compile(r"[<>〈〉《》【】\[\]「」『』()（）'\"‘’“”|｜¦\u2500-\u257f\ue000-\uf8ff\U000f0000-\U0010fffd" + T.BULLETS + "]")


def _fz_unit(body, k, span):
    """fuzzy_in's view of units k..k+span, computed once per document (a 600-page 사례집 asked
    it 5 million times — measured 500 s): text, key, folded key, decor-free key, scheme, char
    counts, has a letter."""
    cache = body.__dict__.setdefault("_fz", {})
    v = cache.get((k, span))
    if v is None:
        text = " ".join(u.spaced for u in body.units[k:k + span])
        kk = T.key(text)
        dk = DECOR.sub("", kk)
        mb = re.match(r"^\s*(\d{1,2})\s+(\S.*)$", text) if T.scheme(text)[0] == "" else None
        v = (text, kk, T.fold(dk).lstrip("\x00"), dk, T.scheme(text), collections.Counter(kk), bool(_LETTER.search(kk)),
             (mb.group(1), DECOR.sub("", T.key(mb.group(2))).replace(",", "")) if mb else ("", ""))
        cache[(k, span)] = v
    return v


def fuzzy_in(body, e, lo, hi, limit=3, used=frozenset()):
    """Units between lo and hi that look like entry e: same numbering and a similar title,
    or a similar text. Single units and two-unit joins. Units another entry's heading
    took (used) are not this entry's."""
    out = []
    fe = T.fold(DECOR.sub("", e.key)).lstrip("\x00")
    de = DECOR.sub("", e.key)
    dcore = DECOR.sub("", e.core or "").replace(",", "")
    fcore = T.fold(DECOR.sub("", e.core)).lstrip("\x00") if e.sch and e.core else ""
    ce = collections.Counter(e.key)
    le = len(e.key)
    e_letter = bool(_LETTER.search(e.key))
    for k in range(max(lo, 0), min(hi + 1, len(body.units))):
        for span in (1, 2, 3, 4):
            if k + span > len(body.units) or (span == 2 and body.units[k + 1].container != body.units[k].container
                                              and not body.prefix(k)):
                continue
            if span >= 3:
                # a title wrapped over three or four lines ('4-1. … 예산 심사 간' / '○○처 …
                # 검토보고' / '사항 및 국회 농해수위 …' — measured): the same box, size, no number of its own
                u0, ul = body.units[k], body.units[k + span - 1]
                l0, ll = getattr(u0, "line", None), getattr(ul, "line", None)
                if ul.container != u0.container or len(body.keys[k]) + len(body.keys[k + 1]) >= le or \
                        (l0 is not None and ll is not None and abs(l0.size - ll.size) > 0.5) or body.scheme(k + span - 1)[0]:
                    continue
            if any(x in used for x in range(k, k + span)):
                continue
            text, kk, fk, dk, (s2, n2, c2), ck, k_letter, bare = _fz_unit(body, k, span)
            # the same number and a similar title, or one that starts the same way ('1.1 ○○○
            # 전 사장 …' ↔ '1.1 ○○○ 후보자 주요 인적사항', '나. 우주부문' ↔ '나. 우주부문(Space segment)')
            strong = bool(e.sch and s2 == e.sch and n2 == e.num and c2 and
                          (T.similarity(e.core, c2) >= 0.5 or len(os.path.commonprefix([e.core, c2])) >= 2))
            if e.sch and bare[0] and bare[0] == e.num and len(dcore) >= 4 and bare[1].startswith(dcore):
                # the number without its dot, the title, then who wrote it ('8 직무별 협의회(CTO·CHO)
                # (○○○ 책임, ○○○ 선임)' for '8. 직무별 협의회(CTO, CHO)' — a 사업계획, measured)
                out.append((1, 0.9, k, span, text))
                continue
            if (not strong and span == 1 and len(kk) <= 80 and
                    ((2 <= le <= 8 and fk != fe and fk.startswith(fe)) or
                     (not s2 and 3 <= len(fcore) <= 8 and fk != fcore and fk.startswith(fcore)))):
                out.append((0, -1.0, k, span, text))          # hint only: a short title opening a longer line
                continue
            if not strong and s2 and c2 and e.core and len(e.core) >= 4 and c2 != e.core and c2.startswith(e.core):
                # the title, then a note on the line ('5. 공시 유의사항 ★ [불성실공시와 직결되므로 …]'
                # for '6. 공시 유의사항' — measured): numbered, maybe another number
                out.append((0, 0.75, k, span, text))
                continue
            if span == 1 and not strong and k in body.heads:
                # a label cell before the title ('평가내용1 | 공공기관 혁신계획의 …' on the TOC's
                # page, while '내용 | 1. 공공기관 …' in a table the page after looked closer
                # with the label in — measured): compared without the label
                _, _, rk, rcore = body.heads[k]
                a = e.core if e.sch and e.core else e.key
                b = rcore if e.sch and rcore else rk
                sim_l = T.similarity(a, b) if len(a) >= 4 and b else 0
                if sim_l >= 0.72:
                    out.append((0, sim_l, k, span, text))
                    continue
            if len(kk) > le * 2 + 10:
                continue
            if e_letter and not k_letter:
                continue        # no letters at all ('12' for '12월' — a calendar cell, measured)
            strong = strong or (le >= 2 and dk == de)
            if not strong:
                # upper bounds of the ratio first (difflib's real_quick / quick ratio): below
                # 0.6 nothing can pass, so the costly ratio is skipped
                tot = le + len(kk)
                if not tot or 2 * min(le, len(kk)) / tot < 0.6 or 2 * sum((ce & ck).values()) / tot < 0.6:
                    continue
            sim = T.similarity(e.key, kk)
            if le >= 8 and len(kk) > le and kk.startswith(e.key):
                # the whole TOC title opens this (wrapped) heading, which goes on: the heading, with
                # more text than the TOC ('… 리스트와 각 원본' ↔ '… 리스트와 각' / '원본(정부합동/다부처
                # 포함)' — measured); its first line alone only looked closer — ranked above both
                out.append((2, sim, k, span, text))
                continue
            if strong or sim >= 0.72 or (T.jaccard(e.key, kk) >= 0.5 and sim >= 0.6):
                out.append((1 if strong else 0, sim, k, span, text))
    out.sort(key=lambda x: (-x[0], -x[1], x[2]))
    # every opening-line hint is kept: the one on the TOC's page is looked for among them
    # ('12월' → '12월: 반기 마감…' on its page, past three closer looking '12' cells — measured)
    return [x for x in out if x[1] != -1.0][:limit] + [x for x in out if x[1] == -1.0]


def page_units(body, pages, pv):
    """Positions of the units (no running heads) on the page the TOC writes as pv."""
    if "_on" not in body.__dict__:
        body._on, sizes = collections.defaultdict(list), collections.Counter()
        for k, u in enumerate(body.units):
            if u.kind != "running":
                body._on[pages.of(u)["value"]].append(k)
                sizes[round((u.size or 0) * 2) / 2] += len(u.key)
        body._text_size = sizes.most_common(1)[0][0] if sizes else 0
    return [k for v, xs in body._on.items() if v is not None and pv is not None and T.same_page(pv, v) for k in xs]


# '박 ○ ○ 국회의원(…)', '○○○ 사장(…)': an address in front of a seminar's papers
_OFFICE = (r"[가-힣A-Za-z·]*(?:의원|위원장?|사장|교수|회장|장관|차관|대표|시장|지사|군수|구청장|원장|이사장"
           r"|총장|본부장|소장|센터장|의장|청장|처장|단장)(?=\W|$)")
_PERSON = (re.compile(r"(?<![가-힣])([가-힣]{2,4}|[가-힣](?:\s[가-힣]){1,3})\s+" + _OFFICE),
           # an organisation between them only after a name set in single syllables ('박 ○ ○ 대한○○회의소 상근부회장')
           re.compile(r"(?<![가-힣])(?=([가-힣](?:\s[가-힣]){1,3})\s+(?:[가-힣A-Za-z·()㈜]{2,}\s+){1,3}" + _OFFICE + ")"))


def person_on_page(e, body, pages):
    """The name of the person the entry is, when the TOC's page has it in its text only (its title there is a picture,
    or the address has none)."""
    names = [re.sub(r"\s", "", n) for rx in _PERSON for n in rx.findall(e.title)]
    if not names or e.pv is None:
        return None
    text = "".join(body.keys[k] for k in page_units(body, pages, e.pv))
    return next((n for n in names if len(n) >= 2 and n in text), None)


def longer_on_page(e, body, pages, listing, used):
    """The heading on the page the TOC names that goes on after the entry's title: '10. 최근 3년간 재취업 현황(퇴직 유형,
    재취업일 …)' for '10. 최근 3년간 재취업 현황'. Its position, or None."""
    lead, core = toc_find.bare(e.title)
    core = re.sub(r"\W|_", "", core)
    if e.pv is None or len(core) < 6:
        return None
    want = re.compile(r"\W*" + r"\W*".join(map(re.escape, core)) + r"(?!\w)")
    for k in page_units(body, pages, e.pv):
        u = body.units[k]
        if k in listing or k in used:
            continue
        num, rest = toc_find.cut_lead(u.spaced)
        same = lead and num and toc_find._numval(lead) == toc_find._numval(num)
        if (same or not num and (u.size or 0) > body._text_size) and want.match(rest):
            return k
    return None


def on_named_page(e, body, pages, used, listing, others):
    """(similarity, k, span, text) of a display line on the very page the TOC names that reads almost like the entry
    — a 간지 with the title a little otherwise, the TOC's own words two pages on over the text. Not another
    entry's title (others: their letters), another number, other figures, a line of a 간지 list."""
    a = DECOR.sub("", e.core if e.sch and e.core else toc_find.bare(e.title)[1] or e.key)
    if e.pv is None or len(a) < 6:
        return None
    digits, best = re.sub(r"\D", "", a), None
    ks = page_units(body, pages, e.pv)
    here = set(ks)
    for k in ks:
        if (body.units[k].size or 0) < body._text_size + 2:
            continue
        for span in (1, 2, 3, 4):
            r = range(k, k + span)
            if not all(x in here and x not in used and x not in listing for x in r) or \
                    any(abs((body.units[x].size or 0) - (body.units[k].size or 0)) > 4 and not body.prefix(x) for x in r):
                break
            text = " ".join(body.units[x].spaced for x in r)
            s2, n2, c2 = T.scheme(text)
            b = DECOR.sub("", c2 if s2 and c2 else toc_find.bare(text)[1])
            if len(b) > 1.6 * len(a):
                break
            if b in others or (s2 and s2 == e.sch and n2 != e.num) or re.sub(r"\D", "", b) != digits:
                continue
            sim = T.similarity(a, b)
            if sim >= 0.75 and (best is None or sim > best[0]):
                best = (sim, k, span, text)
    return best


def off_list(near, e, body, pages, listing):
    """Near headings without the lines of a 간지 / 요약 list that are not on the TOC's page: the list
    says the title again, it is no place for it (the summary list of a two-volume book took 50
    titles of the volume that is not in the file, each with a wrong page — measured)."""
    return [x for x in near if x[2] not in listing or
            (e.pv is not None and T.same_page(e.pv, pages.of(body.units[x[2]])["value"]))]


# ═══════════════════════ verdicts ═══════════════════════

GROUP_NAME = {"본문": "목차", "표": "표목차", "그림": "그림목차"}


def finding(sev, kind, title, reason, toc=None, body=None, diff=None, group=None):
    f = {"sev": sev, "kind": kind, "title": title, "reason": reason}
    if toc:
        f["toc"] = toc
    if body:
        f["body"] = body
    if diff:
        f["diff"] = diff
    if group:
        f["group"] = group
    return f


# ─────────────────────── weak evidence ───────────────────────
# Errors that were right less than about half the time when 150 books were read for the first time, told by the
# evidence and not by the book (measured line by line: docs, 'Weak evidence'). The verdict is made as an error, so
# the grouping treats it as one; tell_weak() turns it into a check at the end — never into silence.
WEAK = {
    "edge": "제목의 앞이나 뒤 끝만 달라, 프로그램이 줄을 잘못 나누어 읽었을 수도 있습니다",
    "seen": "이 제목과 비슷한 글이 본문에 있어, 프로그램이 제자리를 찾지 못했을 수도 있습니다",
    "list": "이 목록에는 제목과 쪽이 그대로 맞은 항목이 하나도 없어, 프로그램이 목록을 잘못 읽었을 수도 있습니다",
    "hwp": "쪽은 이 PC의 한글로 센 것이니 인쇄용 PDF로 확인해 주세요",
    "listing": "일부러 다르게 적은 것인지 확인해 주세요",
    "print": "PDF의 그 쪽을 눈으로 확인해 주세요",
    "beyond": "쪽번호가 틀렸는지, 책의 일부만 담긴 파일인지 확인해 주세요",
}


def ends_only(diff):
    """Do the letters differ only at the ends of the title — where our own reading cuts a line short or takes a
    neighbour in? Another word counts only in the label at the very start: inside the title or at its end it is
    a real difference ('담당부처' → '담당자')."""
    letters = lambda x: re.sub(r"[\W_]", "", x)
    d = [(x[0], *map(letters, x[1:])) for x in diff or []]
    d = [x for x in d if any(x[1:])]
    changed = [i for i, x in enumerate(d) if x[0] != "="]
    if not changed:
        return False                    # marks only
    first = next((i for i, x in enumerate(d) if x[0] == "="), len(d))
    after = [i for i in changed if i >= first]
    return all(i == len(d) - 1 and not (d[i][0] == "~" and d[i][1] and d[i][2]) for i in after)


def numbered_in_print(e, told):
    """Combined mode: does the PDF alone (told: what it says of e) pair e with a heading that has e's own number, and
    call the letters different? Then the HWP's heading without a number (drawn in a box of its own) is no line cut short."""
    for f in told or ():
        text = (f.get("body") or {}).get("text") or ""
        if e.num and f["sev"] == "error" and f["title"] == "제목 글자 다름" and "_weak" not in f and (
                T.scheme(text)[:2] == (e.sch, e.num) or re.match(rf"\W*{re.escape(e.num)}(?![\w-])", text)):
            return f
    return None


def heading_in_print(entries, body, pages, listing):
    """Combined mode: an entry placed on its title without the number, on a page nobody can tell ('○○법 개정안', a
    table's cell), while the PDF alone pairs it with a heading of its own number, its page unknown too ('1. ○○법 및
    △△법 개정안' over that table): that heading, its letters different."""
    for e in entries:
        if e.hit is None or "bare" not in e.why or pages.of(body.units[e.hit])["value"] is not None:
            continue
        f = numbered_in_print(e, pages.pdf_told.get(e.title + "  …  " + e.ptok))
        if f is None or f["body"]["page"] != "?":
            continue
        key = T.key(f["body"]["text"])
        k = next((k for k in range(body.toc_end_pos + 1, len(body.units)) if body.keys[k] == key and k not in listing), None)
        if k is not None:
            e.hit, e.span, e.why = None, 1, "not-found"
            e.near = [(1, T.similarity(e.key, key), k, 1, body.units[k].spaced)]


def nowhere(entries, body, pages):
    """(does no entry of this list, of 5 or more, stand on its page with its own title?, were under half of them found
    at all?) A pair of like titles does not count: a whole list of those is a list read or paired wrongly, or one that
    says things its own way. A list whose found entries are off by the same number of pages is a TOC for sure, of a
    book that grew: neither."""
    if len(entries) < 5:
        return False, False
    off, found = collections.Counter(), 0
    for e in entries:
        if e.hit is None:
            continue
        found += 1
        v = pages.of(body.units[e.hit])["value"]
        if v is None or e.pv is None or T.same_page(e.pv, v):
            return False, False         # (a page not known — an HWP on a PC without 한글 — says nothing against it)
        if v[0] == e.pv[0]:
            off[e.pv[1] - v[1]] += 1
    same = max(off.values(), default=0)
    if same >= 3 and same * 2 >= found:
        return False, False
    return True, found * 2 < len(entries)


def all_weak(g, fs):
    """A grouped finding is weak only when every place in it is."""
    if not all(f.get("_weak") for f in fs):
        g.pop("_weak", None)
    return g


def tell_weak(findings):
    """Weak errors → checks, first among the checks (they are likelier mistakes than a spacing)."""
    soft, rest = [], []
    for f in findings:
        why = f.pop("_weak", None)
        if why and f["sev"] == "error":
            f["sev"] = "check"
            f["reason"] = f["reason"].rstrip(" .") + " — " + WEAK[why]
            soft.append(f)
        else:
            rest.append(f)
    return soft + rest


def letter_spaced(s):
    """'목 차', '요 약 문': a title spread out with a space after every syllable (a design
    convention for short titles, not a spacing error)."""
    toks = s.split()
    return len(toks) >= 2 and all(len(t) == 1 for t in toks)


def spacing_ok(entry_spaced, parts):
    """Spacing equal, a join between paragraphs/lines counting as a space or nothing.
    A letter-spaced short title equals its unspaced form."""
    if letter_spaced(" ".join(T.spaced(p) for p in parts)) or letter_spaced(entry_spaced):
        return True
    segs = []
    for p in parts:
        segs += [T.spaced(s) for s in re.split(r"\n", T.visible(p))]
    pattern = " ?".join(re.escape(s) for s in segs if s)
    return re.fullmatch(pattern, entry_spaced) is not None


_BRACKETS = set("()（）<>〈〉＜＞《》【】[]［］「」『』｢｣{}|｜¦")


def char_finding(a_title, b_text, a_name, b_name, kind, toc_loc, body_loc, group):
    """a and b differ only in punctuation / symbol characters (fold equal). None when the
    keys do not line up (then the caller's own comparison decides)."""
    ak, bk = T.key(a_title), T.key(b_text)
    if len(ak) != len(bk) or T.fold(ak) != T.fold(bk) or ak == bk:
        return None
    how, da, db = T.classify_near(ak, bk)
    # each different character once ('시･도' and '정책･제도･법령' say the same, so they group;
    # the diff still marks every place)
    if len(da) == len(db):
        da, db = map(list, zip(*dict.fromkeys(zip(da, db)))) if da else (da, db)
    else:
        da, db = list(dict.fromkeys(da)), list(dict.fromkeys(db))
    chars = f"{a_name} {', '.join(T.describe_char(c) for c in da)} / {b_name} {', '.join(T.describe_char(c) for c in db)}"
    d = T.diff(a_title, T.spaced(b_text))
    if how == "symbol":
        return finding("check", kind, "기호 글꼴 문자가 들어 있음",
                       chars + " — 기호 글꼴 문자는 글꼴에 따라 다른 모양으로 인쇄됩니다. 같은 문자로 보이는지 확인해 주세요",
                       toc_loc, body_loc, d, group)
    if how == "unread":
        return finding("check", kind, "PDF에서 읽지 못한 글자가 있음",
                       chars + " — PDF 글자 층에 없는 글자(그림·윤곽선으로 그린 문자)라 무엇인지 읽지 못했습니다. 인쇄된 모양을 눈으로 확인해 주세요",
                       toc_loc, body_loc, d, group)
    if how == "lookalike":
        return finding("check", kind, "보기에는 비슷하지만 다른 문자", chars, toc_loc, body_loc, d, group)
    if how == "bullet":
        return finding("check", kind, "글머리 기호가 다름", chars + " — 글자는 같고 줄 앞의 기호만 다릅니다",
                       toc_loc, body_loc, d, group)
    if da and all(c in _BRACKETS for c in da + db):
        # only the bracket shape ('(법-시행령)' in the TOC, '｜법-시행령｜' on the 간지 — 법령집,
        # measured): a design choice to look at, not a wrong character
        return finding("check", kind, "괄호 모양만 다름", chars + " — 글자는 같고 괄호(묶음표) 모양만 다릅니다",
                       toc_loc, body_loc, d, group)
    return finding("error", kind, "문장부호 다름", chars, toc_loc, body_loc, d, group)


def lead_only(a, b):
    """a and b read the same after a leading mark (bullet, dash, symbol, number with no
    letters) on one or both sides."""
    def strip(t):
        parts = T.spaced(t).split(" ", 1)
        if len(parts) == 2 and not re.search(r"[가-힣A-Za-z]", parts[0]):
            return T.key(parts[1])
        return T.key(t)
    ka, kb, sa, sb = T.key(a), T.key(b), strip(a), strip(b)
    return ka != kb and len(sa) >= 2 and (sa == sb or sa == kb or ka == sb)


# a speaker's part or a part's label the TOC sets before the title ('개회사 ○○○ 위원', '(토론자) ○○○
# 변호사', 'Part 01 …'): on the page it is a picture or a box of its own (five of 257 books, measured)
_ROLE = re.compile(r"^\W*(?:개\s*회\s*사|환\s*영\s*사|축\s*사|격\s*려\s*사|인\s*사\s*말(?:\s*씀)?|기\s*념\s*사|좌\s*장|사\s*회\s*자?"
                   r"|발\s*제\s*[자문]?|발\s*표\s*자?|토\s*론\s*[자문]?|논\s*찬\s*[자문]?|강\s*연|주\s*제"
                   r"|(?:기조|주제|초청|특별|지정|종합|패널)\s*(?:강연|연설|발제|발표|토론)"
                   r"|part|chapter|session|module|section)\s*[\dⅠ-ⅻIVX]{0,3}\W*(?=\s)", re.I)


_TAG = re.compile(r"\s*[(（\[［<〈【][^()（）\[\]［］<>〈〉【】]{2,20}[)）\]］>〉】]\s*")


def _role_ahead(title, text):
    """title is text with up to three such parts before it ('[인사말씀] 개회사 ○○○ 회장', '[주 제] 1. …'), or with a tag
    in brackets after the number they share ('3. (재생에너지 확대) 주민이익 …' for '3 주민이익 …')."""
    tnum, t = toc_find.cut_lead(title)
    bnum, b = toc_find.cut_lead(text)
    m = _TAG.match(t)
    if m and tnum and bnum and toc_find._numval(tnum) == toc_find._numval(bnum) and len(T.key(b)) >= 4 and \
            DECOR.sub("", T.key(t[m.end():])) == DECOR.sub("", T.key(b)):
        return True
    t, want, role = T.spaced(title), DECOR.sub("", T.key(text)), False
    for _ in range(3):
        m = _ROLE.match(t)
        num, rest = ("", t[m.end():]) if m else toc_find.cut_lead(t)
        if not m and not num:
            return False
        role, t = role or bool(m) or bool(re.search(r"[가-힣A-Za-z]{2}", num)), rest
        if role and len(want) >= 4 and DECOR.sub("", T.key(t)) == want:
            return True
    return False


_SUBTITLE = re.compile(r"^(.{3,}?\S)\s*(?:\s[-–—]\s?|[:：]\s*|(?=\())(\S.*)$")


def _subtitle_apart(e, text, body, k):
    """The TOC joins a subtitle to the title ('우수기술사례 - ㈜○○'), the page sets it on the next line."""
    m = _SUBTITLE.match(T.after_numbering(e.title))
    if not m:
        return False
    head, tail = DECOR.sub("", T.key(m.group(1))), DECOR.sub("", T.key(m.group(2)))
    s2, _, c2 = T.scheme(text)
    if len(tail) < 2 or DECOR.sub("", c2 if s2 and c2 else T.key(text)) != head:
        return False
    u, after = body.units[k], []
    for x in body.units[k + 1:k + 6]:
        if x.page != u.page:
            break
        after.append(DECOR.sub("", x.key))
    return tail in "".join(after)


def text_verdict(e, us, joined, toc_loc, body_loc, pdf_mode):
    """Findings for an entry whose heading was found."""
    out = []
    head = T.spaced(joined)
    gl = GROUP_NAME.get(e.group, "목차")
    if "near" in e.why:
        # equal but for punctuation / symbol characters: say which, then spacing on the folded text
        if "form" in e.why:
            # the title without its number box ('5' + '집단에너지 신·증설 관리' — measured)
            tb = " ".join(u.spaced for u in us if not T.numbering_only(u.text)) or head
            f = char_finding(e.core, T.scheme(tb)[2] or T.key(tb), gl, "본문", "제목", toc_loc, body_loc, e.group)
        else:
            f = char_finding(e.title, head, gl, "본문", "제목", toc_loc, body_loc, e.group)
        out.append(f or finding("error", "제목", "제목 글자 다름", f"{gl}와 본문 제목의 문장부호·기호가 다릅니다",
                                toc_loc, body_loc, T.diff(e.title, head), e.group))
        if "form" not in e.why and not pdf_mode and \
                not spacing_ok(T.fold_spaced(e.spaced), [T.fold_spaced(T.visible(u.raw)) for u in us]):
            out.append(finding("check", "띄어쓰기", "띄어쓰기가 다름", "띄어쓰기도 다릅니다",
                               toc_loc, body_loc, T.diff(e.title, head), e.group))
    elif e.why == "running":
        out.append(finding("check", "제목", "따로 된 제목 없이 쪽마다 반복되는 글로만 찾음",
                           "본문에 따로 된 제목이 없고, 쪽마다 반복되는 글(머리말·표 머리 등)이 처음 나온 쪽에서 찾았습니다 — "
                           "제목과 쪽번호를 눈으로 확인해 주세요", toc_loc, body_loc, None, e.group))
        if T.key(joined) != e.key:
            # found with decoration taken out ('부 록 : 종사자용 면접질문지' ↔ the head '부록 [종사자용
            # 면접질문지]' — measured): the decoration still differs, said even where the page agrees
            out.append(finding("check", "제목", "괄호·장식 문자만 다름", "글자는 같고 괄호·점·기호 같은 장식만 다릅니다",
                               toc_loc, body_loc, T.diff(e.title, head), e.group))
    elif e.why == "label":
        bl = dict(body_loc, text=f"{getattr(us[0], 'label', '')}  {head}".strip())
        out.append(finding("check", "제목", "본문 제목 앞에 다른 칸의 글이 붙어 있음",
                           "본문 제목 줄 앞의 칸(이름표·번호)을 빼고 대조했습니다 — 목차 번호와 함께 눈으로 확인해 주세요",
                           toc_loc, bl, T.diff(e.title, head), e.group))
        if T.fold(T.key(head)) == T.fold(e.key) and T.key(head) != e.key:
            out.append(char_finding(e.title, head, gl, "본문", "제목", toc_loc, bl, e.group)
                       or finding("error", "제목", "제목 글자 다름", f"{gl}와 본문 제목의 문장부호·기호가 다릅니다",
                                  toc_loc, bl, T.diff(e.title, head), e.group))
    elif e.why.startswith("range"):
        miss = getattr(e, "range_miss", {}).get((e.hit, e.span), [])
        if miss:
            out.append(finding("check", "제목", "범위 안 조문을 본문에서 다 찾지 못함",
                               f"{gl}는 한 줄에 여러 조문을 '삭제'로 묶었는데, 첫 조문 뒤에 {', '.join(miss[:4])}"
                               + (f" 외 {len(miss) - 4}개" if len(miss) > 4 else "") + "의 '삭제'가 없습니다",
                               toc_loc, body_loc, None, e.group))
        # spacing: the first article's name and the tail, as the body's first article writes them
        # ('제48조의2 ~ 제48조의6 삭 제' — a mutation of the 법령집, measured)
        m = _RANGE.match(e.key)
        sm = re.match(r"^(.*?)\s*[~∼～\-–—]+\s*(.*)$", e.spaced)
        if not pdf_mode and m and sm:
            last_cut = T.cut_to_key(sm.group(2), m.group(4))
            body_cut = T.cut_to_key(T.visible(us[0].raw or us[0].text), m.group(1) + m.group(7))
            if last_cut is not None and body_cut is not None:
                mine = f"{sm.group(1).strip()} {sm.group(2)[len(last_cut):].strip()}"
                if not spacing_ok(mine, [body_cut]):
                    out.append(finding("check", "띄어쓰기", "띄어쓰기가 다름",
                                       f"{gl}의 조문 이름·'삭제'와 본문 첫 조문의 띄어쓰기가 다릅니다 (본문 '{T.spaced(body_cut)}')",
                                       toc_loc, body_loc, T.diff(mine, T.spaced(body_cut)), e.group))
    elif e.why == "inner":
        bare = e.sch and e.key not in T.key(joined)
        out.append(finding("check", "제목", "본문 제목에 글자가 더 있음",
                           f"본문 제목이 {gl} 항목을 그대로 담고 앞뒤에 글자가 더 있습니다"
                           + (f" ({gl}의 번호는 본문 제목에 글자로 없음)" if bare else ""),
                           toc_loc, body_loc, T.diff(e.title, head), e.group))
    elif e.why == "words":
        out.append(finding("check", "제목", "제목 낱말 순서가 다름",
                           f"글자는 같고 낱말 순서만 다릅니다(간지·그림 제목일 수 있음)"
                           + (f" — {gl}의 번호는 본문에 글자로 없습니다" if e.sch else ""),
                           toc_loc, body_loc, T.diff(e.title, head), e.group))
    elif e.why.startswith("decor"):
        out.append(finding("check", "제목", "괄호·장식 문자만 다름", "글자는 같고 괄호·점·기호 같은 장식만 다릅니다",
                           toc_loc, body_loc, T.diff(e.title, head), e.group))
    elif "form" in e.why:
        # the number written another way is grouped in check_entries; the title after it
        # is still compared for spacing
        parts = [u.raw for u in us if not T.numbering_only(u.text)]
        if len(parts) == len(us) and parts:
            parts[0] = T.after_numbering(parts[0])
        rest = T.after_numbering(e.title) if e.sch else toc_find.cut_lead(e.title)[1]
        if not pdf_mode and parts and not spacing_ok(T.spaced(rest), parts):
            out.append(finding("check", "띄어쓰기", "띄어쓰기가 다름", "번호 뒤 제목의 글자는 같고 띄어쓰기만 다릅니다",
                               toc_loc, body_loc, T.diff(e.title, head), e.group))
    elif not pdf_mode and not spacing_ok(e.spaced, [u.raw for u in us]):
        out.append(finding("check", "띄어쓰기", "띄어쓰기가 다름", "글자는 같고 띄어쓰기만 다릅니다",
                           toc_loc, body_loc, T.diff(e.title, head), e.group))
    for u in us:
        if u.opaque:
            out.append(finding("check", "제목", "제목 글자를 다 확인하지 못함", u.opaque, toc_loc, body_loc, None, e.group))
    return out


HANGUL_ONE = ("이 PC의 {name}로 조판한 쪽 기준으로 1쪽 차이입니다. 한글 버전에 따라 그림·표 위치가 달라져 쪽이 "
              "밀릴 수 있으니 인쇄용 PDF로 확인해 주세요 (글자가 읽히는 PDF를 함께 첨부하면 확정합니다)")


def hangul_off_by_one(e, p):
    """A page known only from this PC's 한글 layout, one page off the TOC: another 한글 version
    may lay the pages out differently (pictures, tables moving) — a doubt, not a proven error.
    When the PDF shows the heading on the same sheet, 한글's layout is confirmed there."""
    if p.get("src") != "한글" or e.pv is None or p.get("value") is None or abs(e.pv[1] - p["value"][1]) != 1:
        return False
    alt = p.get("alt")
    return not (alt and alt.get("phys") == p.get("phys"))


RUNNING_PAGE = ("본문에 따로 된 제목이 없어 쪽마다 반복되는 글(머리말 등)이 처음 나온 쪽과 견주었는데, {gl}의 쪽과 다릅니다 — "
                "머리말이 홀수 쪽에만 찍히면 시작 쪽은 그 앞 쪽일 수 있으니 확인해 주세요")


def page_verdict(e, u, pages, toc_loc, body_loc, others=()):
    """others: pages (text) of the same title elsewhere between the neighbours' headings."""
    out = []
    p = pages.of(u)
    gname = GROUP_NAME.get(e.group, "목차")
    if e.pv is None:
        out.append(finding("check", "쪽번호", f"쪽 자리에 '{e.ptok}'", f"{gname}의 쪽 자리에 숫자가 아닌 '{e.ptok}'가 있어 "
                           f"쪽을 대조하지 않았습니다 (본문 위치는 {p['text']}쪽)", toc_loc, body_loc, None, e.group))
        return out
    if p["value"] is not None and not p["sure"] and T.same_page(e.pv, p["value"]):
        return out              # no number on the page, but counted from its neighbours it is the TOC's
    if e.pv in pages.uncounted(u):
        return out              # an unnumbered page the numbers do not count: before it the TOC's, or after it
    if p["value"] is None or not p["sure"]:
        # unproven page: a doubt, never an error
        guess = "" if p["value"] is None else f" (추정 {p['text']}쪽, {gname} {e.ptok}쪽)"
        out.append(finding("check", "쪽확인", "본문 쪽번호를 확정하지 못함", (p["why"] or "쪽번호를 확정하지 못함") + guess,
                           toc_loc, body_loc, None, e.group))
        return out
    if not T.same_page(e.pv, p["value"]):
        also = f" 같은 글이 {', '.join(others)}쪽에도 있습니다." if others else ""
        if e.ptok in others:
            out.append(finding("check", "쪽번호", f"같은 제목이 여러 쪽에 있음 — {gname} {e.ptok}쪽",
                               f"같은 글이 {p['text']}쪽과 {gname}의 {e.ptok}쪽에 다 있어 어느 쪽이 제목인지 정하지 못했습니다.",
                               toc_loc, body_loc, None, e.group))
        elif blank_page(pages, e.pv) and not (e.group == "본문" and two_on(e.pv, p["value"])):
            # (blank, its back, then the title: a 간지 printed apart may go there — asked below; no 간지 has a caption)
            out.append(finding("error", "쪽번호", f"쪽번호 다름 — {gname} {e.ptok} / 본문 {p['text']}쪽",
                               f"{gname}에는 {e.ptok}쪽으로 적혀 있는데 그 쪽은 빈 쪽이고 제목은 {p['text']}쪽에 있습니다." + also,
                               toc_loc, body_loc, None, e.group))
        elif e.group == "본문" and divider_before(pages, u, e.pv, p["value"]):
            out.append(finding("check", "쪽번호", f"{gname} {e.ptok}쪽은 간지로 보임 — 본문 제목은 {p['text']}쪽에",
                               f"{gname}가 가리키는 {e.ptok}쪽에는 글이 거의 없고 그 뒷면은 빈 쪽이며, 제목은 {p['text']}쪽에 있습니다 — "
                               f"간지 쪽을 가리킨 것인지 확인해 주세요", toc_loc, body_loc, None, e.group))
        elif textless(pages, e.pv):
            out.append(finding("check", "쪽번호", f"{gname} {e.ptok}쪽은 그림으로 된 쪽 — 같은 제목이 {p['text']}쪽에",
                               f"{gname}가 가리키는 {e.ptok}쪽에는 글자로 된 제목이 없어(그림·간지일 수 있음) 확인하지 못했습니다. "
                               f"같은 글이 {p['text']}쪽에 있습니다.", toc_loc, body_loc, None, e.group))
        elif printed_on(pages, e) is not None:
            ph = printed_on(pages, e)
            out.append(finding("check", "쪽번호", f"{gname} {e.ptok}쪽에는 같은 글이 따로 인쇄됨 — 본문 제목은 {p['text']}쪽",
                               f"{gname}가 가리키는 {e.ptok}쪽(PDF {ph}번째 쪽)에 같은 글이 인쇄돼 있지만(간지·바탕쪽·글상자 등) "
                               f"본문 제목은 {p['text']}쪽에 있습니다 — {gname}가 어느 쪽을 가리켜야 하는지 확인해 주세요",
                               toc_loc, body_loc, None, e.group))
        elif hangul_off_by_one(e, p):
            out.append(finding("check", "쪽번호", f"쪽번호가 1쪽 다름 — {gname} {e.ptok} / 한글 {p['text']}쪽",
                               HANGUL_ONE.format(name=pages.hangul_name or "한글"), toc_loc, body_loc, None, e.group))
        elif e.why == "running" or u.kind == "running":
            # generic, so a book whose section titles are only in odd-page heads groups into one
            out.append(finding("check", "쪽번호", "쪽번호가 다를 수 있음 (쪽마다 반복되는 글로만 찾음)", RUNNING_PAGE.format(gl=gname),
                               toc_loc, body_loc, None, e.group))
        else:
            out.append(finding("error", "쪽번호", f"쪽번호 다름 — {gname} {e.ptok} / 본문 {p['text']}쪽",
                               f"{gname}에는 {e.ptok}쪽으로 적혀 있는데 제목은 {p['text']}쪽에 있습니다." + also,
                               toc_loc, body_loc, None, e.group))
        if out and out[-1]["sev"] == "error":
            # for check_entries: the same shift everywhere. Errors only: a doubt (an odd-page
            # head, a picture page, 한글's own layout) stays a doubt when it repeats (a 사례집's
            # 65 cases headed on their odd page only — measured)
            out[-1]["_off"] = e.pv[1] - p["value"][1]
            if pages.pdf is None:
                out[-1]["_weak"] = "hwp"        # (the same shift at three entries or more stays an error: check_entries)
    elif p.get("alt") and p["alt"]["value"] and not T.same_page(p["value"], p["alt"]["value"]):
        out.append(finding("check", "쪽확인", f"한글 쪽({p['alt']['text']})과 PDF 쪽({p['text']})이 다름",
                           "PDF가 이 HWP와 다른 판이거나, 이 PC의 한글로 조판한 결과가 인쇄용 PDF와 다릅니다",
                           toc_loc, body_loc, None, e.group))
    return out


# why a heading's number may not be text: 한글 draws its automatic numbers itself; a PDF
# has them as text unless they are pictures or curves
BARE_WHY = {False: "한글 자동 번호·그림·따로 된 개체일 수 있으니", True: "그림이나 윤곽선으로 그린 번호일 수 있으니"}


_SELF = re.compile(r"^\W*(목\s*차|차\s*례|contents)\W*$", re.I)


def other_number(e, text, k, body, pages):
    """The number set right at the body's title — in front of it, or in a box beside it — when it is another one
    than the TOC's ('8. 자료 관리' over '7 | 자료 관리'), else "". Only the very title on the very page."""
    mine = re.search(r"(\d{1,3})\D*$", e.num or "") if e.sch in _NUMERIC and e.core else None
    u = body.units[k]
    if not mine or e.pv is None or not T.same_page(e.pv, pages.of(u)["value"]):
        return ""
    m = re.match(r"^\s*((?:\d{1,2}-)?(\d{1,2}))\s*[.)]?\s+(\S.*)$", T.spaced(text))
    if m and T.fold(T.key(m.group(3))) == T.fold(e.core):
        full, last = m.group(1), m.group(2)
    elif T.fold(T.key(text)) == T.fold(e.core) and k and body.numonly(k - 1):
        b = body.units[k - 1]
        m = re.fullmatch(r"((?:\d{1,2}-)?(\d{1,2}))\s*[.)]?", b.spaced)
        la, lb = getattr(b, "line", None), getattr(u, "line", None)
        near = (la.y0 < (lb.y0 + lb.y1) / 2 < la.y1 and b.page == u.page) if la is not None and lb is not None else \
            toc_blocks._cell(b.where) == toc_blocks._cell(u.where) and u.i - b.i <= 3
        if not m or not near:
            return ""
        full, last = m.group(1), m.group(2)
    else:
        return ""
    if int(last) == int(mine.group(1)):
        return ""
    # the TOC's own number with this title on the page too: a section named like its chapter ('02 접수 절차' over
    # '1 접수 절차')
    for j in page_units(body, pages, e.pv):
        v, own = body.units[j].spaced, rf"\s*0?{int(mine.group(1))}\s*[.)]?\s*"
        m = re.match(own + r"(?=\D)", v)
        if m and T.fold(T.key(v[m.end():])) == T.fold(e.core) or \
                re.fullmatch(own, v) and j + 1 < len(body.units) and body.fkeys[j + 1] == T.fold(e.core):
            return ""
    return full


def _one_letter_off(a, b):
    """Two texts of five letters or more and the same length, a letter (two in a long one) apart? A figure is no
    letter: '제1사업소' and '제2사업소' are two things."""
    off = [(x, y) for x, y in zip(a, b) if x != y]
    return len(a) == len(b) and len(re.findall(r"[가-힣A-Za-z]", a)) >= 5 and 0 < len(off) <= 1 + (len(a) >= 12) \
        and not any(x.isdigit() or y.isdigit() for x, y in off)


def strip_row(e, text):
    """The body's heading line without the texts of the entry's other cells in front of it: '생산안정 확보 설비 점검
    체계 개선' for the row '생산안전 확보 | … | 설비 점검 체계 개선' (the changed letter is told by row_differences)."""
    text, cut, cells = T.spaced(text), True, list(e.row)
    while cut:
        cut = False
        for cell in list(cells):
            key, tk = T.key(cell), T.key(text)
            if T.fold(tk) == T.fold(e.key):
                return text
            if len(key) < 2 or len(tk) <= len(key):
                continue
            if T.fold(tk[:len(key)]) == T.fold(key) or _one_letter_off(tk[:len(key)], key):
                head = T.cut_to_key(text, tk[:len(key)])
                if head:
                    text, cut = text[len(head):].strip(), True
                    cells.remove(cell)
    return text


def row_differences(entries, doc, body, pages, listing):
    """A TOC set as a table says more of a title than its name — the goal, the department it stands under (Entry.row).
    → (findings, texts of the columns that were not compared).
      * a text of five letters or more printed beside the title with a letter or two changed ('생산안전 확보' over
        '생산안정 확보'): one of the two is wrong → error.
      * a column the body prints beside most of its titles: a row whose text is not there → check, with the text of
        that column that stands there instead.
      * two such columns or more missing: the title stands where the TOC says without them (a budget table), and with
        them on another page → that page is the title's, the TOC's is wrong.
      * a column the body does not print beside the titles: not compared, and said."""
    rowed, place = [], {}
    if any(e.row for e in entries):
        place = {u.i: k for k, u in enumerate(doc.units)}

    def around(ks, span, on):
        """The document's lines within 8 of these places, on this page."""
        near = sorted({n for c in ks for n in range(max(0, c - 8), min(len(doc.units), c + span + 8))})
        return [u for u in map(doc.units.__getitem__, near) if u.key and len(u.key) <= 120 and not u.toc
                and body.pos.get(u.i) not in listing and pages.of(u)["value"] == on]
    for e in entries:
        at, span = (e.hit, e.span) if e.hit is not None else e.fuzzy or (None, 0)
        if e.row and at is not None and e.pv is not None and T.same_page(e.pv, pages.of(body.units[at])["value"]):
            # the document's own lines: a goal printed over title after title is a running line to Body
            # … around the title wherever the page has it (a table further down repeats it)
            k, on = place[body.units[at].i], pages.of(body.units[at])["value"]
            ks = {k} | {place[body.units[j].i] for j in page_units(body, pages, e.pv) if T.fold(e.key) in body.fkeys[j]}
            rowed.append((e, at, around(ks, span, on)))
    lettered = lambda t: len(re.findall(r"[가-힣A-Za-z]", t)) >= 2
    plain = lambda t: re.sub(r"[\W_]", "", T.key(t))

    def there(cell, near):
        """Is the cell's text printed there — whole, or wrapped onto two or three lines of its box?"""
        left, keys = plain(cell), [plain(u.key) for u in near]
        for _ in range(3):
            n = next((n for n in range(len(left), 0, -1) if any(left[:n] in k for k in keys)), 0)
            if n == len(left):
                return True
            if n < 3 or len(left) - n < 2:
                return False
            left = left[n:]
        return False
    told, away, silent = collections.OrderedDict(), collections.OrderedDict(), []
    for c in range(1, max((len(e.row) for e, _, _ in rowed), default=0) + 1):     # columns from the title leftwards
        rows = [(e, at, near, e.row[-c]) for e, at, near in rowed if len(e.row) >= c and lettered(e.row[-c])]
        if not rows:
            continue
        hits = [there(cell, near) for _, _, near, cell in rows]
        texts = {T.key(cell) for _, _, _, cell in rows}
        off = []
        for (e, at, near, cell), hit in zip(rows, hits):
            key = T.key(cell)
            if hit:
                continue
            u, bk = next(((u, u.key[j:j + len(key)]) for u in near for j in range(len(u.key) - len(key) + 1)
                          if _one_letter_off(key, u.key[j:j + len(key)])), (None, ""))
            if u is None:
                off.append((e, at, near, cell))
                continue
            text = next((u.spaced[i:j] for i in range(len(u.spaced)) for j in range(i + 1, len(u.spaced) + 1)
                         if u.spaced[i] != " " and u.spaced[j - 1] != " " and T.key(u.spaced[i:j]) == bk), bk)
            told.setdefault((T.fold(key), T.fold(bk)), []).append((e, u, T.spaced(cell), T.spaced(text)))
        if len(rows) >= 3 and sum(hits) >= 0.7 * len(rows):
            away[c] = [(e, at, cell, next((u for u in near for t in texts if t != T.key(cell) and t in u.key
                                           and not any(t in x and x != t for x in texts)), None))
                       for e, at, near, cell in off]
        elif off:
            silent.append(T.spaced(off[0][3]))
    out, gone = [], collections.defaultdict(list)
    for xs in away.values():
        for e, _, cell, _ in xs:
            gone[id(e)].append(cell)
    for e in entries:
        cells = gone.get(id(e), [])
        for j, k in enumerate(body.fkeys) if len(cells) >= 2 else ():
            u = body.units[j]
            on = pages.of(u)["value"]
            if T.fold(e.key) not in k or u.toc or j in listing or on is None or T.same_page(e.pv, on):
                continue
            near = around([place[u.i]], 1, on)
            if sum(there(cell, near) for cell in cells) >= 2:
                fs = page_verdict(e, u, pages, loc(e.units[-1], pages, f"{e.title}  …  {e.ptok}"), loc(u, pages))
                if fs:
                    out += fs
                    away = {c: [x for x in xs if x[0] is not e] for c, xs in away.items()}
                break

    def tell(sev, title, reason, xs):
        gl = GROUP_NAME.get(xs[0][0].group, "목차")
        places = [{"toc": loc(e.units[-1], pages, f"{cell} | {e.title}  …  {e.ptok}"), "body": loc(u, pages, text),
                   "diff": T.diff(cell, text) if text else None} for e, u, cell, text in xs]
        f = finding(sev, "제목", title.format(gl=gl) + (f" ({len(xs)}곳)" if len(xs) > 1 else ""), reason.format(gl=gl),
                    places[0]["toc"], places[0]["body"], places[0]["diff"], xs[0][0].group)
        if len(places) > 1:
            f["more"] = places[1:]
        out.append(f)
    for xs in told.values():
        cut = lambda t: t[:30].replace("{", "(").replace("}", ")")
        tell("error", f"{{gl}} 표의 다른 칸이 본문과 다름 — {{gl}} '{cut(xs[0][2])}' / 본문 '{cut(xs[0][3])}'",
             "{gl} 표에서 제목 옆 칸의 글자가 본문 제목 옆에 적힌 글자와 다릅니다 — 둘 가운데 하나가 틀렸습니다", xs)
    for xs in away.values():
        if xs:
            tell("check", "{gl} 표의 다른 칸이 본문 제목 옆에 없음",
                 "본문은 이 칸의 글을 거의 모든 제목 옆에 적었는데, 이 항목에는 {gl}와 같은 글이 없습니다 — 칸을 잘못 적은 것인지 확인해 주세요",
                 [(e, u or body.units[at], T.spaced(cell), u.spaced[:80] if u is not None else None)
                  for e, at, cell, u in xs])
    return out, silent


def number_finding(e, num, text, toc_loc, u, pages):
    head = T.spaced(text) if re.match(r"\s*\d", text) else f"{num} {T.spaced(text)}"
    gl = GROUP_NAME.get(e.group, "목차")
    return finding("error", "번호", f"번호 다름 — {gl} '{e.num}' / 본문 '{num}'", f"{gl} '{e.title}' / 본문 '{head}'",
                   toc_loc, loc(u, pages, head), T.diff(e.title, head), e.group)


def _same_bare(e, text):
    """Is the body's title the entry's, its number apart: the same number written otherwise ('제1장 연구 개요' over
    '01 연구 개요'), or none in the body (a picture's: 'Ⅲ Application …' over 'Application …')?"""
    (tnum, tcore), (bnum, bcore) = toc_find.bare(e.title), toc_find.bare(text)
    if e.sch and e.core:
        tnum, tcore = e.num or tnum, e.core
    if not re.search(r"[\dⅠ-Ⅻ①-⑳]", tnum or ""):
        return False
    tcore, bcore = DECOR.sub("", tcore), DECOR.sub("", bcore)
    return len(tcore) >= 3 and tcore == bcore and (not bnum or toc_find._numval(bnum) == toc_find._numval(tnum))


def lead_pattern(lead):
    """(a number or label in front of a TOC title as the first of its kind, "" on the body's side)"""
    return re.sub(r"\d+", "1", re.sub(r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]", "Ⅰ", lead)), ""


def check_entries(doc, groups, body, pages, listing, pdf_mode):
    findings = []
    forms = collections.defaultdict(list)       # (TOC numbering, body numbering) → findings
    pictures = []                               # entries pointing at picture pages
    unread = []                                 # entries pointing at pages whose letters cannot be read
    beyond = []                                 # entries pointing past the document's last page
    absent = collections.defaultdict(list)      # list part → its entries with no heading here
    last = last_printed(pages)
    # headings taken by the entries of each list (a summary TOC and the detailed TOC after
    # it may both point at one heading)
    used_by = collections.defaultdict(set)
    for gname, es in groups.items():
        for e in es:
            if e.hit is not None:
                used_by[(gname, e.seg)].update(range(e.hit, e.hit + e.span))
    letters = lambda x: DECOR.sub("", x.core if x.sch and x.core else toc_find.bare(x.title)[1] or x.key)
    titles = collections.Counter(letters(e) for es in groups.values() for e in es)

    def named(e, gname):
        mine = letters(e)
        return on_named_page(e, body, pages, used_by[(gname, e.seg)], listing, {t for t in titles if t != mine})
    told_by_pdf = set()                         # `said`: judged on the PDF's own list
    for gname, entries in groups.items():
        before = len(findings)
        for ei, e in enumerate(entries):
            toc_u = e.units[-1]
            toc_loc = loc(toc_u, pages, e.title + "  …  " + e.ptok)
            said = pages.printed.get((e.key, e.ptok))
            if said is None and pages.printed and toc_u.i in pages.pdfmap:
                said = pages.printed.get(pages.pdfmap[toc_u.i].i)       # the same line, read with another label
            told_by_pdf.update(id(f) for f in said or ())
            if said is not None:
                # the PDF prints this title on the TOC's page: the HWP's place elsewhere (a table of the
                # 기관 names, the title of a 간지 drawn apart) is not the heading, none is not missing —
                # what the PDF says of its own place counts
                k = e.hit if e.hit is not None else e.near[0][2] if e.near else None
                p = pages.of(body.units[k])["value"] if k is not None else None
                if p is None or not T.same_page(e.pv, p):
                    findings += said
                    continue
            if e.hit is not None:
                us, joined = body.joined(e.hit, e.span, e.why)
                body_loc = loc(us[0], pages, T.spaced(joined))
                n2 = other_number(e, joined, e.hit, body, pages) if e.why == "inner" or "bare" in e.why else ""
                if n2:
                    findings.append(number_finding(e, n2, joined, toc_loc, us[0], pages))
                    continue
                if "form" in e.why:
                    head = T.spaced(joined)
                    num_unit = us[0] if len(us) > 1 else None
                    pat = (T.numbering_pattern(e.title), T.numbering_pattern(num_unit.text if num_unit else head))
                    lead = "" if e.sch else toc_find.cut_lead(e.title)[0]
                    if lead and "bare" in e.why:
                        # a number no numbering form covers, or a label, in the TOC only ('01 서론', '발제 1 …')
                        if re.search(r"[가-힣A-Za-z]{2}", lead):
                            what = CHANGE_TEXT[("목차", "앞")]
                            findings.append(finding("check", "제목", what[0], what[1] + " — 일부러 그렇게 적은 것인지 확인해 주세요",
                                                    toc_loc, body_loc, T.diff(e.title, head), e.group))
                        else:
                            forms[lead_pattern(lead)].append(
                                finding("check", "번호", "본문 제목에 번호가 보이지 않음",
                                        f"목차 '{e.title}' / 본문 '{head}' — 본문 제목에 번호가 글자로 없습니다. "
                                        f"{BARE_WHY[pdf_mode]} 번호를 눈으로 확인해 주세요",
                                        toc_loc, body_loc, T.diff(e.title, head), e.group))
                    elif pat[0] == pat[1] and T.numbering_pattern(T.after_numbering(e.title)) == "":
                        pass    # the same numbering, only split into its own box ('제1호 안건 :' + title)
                    elif "bare" in e.why:
                        forms[pat].append(finding("check", "번호", "본문 제목에 번호가 보이지 않음",
                                                  f"목차 '{e.title}' / 본문 '{head}' — 본문 제목에 번호가 글자로 없습니다. "
                                                  f"{BARE_WHY[pdf_mode]} 번호를 눈으로 확인해 주세요",
                                                  toc_loc, body_loc, T.diff(e.title, head), e.group))
                    else:
                        forms[pat].append(finding("check", "번호", "번호 표기가 다름",
                                                  f"목차 '{e.title}' / 본문 '{head}' — 번호는 같지만 적은 방식이 다릅니다",
                                                  toc_loc, body_loc, T.diff(e.title, head), e.group))
                tv = text_verdict(e, us, joined, toc_loc, body_loc, pdf_mode)
                if e.row and e.why in ("inner", "label"):
                    label = getattr(us[0], "label", "") if e.why == "label" else ""
                    rest = strip_row(e, f"{label} {joined}")
                    if T.fold(T.key(rest)) == T.fold(e.key):        # what stands before the title is the row's own
                        tv = [f for f in [char_finding(e.title, rest, GROUP_NAME.get(e.group, "목차"), "본문", "제목",
                                                       toc_loc, body_loc, e.group)] if f and T.key(rest) != e.key]
                if e.why == "running" and e.pv is not None:
                    # a question title repeated at the top of its answer's pages (국감 답변서): on
                    # the TOC's own page, with the TOC's text, there is nothing to doubt
                    p = pages.of(us[0])
                    if p["value"] is not None and p["sure"] and T.same_page(e.pv, p["value"]):
                        tv = [f for f in tv if f["title"] != "따로 된 제목 없이 쪽마다 반복되는 글로만 찾음"]
                # the same title elsewhere between the neighbours (a title repeated over a long
                # answer's pages): only a doubt when the TOC page is not where we put the heading
                lo, hi = window(entries, ei, body)
                hp = pages.of(us[0])["text"]
                op = []
                for c in e.cands + e.nears:
                    if c[0] != e.hit and lo < c[0] < hi and c[0] not in listing:
                        t = pages.of(body.units[c[0]])["text"]
                        if t != hp and t not in op:
                            op.append(t)
                pv = page_verdict(e, us[0], pages, toc_loc, body_loc, op)
                if e.why == "running" and any(f["title"].endswith("(쪽마다 반복되는 글로만 찾음)") for f in pv):
                    # the page doubt says it already ('본문에 따로 된 제목이 없어 …'): one finding
                    tv = [f for f in tv if f["title"] != "따로 된 제목 없이 쪽마다 반복되는 글로만 찾음"]
                x = named(e, gname) if any(f["sev"] == "error" for f in pv) else None
                if x is not None:
                    gl = GROUP_NAME.get(e.group, "목차")
                    pv = [finding("check", "제목", f"{gl} {e.ptok}쪽의 제목은 글자가 조금 다름 — 같은 제목은 {hp}쪽에",
                                  f"{gl}가 가리키는 {e.ptok}쪽(간지일 수 있음)에는 '{x[3]}'로 적혀 있고, {gl}와 같은 제목은 {hp}쪽에 "
                                  f"있습니다 — 어느 쪽 제목을 고쳐야 하는지 확인해 주세요",
                                  toc_loc, loc(body.units[x[1]], pages, x[3]), T.diff(e.title, x[3]), e.group)]
                findings += tv + pv
                continue
            lo, hi = window(entries, ei, body)
            used = used_by[(gname, e.seg)]
            taken = ""
            if e.why == "order":
                cs = [c for c in e.cands + e.nears + e.alts if c[0] not in listing]
                if cs and all(c[0] in used for c in cs):
                    # the same title is another entry's heading (each chapter has its '추진체계'):
                    # this one's own heading is missing
                    e.why = "not-found"
                    taken = " — 같은 제목은 다른 항목의 자리에 있습니다: " + ", ".join(
                        pages.of(body.units[c[0]])["text"] + "쪽" for c in cs[:4])
            near = off_list(fuzzy_in(body, e, lo, hi, limit=9, used=used), e, body, pages, listing)
            near = [x for x in near if x[1] != -1.0][:3] + [x for x in near if x[1] == -1.0]
            # the pair comes from the alignment only; the rest is a hint ('가장 비슷한 본문')
            hint_near = [x for x in near if x[1] != -1.0]
            near = list(e.near or []) + [x for x in near if x[1] == -1.0]
            gl = GROUP_NAME.get(e.group, "목차")
            # the opening line on the TOC's page ('1월' → '1월: 연간 계획…', not '1월부터 6월까지'
            # elsewhere — measured); generic reason, so a TOC of months groups into one finding
            opening = [x for x in near if x[1] == -1.0 and e.pv is not None
                       and T.same_page(e.pv, pages.of(body.units[x[2]])["value"])]
            if near and opening and not near[0][0] and near[0][1] != -1.0 and \
                    not T.same_page(e.pv, pages.of(body.units[near[0][2]])["value"]):
                near = opening + [x for x in near if x not in opening]
            if near and e.pv is not None and not T.same_page(e.pv, pages.of(body.units[near[0][2]])["value"]):
                # a close one on the TOC's page goes first (the page is evidence too): '6. 공시 유의사항'
                # is '5. 공시 유의사항 …' on its page, not '6. 공시담당자관리 등록' further on
                here = [x for x in near if (x[0] or x[1] >= 0.72) and
                        T.same_page(e.pv, pages.of(body.units[x[2]])["value"])]
                x = None if here else named(e, gname)
                if x is not None:
                    here = [(1, *x)]                # a 간지 with the title in pieces
                if here:
                    near = here[:1] + [x for x in near if x is not here[0]]
            if near and (near[0][0] or near[0][1] >= 0.72 or (e.near and near[0] is e.near[0])):
                strong, sim, k, span, text = near[0]
                e.fuzzy = (k, span)                 # reported here; not "missing from the TOC" again
                u = body.units[k]
                body_loc = loc(u, pages, text)
                text = strip_row(e, text) if e.row else text
                s2, n2, c2 = T.scheme(text)
                if not s2:
                    # a bare number before the title ('3 세부계획 수립·시행' for '3. 세부계획 수립ㆍ시행')
                    mb = re.match(r"^\s*(\d{1,2})\s+(\S.*)$", T.spaced(text))
                    if mb and e.sch and mb.group(1) == e.num:
                        s2, n2, c2 = e.sch, mb.group(1), T.key(mb.group(2))
                nb = other_number(e, text, k, body, pages)
                if nb:
                    findings.append(number_finding(e, nb, text, toc_loc, u, pages))
                elif e.row and T.key(text) == e.key:
                    pass                # the title, after the texts of the row's other cells
                elif e.num and n2 and n2 != e.num and s2 == e.sch:
                    findings.append(finding("error", "번호", f"번호 다름 — {gl} '{e.num}' / 본문 '{n2}'",
                                            f"{gl} '{e.title}' / 본문 '{T.spaced(text)}'", toc_loc, body_loc,
                                            T.diff(e.title, T.spaced(text)), e.group))
                    if e.num.isdigit() and n2.isdigit() and T.fold(c2) == T.fold(e.core):
                        findings[-1]["_shift"] = (gname, e.sch, int(n2) - int(e.num), ei, k)
                elif e.num and n2 and {s2, e.sch} <= _NUMERIC and re.sub(r"[-‐–.]", ".", n2) != \
                        re.sub(r"[-‐–.]", ".", e.num) and c2 and T.fold(c2) == T.fold(e.core):
                    # another number, written another way: '6-1.' ↔ '6.' is no mark in front but a
                    # number (a 국정감사 book's question list, measured)
                    findings.append(finding("error", "번호", f"번호 다름 — {gl} '{e.num}' / 본문 '{n2}'",
                                            f"{gl} '{e.title}' / 본문 '{T.spaced(text)}'", toc_loc, body_loc,
                                            T.diff(e.title, T.spaced(text)), e.group))
                elif T.lookalike_only(e.key, T.key(text)):
                    a = "".join(x[1] for x in T.diff(e.key, T.key(text)) if x[0] == "~")
                    b = "".join(x[2] for x in T.diff(e.key, T.key(text)) if x[0] == "~")
                    findings.append(finding("check", "제목", "보기에는 비슷하지만 다른 문자",
                                            f"{gl} {T.describe_chars(a)} / 본문 {T.describe_chars(b)}",
                                            toc_loc, body_loc, T.diff(e.title, T.spaced(text)), e.group))
                elif len(e.key) >= 2 and DECOR.sub("", e.key) == DECOR.sub("", T.key(text)):
                    findings.append(finding("check", "제목", "괄호·장식 문자만 다름", "글자는 같고 괄호·점·기호 같은 장식만 다릅니다",
                                            toc_loc, body_loc, T.diff(e.title, T.spaced(text)), e.group))
                elif e.sch and s2 and n2 == e.num and c2 and T.fold(c2) == T.fold(e.core):
                    # the same number written another way ('1.' ↔ 'Ⅰ.') on a heading met only here
                    # (a chapter title repeated on every page): a numbering form, then the title
                    head = T.spaced(text)
                    forms[(T.numbering_pattern(e.title), T.numbering_pattern(head))].append(
                        finding("check", "번호", "번호 표기가 다름",
                                f"목차 '{e.title}' / 본문 '{head}' — 번호는 같지만 적은 방식이 다릅니다",
                                toc_loc, body_loc, T.diff(e.title, head), e.group))
                    if c2 != e.core:
                        findings.append(char_finding(e.core, c2, gl, "본문", "제목", toc_loc, body_loc, e.group)
                                        or finding("error", "제목", "제목 글자 다름", f"{gl}와 본문 제목의 문장부호·기호가 다릅니다",
                                                   toc_loc, body_loc, T.diff(e.title, head), e.group))
                elif _same_bare(e, text):
                    head, bnum = T.spaced(text), toc_find.bare(text)[0]
                    pat = lead_pattern(toc_find.cut_lead(e.title)[0]) if not bnum else \
                        (T.numbering_pattern(e.title), lead_pattern(bnum)[0])
                    forms[pat].append(finding(
                        "check", "번호", "번호 표기가 다름" if bnum else "본문 제목에 번호가 보이지 않음",
                        f"목차 '{e.title}' / 본문 '{head}' — " + ("번호는 같지만 적은 방식이 다릅니다" if bnum else
                        f"본문 제목에 번호가 글자로 없습니다. {BARE_WHY[pdf_mode]} 번호를 눈으로 확인해 주세요"),
                        toc_loc, body_loc, T.diff(e.title, head), e.group))
                elif lead_only(e.title, text):
                    # only the mark in front differs ('- 2024 …' ↔ '①-1 2024 …', '⦁ 운영 규정' ↔
                    # '운영 규정' — measured): generic reason, so such a TOC groups into one finding
                    findings.append(finding("check", "제목", "제목 앞의 기호·번호만 다름",
                                            "글은 같고 맨 앞의 기호·번호만 다릅니다",
                                            toc_loc, body_loc, T.diff(e.title, T.spaced(text)), e.group))
                elif e.key in T.key(text) or (e.sch and n2 == e.num and c2 and len(e.core) >= 4 and
                                              DECOR.sub("", c2).startswith(DECOR.sub("", e.core))):
                    findings.append(finding("check", "제목", "본문 제목에 글자가 더 있음",
                                            f"본문 제목이 {gl} 항목을 그대로 담고 앞뒤에 글자가 더 있습니다",
                                            toc_loc, body_loc, T.diff(e.title, T.spaced(text)), e.group))
                elif said is not None and not any(f["sev"] == "error" for f in said):
                    # the PDF reads this TOC line and finds its title on the TOC's page: the HWP's line was
                    # read otherwise (a label's box, a line of its own) or its heading set in pieces
                    findings += said
                    continue
                elif _subtitle_apart(e, text, body, k):
                    findings.append(finding("check", "제목", "목차 제목의 뒷부분이 본문에서는 따로 있음",
                                            f"{gl}에는 한 줄로 적은 부제목이 본문에서는 제목 아래에 따로 있습니다",
                                            toc_loc, body_loc, T.diff(e.title, T.spaced(text)), e.group))
                elif _role_ahead(e.title, text):
                    findings.append(finding("check", "제목", CHANGE_TEXT[("목차", "앞")][0],
                                            CHANGE_TEXT[("목차", "앞")][1] + " — 일부러 그렇게 적은 것인지 확인해 주세요",
                                            toc_loc, body_loc, T.diff(e.title, T.spaced(text)), e.group))
                else:
                    findings.append(finding("error", "제목", "제목 글자 다름", f"{gl}와 본문 제목의 글자가 다릅니다",
                                            toc_loc, body_loc, T.diff(e.title, T.spaced(text)), e.group))
                    if not (e.num and n2 == e.num) and ends_only(findings[-1]["diff"]) and \
                            not numbered_in_print(e, said or pages.pdf_told.get(e.title + "  …  " + e.ptok)):
                        findings[-1]["_weak"] = "edge"
                if e.pv is not None and pages.of(u)["value"] is not None \
                        and not T.same_page(e.pv, pages.of(u)["value"]):
                    for f in page_verdict(e, u, pages, toc_loc, body_loc):
                        if f["sev"] == "error":
                            f["reason"] = "글자가 다른 제목이라 위치는 가장 비슷한 제목으로 보았습니다"
                            f.pop("_off", None)
                        findings.append(f)
                continue
            if e.why in ("not-found", "listing-only") and _SELF.match(T.after_numbering(e.title) if e.sch else e.title):
                continue            # '1. 목 차 … 1': the TOC lists itself, its own page is no body page
            why = {"not-found": "본문에서 이 제목을 찾지 못했습니다",
                   "listing-only": "간지·요약의 목록에만 있고 본문 제목으로는 없습니다",
                   "order": f"제목은 있지만 {gl} 순서와 다른 자리에 있습니다"}[e.why]
            hint = ""
            if e.why == "order":
                cands = [c for c in e.cands + e.nears + e.alts if c[0] not in listing]
                hint = " — 있는 곳: " + ", ".join(pages.of(body.units[c[0]])["text"] + "쪽" for c in cands[:4])
            elif hint_near or near:
                hint = " — 가장 비슷한 본문: " + "; ".join(f"{pages.of(body.units[k])['text']}쪽 '{t[:40]}'"
                                                      for _, _, k, _, t in (hint_near or near)[:2])
            hint = taken + hint
            if e.why in ("not-found", "order") and last and e.pv is not None and e.pv[0] in ("a", "n") and e.pv[1] > last:
                # 'order' too: a common title ('302.1 일반사항 … 541' in a file ending at 537) is
                # somewhere else in the part that is there — measured on a 핸드북 split in two
                beyond.append(finding("error", "없음", f"{gl}의 쪽번호가 문서의 마지막 쪽({last}쪽)보다 뒤",
                                      f"{gl}에는 {e.ptok}쪽으로 적혀 있는데 이 문서는 {last}쪽까지만 있고, 본문에서 이 제목을 찾지 못했습니다",
                                      toc_loc, None, None, e.group))
                beyond[-1]["_weak"] = "beyond"
                continue
            if unreadable(pages, e.pv):
                unread.append(finding("blocked", "그림쪽", f"{gl}가 가리키는 {e.ptok}쪽의 글자를 읽지 못함",
                                      f"{e.ptok}쪽은 글꼴 정보가 없어 글자를 읽을 수 없습니다 — 이 항목의 제목과 쪽번호는 "
                                      "눈으로 확인해 주세요", toc_loc, None, None, e.group))
                continue
            if blank_page(pages, e.pv):
                findings.append(finding("check", "없음", f"{gl}가 가리키는 {e.ptok}쪽은 빈 쪽 — 제목을 찾지 못함",
                                        f"{e.ptok}쪽에는 아무것도 없고, 본문에서 이 제목을 찾지 못했습니다 — 따로 인쇄하는 간지 자리인지, "
                                        "제목이나 쪽번호가 틀렸는지 확인해 주세요" + hint, toc_loc, None, None, e.group))
                continue
            if textless(pages, e.pv):
                # the TOC page has no text to read: a picture heading (간지 drawn as an image)
                pictures.append(finding("blocked", "그림쪽", f"{gl}가 가리키는 {e.ptok}쪽은 그림으로 된 쪽",
                                        f"{e.ptok}쪽에 글자로 된 제목이 없어 제목·쪽번호를 확인하지 못했습니다 — "
                                        f"그림으로 넣은 제목인지 눈으로 확인해 주세요" + hint, toc_loc, None, None, e.group))
                continue
            if e.why == "not-found" and e.pv is not None and T.label_only(e.title):
                # '서식 … 64' over '[서식1] 연간 운영 계획서', '[서식2] …' on page 64: the TOC names
                # the group only — not wrong, but no heading reads like it
                word = re.sub(r"[\W\d_]", "", e.title)
                pat = re.compile(r"[\[<〈【《(（]?\s*" + re.escape(word) + r"\s*\d{0,2}\s*[\]>〉】》)）]?\s*\S")
                lab = next((u for k, u in enumerate(body.units) if k > (body.toc_end or -1) and k not in listing
                            and u.kind != "running" and pat.match(u.spaced)
                            and pages.of(u)["value"] is not None and T.same_page(e.pv, pages.of(u)["value"])), None)
                if lab is not None:
                    findings.append(finding("check", "없음", f"{gl}에는 '{e.title}'만 적혀 있음",
                                            f"{e.ptok}쪽에 '{e.title}' 제목은 없고 '{lab.spaced[:30]}'처럼 번호·제목이 붙은 "
                                            f"제목이 있습니다 — 묶음 이름으로 적은 것인지 확인해 주세요",
                                            toc_loc, loc(lab, pages), None, e.group))
                    continue
            if opening and (e.why == "not-found" or (e.why == "order" and re.match(
                    r"\W*" + r"\s*".join(map(re.escape, re.sub(r"\W", "", e.core or e.key))) + r"(?!\w)", T.spaced(opening[0][4])))):
                # over places out of order only with the title as a word of its own ('○○광역시 경제현황', not
                # '교육과정 운영 …' for '교육')
                findings.append(finding("check", "없음", "따로 된 제목이 없음",
                                        f"{gl} 항목이 본문에 따로 된 제목으로 없고, 그 쪽의 더 긴 제목 앞머리에 붙어 있습니다",
                                        toc_loc, loc(body.units[opening[0][2]], pages, opening[0][4]), None, e.group))
                continue
            if e.pv is None and e.why == "not-found" and re.search(r"별첨|별책", e.ptok):
                findings.append(finding("check", "없음", f"'{e.ptok}'로 표시된 항목 — 본문에 없음",
                                        f"{gl}에 '{e.ptok}'로 적힌 항목이 본문에 없습니다. 별도 책자로 붙는지 확인해 주세요",
                                        toc_loc, None, None, e.group))
                continue
            k = longer_on_page(e, body, pages, listing, used) if e.why == "not-found" else None
            if k is not None:
                findings.append(finding("check", "제목", "본문 제목에 글자가 더 있음",
                                        f"본문 제목이 {gl} 항목을 그대로 담고 앞뒤에 글자가 더 있습니다", toc_loc,
                                        loc(body.units[k], pages), T.diff(e.title, body.units[k].spaced), e.group))
                continue
            if e.why == "listing-only" and e.pv is not None:
                k = next((c[0] for c in e.cands + e.nears + e.alts if c[0] in listing and
                          T.same_page(e.pv, pages.of(body.units[c[0]])["value"])), None)
                if k is not None:
                    findings.append(finding("check", "없음", "간지·목록에만 있는 제목",
                                            f"{gl}가 가리키는 쪽의 간지·목록에는 있지만 그 뒤에 따로 된 제목이 없습니다 — "
                                            "제목이 빠진 것인지 확인해 주세요", toc_loc, loc(body.units[k], pages), None, e.group))
                    continue
            who = person_on_page(e, body, pages) if e.why == "not-found" else None
            if who:
                findings.append(finding("check", "없음", "따로 된 제목 없이 글에만 이름이 있음",
                                        f"{gl} 항목이 그 쪽에 제목으로는 없고 글 안에 이름만 있습니다 — 그림으로 넣은 제목인지 확인해 주세요",
                                        toc_loc, None, None, e.group))
                continue
            findings.append(finding("error", "없음" if e.why != "order" else "순서",
                                    "본문에 없는 제목" if e.why != "order" else "목차 순서와 본문 순서가 다름",
                                    why + hint, toc_loc, None, None, e.group))
            if e.why == "not-found" and (e.fscore or 0) >= 0.8:
                findings[-1]["_weak"] = "seen"          # toc_find saw it when it checked the TOC against the body
            absent[(gname, e.seg)].append(findings[-1])
        told_cells, silent = row_differences(entries, doc, body, pages, listing)
        findings += told_cells
        if silent:
            doc.info.setdefault("row_silent", []).extend(silent)
        none, few = nowhere(entries, body, pages)
        if none:
            for f in findings[before:]:
                # found, but every page wrong: the whole book may have moved — the error to tell
                if f["sev"] == "error" and id(f) not in told_by_pdf and (few or not f["title"].startswith("쪽번호 다름")):
                    f.setdefault("_weak", "list")
    # a whole part of the TOC with (almost) no heading here: the other volume's, or pages left out of
    # this file — one finding, nothing of it was compared
    for (gname, seg), fs in absent.items():
        n = sum(1 for e in groups[gname] if e.seg == seg)
        if len(fs) >= 5 and len(fs) >= 0.8 * n and len({e.seg for es in groups.values() for e in es}) > 1:
            g = dict(fs[0])
            g.update(sev="blocked", kind="없음", title=f"본문에 없는 목차 부분 ({n}항목 중 {len(fs)}항목)",
                     reason=f"목차에서 '{fs[0]['toc']['text'].split('  …  ')[0][:40]}'부터 이어지는 부분의 제목이 본문에 거의 없습니다 — "
                            "여러 권으로 나뉜 책의 다른 권이거나 일부만 담긴 파일인지 확인해 주세요. 이 항목들은 대조하지 못했습니다")
            g["more"] = [{"toc": f["toc"]} for f in fs[1:]]
            ids = {id(f) for f in fs}
            findings = [f for f in findings if id(f) not in ids] + [g]
    # the same page shift at many entries of one list (every chapter's TOC page two after its
    # 간지 — measured on a 총회 자료): one finding — a convention, or pages that moved
    shifts = collections.defaultdict(list)
    for f in findings:
        if "_off" in f:
            shifts[(f.get("group"), f["_off"])].append(f)
    for (grp, off), fs in shifts.items():
        if len(fs) >= 3:
            gl = GROUP_NAME.get(grp, "목차")
            g = dict(fs[0])
            g.update(sev="error", title=f"{gl}의 쪽번호가 본문 제목보다 {abs(off)}쪽씩 {'뒤' if off > 0 else '앞'} ({len(fs)}곳)",
                     reason=f"{len(fs)}곳 모두 {gl}의 쪽이 본문 제목의 쪽보다 {abs(off)}쪽 {'뒤' if off > 0 else '앞'}입니다 — "
                            f"간지 다음 쪽을 가리키게 한 것인지, 쪽이 밀린 것인지 확인해 주세요")
            g["more"] = [{"toc": f.get("toc"), "body": f.get("body")} for f in fs[1:]]
            g.pop("_weak", None)
            ids = {id(f) for f in fs}
            findings = [f for f in findings if id(f) not in ids] + [g]
    for f in findings:
        f.pop("_off", None)
    # many entries past the last page: a file holding only part of the book (시안, 발췌)
    if len(beyond) >= 3:
        g = dict(beyond[0])
        g.update(sev="blocked", title=f"이 문서에 없는 쪽을 가리키는 목차 항목 {len(beyond)}개",
                 reason=f"목차가 이 문서의 마지막 쪽({last}쪽)보다 뒤를 가리키고, 그 제목들이 본문에 없습니다 — "
                        f"책의 일부만 담긴 파일(시안·발췌)인지 확인해 주세요. 이 항목들은 대조하지 못했습니다")
        g.pop("group", None)
        g["more"] = [{"toc": f.get("toc")} for f in beyond[1:]]
        findings.append(g)
    else:
        findings += beyond
    # entries pointing at picture pages: one finding when there are many
    if len(pictures) >= 3:
        g = dict(pictures[0])
        g["title"] = f"그림으로 된 쪽을 가리키는 목차 항목 {len(pictures)}개"
        g["reason"] = ("목차가 가리키는 쪽에 글자로 된 제목이 없습니다(그림·간지로 넣은 제목일 수 있음). "
                       "이 항목들의 제목과 쪽번호는 확인하지 못했으니 눈으로 확인해 주세요")
        g.pop("group", None)
        g["more"] = [{"toc": f.get("toc")} for f in pictures[1:]]
        findings.append(g)
    else:
        findings += pictures
    if len(unread) >= 3:
        g = dict(unread[0])
        g["title"] = f"글자를 읽지 못한 쪽을 가리키는 목차 항목 {len(unread)}개"
        g["reason"] = ("이 PDF는 일부 쪽의 글꼴 정보가 없어 글자를 읽을 수 없습니다. 이 항목들의 제목과 쪽번호는 "
                       "확인하지 못했으니 눈으로 확인하거나 한글 파일로 검사해 주세요")
        g.pop("group", None)
        g["more"] = [{"toc": f.get("toc")} for f in unread[1:]]
        findings.append(g)
    else:
        findings += unread
    # numbering written another way: the same way all over the book is one finding
    for (tp, bp), fs in forms.items():
        if len(fs) >= 3:
            first = fs[0]
            g = dict(first)
            if not bp:
                g["title"] = f"본문 제목에 번호가 보이지 않음 ({len(fs)}곳)"
                g["reason"] = (f"목차에는 '{tp}' 식 번호가 있는데 본문 제목에는 번호가 글자로 없습니다 — {len(fs)}곳. "
                               f"{BARE_WHY[pdf_mode]} 번호를 눈으로 확인해 주세요. "
                               f"예: {first['reason'].split(' — ')[0]}")
            else:
                g["title"] = f"목차와 본문의 번호 표기 방식이 다름 ({len(fs)}곳)"
                g["reason"] = (f"목차는 '{tp or '번호 없음'}', 본문은 '{bp}' 식으로 적었습니다 — 같은 방식이 {len(fs)}곳에 있습니다. "
                               f"의도한 표기인지 확인해 주세요. 예: {first['reason'].split(' — ')[0]}")
            g["more"] = [{k: f[k] for k in ("toc", "body", "diff") if f.get(k)} for f in fs[1:]]
            findings.append(g)
        else:
            findings += fs
    return findings


CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def number_step(text):
    """A numbered title → (its level, the part of the number it shares with its neighbours, its own number as text and
    value), or None: '1.4 …' → ('1.1', '1', '1.4', 4), '다. …' → ('가.', '', '다', 3), '<표 Ⅲ-4-7> …', '③ …'."""
    s, num, _ = T.scheme(text)
    lv = T.numbering_pattern(text) or s
    if s in ("장", "절", "항", "목", "표", "그림") and num.isdigit():
        return lv if s not in ("표", "그림") else s, "", num, int(num)
    if s == "가":
        return lv, "", num, T._GANADA.index(num) + 1
    m = re.fullmatch(r"(.+)[-‐–.．](\d+)", num) if s in ("dec", "표", "그림") else None
    if m:
        return f"{s if s != 'dec' else lv}#{len(re.findall(r'[-‐–.．]', num))}", re.sub(r"[‐–]", "-", m.group(1)), num, int(m.group(2))
    t = T.spaced(text)
    if t[:1] and t[0] in CIRCLED:
        return "①", "", t[0], CIRCLED.index(t[0]) + 1
    return None


def row_number(e):
    """The running number of a TOC table's row: its first cell that is a number ('연번 | 부서 | … | 사업명 | 쪽')."""
    return next((int(c) for c in e.row if re.fullmatch(r"\d{1,4}", c.strip())), None)


UNREAD = "{gl}에 있는 줄이지만 쪽번호가 없거나 읽히지 않아 검사하지 못했습니다 — 제목과 쪽번호를 직접 확인해 주세요"


def check_numbering(doc, groups, pages):
    """Numbers of the TOC that do not go on: left out, twice, or in the wrong order → (findings, unread). A number that
    stands in the TOC's own lines between the two entries is not left out: that line was not read as an entry, so it
    was not checked — unread, [(line, list)]: told as such (tell_unread)."""
    out, lost = [], []
    place = {u.i: k for k, u in enumerate(doc.units)}
    taken = {u.i for es in groups.values() for e in es for u in e.units}

    def unread(a, b, test, values):
        """The TOC's lines with these numbers between the entries a and b — None when one of them is not there."""
        ks = [place[u.i] for e in (a, b) for u in e.units if u.i in place]
        if not ks or not values:
            return None
        lines = doc.units[min(ks):max(ks) + 1]
        lines = [u for u in lines if u.toc or len(lines) <= 60]
        by = [[u for u in lines if test(u.spaced, v)] for v in values]
        return [u for us in by for u in us] if all(by) else None

    def told(gname, breaks, title, reason):
        """breaks: (entry before, entry after, number before, number after). One slip is one line: '14 → 16 → 15 → 17'."""
        runs = []
        for a, b, na, nb in breaks:
            if runs and runs[-1][0][-1] is a:
                runs[-1][0].append(b)
                runs[-1][1].append(nb)
            else:
                runs.append(([a, b], [na, nb]))
        say = lambda ns: f"{ns[0]} 다음 {ns[1]}" if len(ns) == 2 else " → ".join(ns)
        fs = [finding("check", "번호", f"{title} ({say(ns)})", reason, loc(es[1].units[-1], pages, es[1].title), None, None,
                      gname) for es, ns in runs]
        if len(fs) >= 3:                # numbers left out all over a list: one decision
            f = dict(fs[0], title=f"{title} ({len(fs)}곳)",
                     reason=f"{reason}: " + ", ".join(say(ns) for _, ns in runs[:12]) + (" …" if len(runs) > 12 else ""))
            f["more"] = [{"toc": x["toc"]} for x in fs[1:]]
            fs = [f]
        out.extend(fs)

    for gname, entries in groups.items():
        # a level is a way of numbering ('제1장', 'Ⅰ.', '1.' — all three can be 장/절 kinds in one
        # TOC: 'Ⅰ.' sections restart under each '제N장', measured); the first seen is the highest
        last, order, breaks = {}, [], []
        for e in entries:
            s = e.sch
            m = re.fullmatch(r"(\d+)[-‐–](\d+)", e.num or "") if s == "dec" else None
            if gname == "본문" and m and (int(m.group(1)) == 1 or ("1." in last and int(m.group(1)) in (last["1."][3], last["1."][3] + 1))):
                # '6-1.', '6-2.' between '5.' and '7.': the parts of 6; '1-1.' opens a list again
                # (a 질의답변서, measured)
                last["1."] = (e, "", m.group(1), int(m.group(1)))
            st = number_step(e.title)
            if st is None:
                continue
            lv, pre, num, n = st
            if lv not in order:
                order.append(lv)
            if lv in last:
                a, pre0, num0, n0 = last[lv]
                again = n == 1 and (gname == "본문" and not (pre and n0 == 1) or n0 > 1 and bool(pre))
                if pre == pre0 and n != n0 + 1 and not again:
                    test = lambda t, v: (number_step(t) or ("",) * 4)[:2] + ((number_step(t) or (0,) * 4)[3],) == (lv, pre, v)
                    lines = unread(a, e, test, range(n0 + 1, n) if n > n0 else [n - 1] if n > 1 else [])
                    if lines is None:
                        breaks.append((a, e, num0, num))
                    else:               # (a number in a cell of its own, its title read: nothing is missing)
                        lost += [(u, gname) for u in lines if u.i not in taken and not (
                            T.numbering_only(u.spaced) and any(x.i in taken for x in doc.units[place[u.i] + 1:place[u.i] + 2]))]
            last[lv] = (e, pre, num, n)
            for lower in order[order.index(lv) + 1:]:
                last.pop(lower, None)
        told(gname, breaks, f"{'목차' if gname == '본문' else gname} 번호가 건너뛰거나 겹침",
             "번호가 이어지지 않습니다 — 빠진 제목이 있거나 번호가 잘못됐을 수 있습니다" if gname == "본문"
             else f"{GROUP_NAME[gname]}의 번호가 이어지지 않습니다")
        # the running number of a TOC table — a column of numbers is one when nearly all of it goes up by one
        rows = [(k, e, n) for k, e in enumerate(entries) for n in [row_number(e)] if n is not None]
        steps = [b - a for (_, _, a), (_, _, b) in zip(rows, rows[1:])]
        if len(rows) >= 5 and sum(x == 1 for x in steps) >= 0.8 * len(steps):
            test = lambda t, v: re.match(rf"{v}(?!\S)", t) is not None
            breaks = []
            for (k, a, x), (m, b, y) in zip(rows, rows[1:]):
                if y == x + 1 or y == 1:
                    continue
                lines = unread(a, b, test, range(x + 1, y) if y > x else [])
                if lines is None:
                    breaks.append((a, b, str(x), str(y)))
                elif m - k < y - x:     # (the rows between were read, only not their number)
                    lost += [(u, gname) for u in lines if u.i not in taken]
            told(gname, breaks, f"{GROUP_NAME.get(gname, '목차')} 표의 연번이 건너뛰거나 겹침",
                 "연번이 이어지지 않습니다 — 행이 빠졌거나 연번을 잘못 적었을 수 있습니다")
    return out, lost


def tell_unread(lost, findings, pages):
    """The lines check_numbering met that no entry was read from, those not told already (check_reverse)."""
    said = {T.key(f["toc"]["text"]) for f in findings if f["title"].endswith("의 항목을 읽지 못함") and f.get("toc")}
    out = []
    for u, gname in lost:
        if u.key not in said:
            said.add(u.key)
            gl = GROUP_NAME.get(gname, "목차")
            out.append(finding("check", "누락", f"{gl}의 항목을 읽지 못함", UNREAD.format(gl=gl), loc(u, pages), None, None, gname))
    return out


_AGENDA = re.compile(r"\W*(?:회순|식순|회의순서|진행순서|행사순서|총회순서|의사일정)\W*")


_LIST_PAGE = re.compile(r"\s+\d{1,3}\s*(?:p|쪽)\s*$")


def check_listings(doc, groups, body, pages, listing):
    """간지·요약 목록: each line that stands for an entry must read exactly like it."""
    out = []
    hits = {e.hit for es in groups.values() for e in es if e.hit is not None}
    hits |= {e.fuzzy[0] for es in groups.values() for e in es if e.fuzzy}     # already reported as the heading
    sib = {}            # body position → entries it looks like
    # sibling lines: numbered like an entry, title similar, not that entry's heading
    by_num = collections.defaultdict(list)
    for gname, entries in groups.items():
        for e in entries:
            if e.sch and e.num:
                by_num[(e.sch, e.num)].append(e)
    for k, u in enumerate(body.units):
        if k in hits or len(u.key) > 120 or u.kind == "running":
            continue
        s2, n2, c2 = body.scheme(k)
        if not s2:
            continue
        for e in by_num.get((s2, n2), []):
            if T.similarity(e.core, c2) >= 0.4:
                sib.setdefault(k, []).append(e)
    # clusters: ≥ 2 sibling lines of consecutive entries, adjacent, same container — and
    # before both headings: a list stands in front of what it lists (numbered steps of a
    # case further on — '1) 슈퍼비전 의뢰', '2) 슈퍼비전 개최' — are not a list of
    # '1) 슈퍼비전의 개념', '2) 슈퍼비전의 기능')
    cluster = set(listing)
    import toc_doc
    placed = {c[0] for es in groups.values() for e in es for c in e.cands + e.nears + e.alts}
    for gname, entries in groups.items():
        nxt = {id(a): b for a, b in zip(entries, entries[1:])}
        for k, es in sib.items():
            for e in es:
                b = nxt.get(id(e))
                if b is None or (e.hit is not None and k > e.hit):
                    continue
                for j in range(k + 1, min(k + 4, len(body.units))):
                    if not same_block(body.units[j], body.units[k]):
                        break
                    if b.hit is not None and j > b.hit:
                        break
                    if b in sib.get(j, []) or any(c[0] == j for c in b.cands + b.nears):
                        cluster.update((k, j))
                    # only list lines or blank lines stand between list lines: a sentence
                    # after the line makes it a heading with its text (a 협약서 form's
                    # '제2조(용어의 정의)' — measured)
                    uj = body.units[j]
                    if uj.key and j not in sib and j not in placed and not list_split(uj):
                        break
    # the line between two list lines of the entries before and after (or right under the last one, or
    # over the first): this entry's, whatever is written there
    for gname, entries in groups.items():
        at = {}
        for n, e in enumerate(entries):
            ks = [c[0] for c in e.cands if c[0] in listing]
            if ks:
                at[n] = ks
        for n, e in enumerate(entries):
            if n in at or len(e.key) < 4:
                continue
            for p in at.get(n - 1, [None]):
                for q in at.get(n + 1, [None]):
                    if p is None and q is None or (p is not None and q is not None and not 1 < q - p <= 4):
                        continue
                    for k in (range(p + 1, q) if p is not None and q is not None else [p + 1] if q is None else [q - 1]):
                        if not 0 <= k < len(body.units) or k in listing or k in hits or k in placed or k in sib:
                            continue
                        u = body.units[k]
                        if u.kind != "running" and same_block(u, body.units[p if p is not None else q]) and \
                                T.similarity(e.key, T.key(list_split(u)[0]) if list_split(u) else u.key) >= \
                                (0.85 if p is None or q is None else 0.75):
                            sib[k] = [e]
                            cluster.add(k)
    # two lines only, then a sentence on: a heading and its first sub-heading with their text,
    # not a list (a 요약 chapter in the front matter: 'Ⅴ. …', '1. 매뉴얼 개요', then text — measured)
    runs, cur = [], []
    for k in sorted(cluster - set(listing)):
        if cur and k - cur[-1] > 3:
            runs.append(cur)
            cur = []
        cur.append(k)
    if cur:
        runs.append(cur)
    for r in runs:
        if len(r) == 2:
            j = r[-1] + 1
            uj = body.units[j] if j < len(body.units) else None
            if uj is not None and same_block(uj, body.units[r[-1]]) and j not in sib and not list_split(uj) and \
                    (len(uj.key) >= 15 or (len(uj.key) >= 4 and uj.key[0] in T.BULLETS)):
                cluster.difference_update(r)
    # the order of a meeting under its own title ('회 순' / '1. 성원보고' / '2. 총회 및 조합장 인사말') is no list of the TOC
    agenda = [k for k, u in enumerate(body.units) if _AGENDA.fullmatch(u.key)]
    for k in agenda:
        last = k
        for j in sorted(cluster - set(listing)):
            if last < j <= last + 4 and body.units[j].page == body.units[k].page:
                cluster.discard(j)
                last = j
    reported = set()
    for k in sorted(cluster):
        if k in hits or k in reported:
            continue
        u = body.units[k]
        es = sib.get(k, [])
        exact = [e for gs in groups.values() for e in gs if any(c[0] == k for c in e.cands)]
        if exact:
            continue
        if not es:
            continue
        sim = lambda e: T.similarity(e.core, body.scheme(k)[2])
        # the entry with the list line's own page number, if one has it; then the most similar —
        # and among nearly as similar ones (0.1), the one whose heading comes first after the list:
        # a list stands before what it lists (chapter 3's 간지 '4. 경력이동체계도' is chapter 3's
        # '4. 경력이동체계도(최종전)', not chapter 4's '4. 경력이동체계도(최종)' — a SQF report; a
        # plain 'first after' took '1) … 슈퍼비전의 목적' for '1) 현장 슈퍼바이저의 직무 · 10' — measured)
        sp0 = list_split(u)
        same_pg = [x for x in es if sp0 and T.page_value(sp0[1]) and T.page_value(x.ptok) == T.page_value(sp0[1])]
        pool = same_pg or es
        best = max(sim(x) for x in pool)
        close = [x for x in pool if sim(x) >= best - 0.1]
        at = lambda e: e.hit if e.hit is not None else (e.fuzzy[0] if e.fuzzy else None)
        after = [x for x in close if at(x) is not None and at(x) > k]
        if after:
            first_at = min(at(x) for x in after)
            e = max((x for x in after if at(x) == first_at), key=sim)
        else:
            e = max(close, key=sim)
        reported.add(k)
        import toc_doc
        sp = list_split(u)
        text = T.spaced(sp[0]) if sp else u.spaced
        ln = getattr(u, "line", None)
        if not sp and ln is not None and getattr(ln, "xs", None):
            # a list table's row: the title cell, not the cells beside it ('23. 동반성장 평가결과 |
            # ▪동반성장 평가결과 - 정기공시 …', '33. 장단기 차입금 현황 | ○○과' — measured)
            xs = [x for x in ln.xs if not x[0].isspace()]
            n = len(e.key)
            if len(xs) == len(u.key) and u.key.startswith(e.key) and n < len(xs) and \
                    (xs[n][1] - xs[n - 1][2] >= 0.9 * ln.size or
                     (xs[n][0] in T.BULLETS and xs[n][1] - xs[n - 1][2] >= 0.3 * ln.size)):
                text = T.spaced(body.cell_text(k, n))
            elif k in body.gaps:
                head = T.spaced(body.cell_text(k, body.gaps[k][0]))
                if T.similarity(T.key(head), e.key) > T.similarity(T.key(text), e.key):
                    text = head
        bare = lambda s: T.fold(s).replace("\x00", "")
        fe = bare(e.key)
        if not sp and fe.startswith(bare(u.key)) and len(bare(u.key)) < len(fe):
            # a list line wrapped onto the next line(s): '4. … 제도적' / '장치 마련 필요 · 31'
            acc, parts = u.key, [u.spaced]
            for j in range(k + 1, min(k + 4, len(body.units))):
                uj = body.units[j]
                if not same_block(uj, u):
                    break
                spj = list_split(uj)
                tj = T.spaced(spj[0]) if spj else uj.spaced
                # folded: a character the PDF could not read ('일￼가정') still lines up
                if not fe.startswith(bare(acc)) or len(bare(acc)) >= len(fe):
                    break
                # the next item of the list, not the rest of this one: a line with its own number
                # ('제6절 어선청년임대' / '제7절 수산종자…' on a 간지 — measured) or one that does not
                # go on where the TOC title goes on (a differing word right at the break still
                # shows: the line alone then differs from the TOC)
                if T.scheme(tj)[1] or bare(T.key(tj))[:1] != fe[len(bare(acc)):][:1]:
                    break
                acc += T.key(tj)
                parts.append(tj)
                reported.add(j)
                if spj:
                    sp = (" ".join(parts), spj[1])
                    break
            text = T.spaced(" ".join(parts))
        la, ra = T.split_lead(e.title)
        lb, rb = T.split_lead(text)
        if la != lb and T.key(ra) == T.key(rb):
            # only the bullet / dash in front differs ('- 제1호 안건 …' ↔ '제1호 안건 …'), maybe the spacing too
            what = ["줄 앞의 기호"] + (["띄어쓰기"] if doc.fmt != "pdf" and not spacing_ok(ra, [rb]) else [])
            out.append(finding("check", "간지", f"간지 목록: {'·'.join(what)}만 다름",
                               f"간지(또는 요약) 목록의 글이 목차와 {'·'.join(what)}만 다릅니다 (목차 '{la or '없음'}' / 간지 '{lb or '없음'}')",
                               loc(e.units[-1], pages, e.title), loc(u, pages, text), T.diff(e.title, text), e.group))
        elif T.key(text) == e.key:
            if doc.fmt != "pdf" and not spacing_ok(e.spaced, [text]):
                out.append(finding("check", "간지", "간지 목록의 띄어쓰기가 다름", "간지(또는 요약) 목록의 글이 목차와 띄어쓰기만 다릅니다",
                                   loc(e.units[-1], pages, e.title), loc(u, pages, text), T.diff(e.title, text), e.group))
        elif T.fold(T.key(text)) == T.fold(e.key) and len(T.key(text)) == len(e.key):
            f = char_finding(e.title, text, "목차", "간지", "간지", loc(e.units[-1], pages, e.title), loc(u, pages, text), e.group) \
                or finding("error", "간지", "간지 목록 글자 다름", "간지(또는 요약) 목록의 문장부호·기호가 목차와 다릅니다",
                           loc(e.units[-1], pages, e.title), loc(u, pages, text), T.diff(e.title, text), e.group)
            f["title"] = "간지 목록: " + f["title"]
            out.append(f)
        elif len(e.core or e.key) >= 2 and _ENCLOSE.sub("", T.key(text)) == _ENCLOSE.sub("", e.key):
            # (a middle dot left out inside the title, '장단기' for '장·단기', stays an error)
            out.append(finding("check", "간지", "간지 목록: 괄호·장식 문자만 다름", "글자는 같고 괄호·따옴표 같은 장식만 다릅니다",
                               loc(e.units[-1], pages, e.title), loc(u, pages, text), T.diff(e.title, text), e.group))
        elif T.lookalike_only(e.key, T.key(text)):
            out.append(finding("check", "간지", "간지 목록에 비슷하지만 다른 문자", "간지(또는 요약) 목록의 글이 목차와 다른 문자를 씁니다",
                               loc(e.units[-1], pages, e.title), loc(u, pages, text), T.diff(e.title, text), e.group))
        elif e.core and T.scheme(text)[2] == e.core and T.numbering_pattern(text) != T.numbering_pattern(e.title):
            # '제4장 매뉴얼 수요 조사' ↔ 'Ⅳ. 매뉴얼 수요 조사': generic reason, so it groups
            out.append(finding("check", "간지", "간지 목록: 번호 표기가 다름", "간지(또는 요약) 목록의 제목은 같고 번호를 적은 방식만 다릅니다",
                               loc(e.units[-1], pages, e.title), loc(u, pages, text), T.diff(e.title, text), e.group))
        else:
            out.append(finding("error", "간지", "간지 목록 글자 다름", "간지(또는 요약) 목록의 글이 목차·본문 제목과 다릅니다",
                               loc(e.units[-1], pages, e.title), loc(u, pages, text), T.diff(e.title, text), e.group))
            out[-1]["_weak"] = "listing"
        if sp and e.pv is not None and T.page_value(sp[1]) is not None and T.page_value(sp[1]) != e.pv:
            out.append(finding("error", "간지", f"간지 목록 쪽번호 다름 — 목차 {e.ptok} / 간지 {sp[1]}",
                               "간지(또는 요약) 목록에 적힌 쪽번호가 목차와 다릅니다",
                               loc(e.units[-1], pages, e.title), loc(u, pages, text), None, e.group))
    # a chapter title written again (간지 title) between the previous heading and this one —
    # unless another 장-kind entry of that number has that title ('1장 연구개요' on the pages of
    # 'Ⅰ. 연구 필요성 및 목적' under '제1장 연구 개요' — measured)
    same_num = collections.defaultdict(set)
    for es in groups.values():
        for e in es:
            if e.sch == "장":
                same_num[e.num].add(e.core)
    for gname, entries in groups.items():
        for ei, e in enumerate(entries):
            if e.sch != "장" or e.hit is None:
                continue
            lo, hi = window(entries, ei, body)
            for k in range(max(lo + 1, 0), min(hi, len(body.units))):
                if k == e.hit or k in reported or k in cluster:
                    continue
                s2, n2, c2 = body.scheme(k)
                if s2 == "장" and n2 == e.num and c2 and DECOR.sub("", c2) != DECOR.sub("", e.core) \
                        and T.similarity(c2, e.core) >= (0.4 if re.search(r"[가-힣]", c2) else 0.65) \
                        and c2 not in same_num.get(n2, ()) and _tier(body.units[k].text) in (None, _tier(e.title)) \
                        and _tier(e.title) in (None, _tier(body.units[k].text)):
                    u = body.units[k]
                    p, q = pages.of(u)["value"], pages.of(body.units[e.hit])["value"]
                    if p and q and p[0] == q[0] and isinstance(p[1], int) and isinstance(q[1], int) and abs(p[1] - q[1]) > 4:
                        continue            # far from the chapter: another document's 'Ⅲ …' inside a chapter
                    reported.add(k)
                    # wrapped onto the next line(s): 'Ⅱ. 국내 민간투자 사업추진 및' / '재원조달 방식 현황'
                    # (a list's line: its page aside, and the next item is no second line — 'Ⅰ. 경영 1p', '1. …')
                    acc, j = T.scheme(_LIST_PAGE.sub("", u.spaced))[2] or c2, k + 1
                    while j < min(k + 4, len(body.units)) and len(acc) < len(e.core) and e.core.startswith(acc) \
                            and not body.scheme(j)[1] and not _LIST_PAGE.sub("", " " + body.units[j].spaced).strip() == "":
                        acc += body.units[j].key
                        j += 1
                    t, c = DECOR.sub("", acc), DECOR.sub("", e.core)
                    if t == c:
                        continue
                    if t.startswith(c) or c.startswith(t):
                        # the title with its subtitle, or cut short ('발표 1 - …', '경영' for '경영부문'): a doubt,
                        # and check_running's to tell where it is a running head
                        if u.kind != "running":
                            out.append(finding("check", "간지", "같은 장 제목의 길이가 다른 곳",
                                               "간지나 장 표지에 적힌 장 제목이 목차 제목의 앞부분만이거나 뒤에 글자가 더 있습니다 — "
                                               "일부러 그렇게 적은 것인지 확인해 주세요",
                                               loc(e.units[-1], pages, e.title), loc(u, pages), T.diff(e.title, u.spaced), e.group))
                        continue
                    out.append(finding("error", "간지", "같은 장 제목이 다르게 적힌 곳",
                                       "간지나 장 표지에 적힌 장 제목이 목차·본문 제목과 다릅니다",
                                       loc(e.units[-1], pages, e.title), loc(u, pages), T.diff(e.title, u.spaced), e.group))
    return out


def _tier(text):
    """'part' (Part 04, 제2편, 제1부) or 'chap' (제4장, 4장, Chapter 4) — a book part and a
    chapter share the 장 scheme but are other levels ('Part 04 개인정보 보호법 시행령' ↔ the
    law's '제4장 …' inside it — 법령집, measured); None for any other numbering."""
    p = T.numbering_pattern(text).rstrip(" .．")
    if re.fullmatch(r"(?:PART|Part|part)\s*1|제1[편부]", p):
        return "part"
    if re.fullmatch(r"(?:CHAPTER|Chapter)\s*1|제1장|1\s*장", p):
        return "chap"
    return None


def in_margin(doc, u):
    """A PDF line in the head / foot band or on an edge strip (index tabs), in print no
    bigger than the text's (a 15pt item heading at the top of its pages is a heading)."""
    ln, p = u.line, doc.pages[u.page]
    if "body_size" not in doc.info:
        sizes = collections.Counter()
        for pg in doc.pages:
            for x in pg["lines"]:
                sizes[round(x.size * 2) / 2] += len(x.text)
        doc.info["body_size"] = sizes.most_common(1)[0][0] if sizes else 0
    if ln.size > doc.info["body_size"] + 1:
        return False
    import toc_doc
    x0, y0, x1, y1 = toc_doc.view_box(p, ln)
    return (y1 > p["h"] * 0.88 or y0 < p["h"] * 0.12 or
            x1 < p["w"] * 0.12 or x0 > p["w"] * 0.88)


# a running head this close to an entry's title (its number aside) is that title with a difference
RUN_NEAR = 0.75
LABEL = 8               # letters of a label before or after a title ('발표 ①', '[발제]', '논찬')
_ENDS = re.compile(r"^[^0-9A-Za-z가-힣]+|[^0-9A-Za-z가-힣?!%]+$")


def _titles(e):
    """An entry's title as a running head may carry it: with its number, without it, without a
    bracketed label in front — ornaments and brackets at the ends aside."""
    out = {_ENDS.sub("", k) for k in (e.key, e.core, re.sub(r"^[(\[<〈【《][^)\]>〉】》]{1,8}[)\]>〉】》]", "", e.key)) if k}
    return {k for k in out if len(k) >= 4}


_counts = functools.lru_cache(maxsize=1 << 14)(collections.Counter)


def _may_be_near(a, b):
    """Can similarity(a, b) reach RUN_NEAR? (difflib's own upper bounds: lengths, then letters)"""
    n = len(a) + len(b)
    return 2 * min(len(a), len(b)) >= RUN_NEAR * n and 2 * sum((_counts(a) & _counts(b)).values()) >= RUN_NEAR * n


def _running_verdict(e, text, ukey, s2, n2, c2, margin):
    """How a running text names entry e: None (it does not), or (rank, similarity, verdict) —
    verdict '' the title is all there, 'mark' · 'label' · 'part' a doubt, 'number' · 'letters' an error."""
    mine = {_ENDS.sub("", k) for k in (ukey, c2) if k}
    mine = {k for k in mine if len(k) >= 4}
    ts = _titles(e)
    if not mine or not ts:
        return None
    clash = bool(s2 and s2 == e.sch and n2 != e.num)        # another number of that level
    if mine & ts:
        return (9, 1.0, "number") if clash and c2 and len(c2) >= 4 else (9, 1.0, "")
    if clash:
        return None
    flat = lambda k: DECOR.sub("", k)
    pairs = [(flat(a), flat(t)) for a in mine for t in ts]
    for a, t in pairs:
        long, short = (a, t) if len(a) > len(t) else (t, a)
        if len(short) >= 6 and 0 < len(long) - len(short) <= LABEL and (
                long.endswith(short) or (long.startswith(short) and re.fullmatch(r"[가-힣A-Za-z]+\d{1,2}", long[len(short):]))):
            return 8, 1.0, ""                               # a label before it ('[발제] …') or after ('… 발표 1')
    same_num = bool(s2 and s2 == e.sch and n2 == e.num and c2)
    if not same_num and not any(a == t or (min(len(a), len(t)) >= 6 and (a.startswith(t) or t.startswith(a))) or
                                a[-10:] == t[-10:] for a, t in pairs) and \
            not any(_may_be_near(a, t) for a in mine for t in ts):
        return None             # the costly ratio only where it can matter (half of a 900-page book's time)
    sim = max(T.similarity(a, t) for a in mine for t in ts)
    if any(a == t for a, t in pairs):
        return 7, sim, "mark"
    for a, t in pairs:
        if min(len(a), len(t)) >= 6 and (a.startswith(t) or t.startswith(a)):
            # far longer than the title: another text that opens with its words, no doubt about the title
            return (6, sim, "part") if same_num or sim >= RUN_NEAR else None
        n = len(os.path.commonprefix([a[::-1], t[::-1]]))
        if n >= 10 and max(len(a), len(t)) - n <= LABEL // 2 + 2 and not re.search(r"\d", a[:-n] + t[:-n]):
            return 5, sim, "label"
    digits = lambda k: re.sub(r"\D", "", k)
    if (same_num and margin and T.similarity(c2, e.core) >= 0.5) or \
            (sim >= RUN_NEAR and digits(c2 or ukey) == digits(e.core or e.key)):
        return (4 if same_num else 3), sim, "letters"
    return None


RUNNING_WHY = {
    "mark": ("check", "문장부호가 다름", "머리말·꼬리말(또는 바탕쪽)의 글자는 목차와 같고 괄호·점·기호만 다릅니다"),
    "label": ("check", "제목 앞에 붙은 말이 다름", "머리말·꼬리말(또는 바탕쪽)의 제목은 목차와 같고 앞에 붙은 말만 다릅니다"),
    "part": ("check", "제목 길이가 다름", "머리말·꼬리말(또는 바탕쪽)이 목차 제목의 앞부분만 적었거나 뒤에 글자가 더 있습니다 — "
             "일부러 줄인 것인지 확인해 주세요"),
    "number": ("error", "번호가 다름", "쪽마다 반복되는 머리말·꼬리말(또는 바탕쪽)의 제목은 같은데 번호가 목차와 다릅니다"),
    "letters": ("error", "제목 글자 다름", "쪽마다 반복되는 머리말·꼬리말(또는 바탕쪽)의 제목이 목차·본문 제목과 다릅니다"),
}


def check_running(doc, groups, body, pages):
    """머리말·꼬리말·바탕쪽 (PDF: lines repeated at one place): a running text that names a
    chapter or section must read like it — and in the PDF stand on that chapter's pages."""
    import toc_doc
    out = []
    entries = groups.get("본문", [])
    if not entries:
        return out
    pdf = doc.fmt == "pdf"
    form = lambda t: re.sub(r"[\s.．]", "", T.numbering_pattern(t))       # 'Ⅰ 서 론' and 'Ⅱ. …' are one level
    at = lambda e: e.hit if e.hit is not None else e.fuzzy[0] if e.fuzzy else None
    chapters = []           # (physical page index of the heading, entry) — PDF only
    if pdf:
        # the chapters are the 장-kind entries numbered like the first one: 'Ⅰ.' sections under
        # '제1장' restart in each chapter (a 매뉴얼 개발 보고서 — measured)
        top = next((form(e.title) for e in entries if e.sch == "장"), None)
        chapters = [(body.units[e.hit].page, e) for e in entries
                    if e.sch == "장" and e.hit is not None and form(e.title) == top]
    # a heading repeated at the top of its pages (국감 답변서: the question on every page of
    # its answer) is judged at its entry already; a heading of the text the TOC does not list is
    # no title of the TOC with a difference
    own = {u.key for u in body.units if u.kind == "body"}
    for es in groups.values():
        for e in es:
            if at(e) is not None:
                span = body.units[at(e):at(e) + (e.span if e.hit is not None else e.fuzzy[1])]
                own.add("".join(x.key for x in span))
                own.update(x.key for x in span if x.kind == "running")   # a wrapped heading's first line
    own_ends = {_ENDS.sub("", k) for k in own}
    rank = {}
    # (without a numbering scheme, the word before the number: 'PART Ⅱ' is no '모듈 1')
    level = lambda e: (e.sch, form(e.title), "" if e.sch else (re.match(r"\W*([A-Za-z가-힣]+)\s*(?=[\dⅠ-Ⅻ])", e.title) or [""] * 2)[1])
    for e in entries:
        rank.setdefault(level(e), len(rank))

    def _past(e, us):
        """PDF: most pages of the running lines us lie past the next entry of e's level or a higher one. Lines on many
        pages only: a head misprinted on one page is the slip to tell, wherever its page stands."""
        if len({u.page for u in us}) < 3:
            return False
        r, k = rank[level(e)], entries.index(e)
        nxt = next((x for x in entries[k + 1:] if at(x) is not None and rank[level(x)] <= r
                    and body.units[at(x)].page > body.units[at(e)].page), None)
        return nxt is not None and 2 * sum(u.page >= body.units[at(nxt)].page for u in us) > len(us)
    # the TOC's own lines without a page ('Part Ⅲ' / '○○ 자격증 발급' over its sections): their heads are named by it
    tl = [u.spaced for u in doc.units if u.toc and u.kind == "body"]
    said = {_ENDS.sub("", k) for t in tl + [a + " " + b for a, b in zip(tl, tl[1:])]
            for k in (T.key(t), T.scheme(t)[2], toc_find.bare(t)[1]) if k}
    # each running text once: its places, the entry it names best
    texts = collections.OrderedDict()
    for u in doc.units:
        if u.kind != "running" or not 4 <= len(u.key) <= 80:
            continue
        text = u.spaced
        if pdf and doc.labels is not None and doc.labels[u.page] is not None:
            text = toc_doc.strip_own_page(text, doc.labels[u.page])
        ukey = T.key(text)
        if len(ukey) < 4:
            continue
        margin = not pdf or in_margin(doc, u)
        slot = (round(toc_doc.view_box(doc.pages[u.page], u.line)[1] / 4), u.style) if pdf else None
        t = texts.setdefault(ukey, {"text": text, "units": [], "margin": False, "slots": set(), "named": None})
        t["units"].append(u)
        t["margin"] = t["margin"] or margin
        t["slots"].add(slot)
    slots = set()           # places on the page (height, font) that carry titles of the TOC
    for ukey, t in texts.items():
        s2, n2, c2 = T.scheme(t["text"])
        best = None
        named = said & {_ENDS.sub("", k) for k in (ukey, c2) if k}
        for e in entries:
            v = _running_verdict(e, t["text"], ukey, s2, n2, c2, t["margin"])
            if v is not None and (best is None or v[:2] > best[0][:2] or (v[2] == "" and best[0][2] and v[0] == best[0][0])):
                best = (v, e)
        if best and best[0][2] and named:
            best = None
        t["named"] = best
        if best and best[0][2] == "":
            slots |= t["slots"]
    away = collections.OrderedDict()            # (chapter of the page, chapter named) → places
    for ukey, t in texts.items():
        if t["named"] is None:
            continue
        (_, _, verdict), e = t["named"]
        us = t["units"]
        # a line repeated inside the text area is a running head only where such lines carry the
        # TOC's titles ('3. 공시 등록 방법' under every item of a 매뉴얼 is a sub-heading — measured)
        if verdict and (t["margin"] or t["slots"] & slots) and ukey not in own and not any(u.key in own for u in us) \
                and _ENDS.sub("", ukey) not in own_ends:
            if pdf and verdict in ("letters", "part", "label") and at(e) is not None and _past(e, us):
                continue            # it runs on through the chapters after: the book's title, not this entry's
            if pdf and at(e) is not None and verdict in ("letters", "part", "label"):
                # a book's own title on all its pages ('○○법 법령집' beside the entry 'Part 04
                # ○○법 시행령') names no entry: most of its pages stand before the entry's heading
                p0 = body.units[at(e)].page
                if sum(u.page >= p0 - 2 for u in us) * 2 < len(us):
                    continue
            sev, title, why = RUNNING_WHY[verdict]
            out.append(finding(sev, "머리말", "머리말·꼬리말의 " + title, why, loc(e.units[-1], pages, e.title),
                               loc(us[0], pages, t["text"]), T.diff(e.title, t["text"]), "본문"))
            out[-1]["_pages"] = len({u.page for u in us})
        if pdf and not verdict and t["margin"] and any(ce is e for _, ce in chapters):
            # a chapter whose heading was not found has no pages of its own to compare with
            for u in us:
                cur = next((ce for pg, ce in reversed(chapters) if pg <= u.page), None)
                if cur is not None and cur is not e and cur.title != e.title and in_margin(doc, u):
                    away.setdefault((cur.n, e.n), (cur, e, []))[2].append(u)
    for cur, e, us in away.values():
        f = finding("error", "머리말", f"다른 장의 머리말 — '{e.title}'" + (f" ({len(us)}쪽)" if len(us) > 1 else ""),
                    f"이 쪽은 '{cur.title}' 장인데 머리말·꼬리말은 다른 장 제목입니다",
                    loc(cur.units[-1], pages, cur.title), loc(us[0], pages), None, "본문")
        if len(us) > 1:
            f["more"] = [{"body": loc(u, pages)} for u in us[1:]]
        out.append(f)
    return out


def _in_sequence(body, heads, claimed, sig, listed=()):
    """Body units that fill a gap in the numbering of a level the TOC lists: set
    like two or more of the TOC's headings (style and numbering scheme) — or like one, in a book
with no third line of that look — and
      * after its level's heading with the number before it, no line of that look between — or,
        numbered 1, right after a heading of a higher level (another numbering: 'Ⅱ.', '<○○○
        위원>') under most of whose like the TOC lists this level;
      * before its level's heading with the number after it, no line of that look between — or
        the last of its run (the next line of its look comes after a heading of another level);
      * or right before the heading a run of the TOC opens with, one number lower: a list that
        begins at 'Ⅱ.' left out the 'Ⅰ.' (dropping one entry was missed most often there —
        measured), unless the TOC has that number and its heading was not found (`listed`:
        (heading, number) of the entry just before each heading's entry).
    The look alone is not enough: headings set in the text's own font (a 국정감사 book's '1.'
    answers), deeper levels the TOC does not list ('1. 의결주문' under each 안건, '1.' under '2.
    관련 규정') share it; a TOC may list a level under some sections only ('1. 사업개요' under the
    later 절 of a 경영 report whose TOC lists only those 절)."""
    def look(k):
        s2, n2, _ = body.scheme(k)
        return (sig(body.units[k]), s2) if s2 and n2.isdigit() else None
    anchors = sorted(set(heads))
    pos = {k: n for n, k in enumerate(anchors)}
    by_look = collections.defaultdict(list)
    for k in anchors:
        if look(k):
            by_look[look(k)].append(k)
    alike = collections.defaultdict(list)          # every unit of a level's look, in order
    for k in range(len(body.units)):
        L = look(k)
        if L is not None and by_look.get(L):
            alike[L].append(k)
    # a level the TOC gives one heading of: only where the book has one more such line, the number beside it
    alike = {L: ks for L, ks in alike.items() if len(by_look[L]) >= 2 or len(ks) == 2}
    num = lambda k: int(body.scheme(k)[1])
    plook = lambda k: (sig(body.units[k]), body.scheme(k)[0])

    def covered(up, L):
        # the TOC lists level L under most headings like `up` (its next heading is of level L)
        like = [k for k in anchors if plook(k) == plook(up)]
        if len(like) < 2:
            return False
        under = sum(1 for k in like if pos[k] + 1 < len(anchors) and look(anchors[pos[k] + 1]) == L)
        return under >= 0.5 * len(like)
    out = set()
    block_of = getattr(body, "block_of", {})
    for L, ks in alike.items():
        for n, k in enumerate(ks):
            if k in claimed:
                continue
            blk = block_of.get(body.units[k].i)
            if blk is not None and blk.head < 0.5:
                continue            # a numbered sentence running on ('3. … 취약한 시스템을 데이터' / '…')
            m = num(k)
            before = ks[n - 1] if n else None          # the line of this look before it, after it
            after = ks[n + 1] if n + 1 < len(ks) else None
            j = bisect.bisect_left(anchors, k)
            up = anchors[j - 1] if j else None          # the TOC heading just before it
            nxt = anchors[j] if j < len(anchors) else None
            if nxt is not None and look(nxt) == L and after == nxt and num(nxt) == m + 1 and (nxt, str(m)) not in listed \
                    and not (up is not None and look(up) == L and num(up) <= m):
                out.add(k)
                continue
            if up is None:
                continue
            if look(up) == L:
                ok_a = before == up and m == num(up) + 1
            else:
                ok_a = m == 1 and body.scheme(up)[0] != L[1] and (before is None or before < up) \
                    and covered(up, L)
            if not ok_a:
                continue
            if nxt is not None and look(nxt) == L:
                ok_b = after == nxt and num(nxt) == m + 1
            else:
                ok_b = after is None or nxt is None or after > nxt
            if ok_b:
                out.add(k)
    return out


def check_first_page(groups, body, pages, listing):
    """A title printed again on top of every page of its text ('3. …' over each page of a question's answers): the
    TOC gives the first of them. An entry whose page is a later one, in a list whose other such
    entries (three or more, four for each) give the first, is a page error."""
    out = []
    for gname, entries in groups.items():
        first, late = 0, []
        for e in entries:
            if e.hit is None or e.why or e.pv is None or e.span != 1:
                continue
            h = body.units[e.hit]
            at = {}
            for i, n, how in e.cands:
                u = body.units[i]
                if n == 1 and not how and i not in listing and u.kind == "body" and (u.size, u.bold) == (h.size, h.bold):
                    p = pages.of(u)
                    if p["sure"] and p["value"] is not None:
                        at.setdefault(p["value"], u)
            v = pages.of(h)["value"]
            if v not in at or not T.same_page(e.pv, v) or not isinstance(v[1], int):
                continue
            k = v[1]
            while (v[0], k - 1) in at:
                k -= 1
            if k < v[1]:
                late.append((e, h, at[(v[0], k)]))
            elif (v[0], k + 1) in at:
                first += 1
        if late and first >= 3 and first >= 4 * len(late):
            gl = GROUP_NAME.get(gname, "목차")
            for e, h, u in late:
                p = pages.of(u)
                out.append(finding("error", "쪽번호", f"쪽번호 다름 — {gl} {e.ptok} / 본문 {p['text']}쪽",
                                   f"같은 제목이 {p['text']}쪽부터 쪽마다 찍혀 있습니다 — 이 {gl}의 다른 항목은 제목이 처음 나온 쪽을 적었습니다",
                                   loc(e.units[-1], pages, e.title), loc(u, pages), None, e.group))
                if pages.pdf is None:
                    out[-1]["_weak"] = "hwp"
    return out


def _unread(doc, groups):
    """The TOC's own lines that became no entry: heading unit → the TOC line it reads as (None: not in the TOC). A
    wrapped entry whose page stands alone, a little off its line, is not read (3 of 376 books, measured): the
    heading it names is in the TOC, so 'not in the TOC' would be wrong — and saying nothing hides an entry."""
    toc = [u for u in doc.units if u.toc]
    if not toc:
        return lambda u: None
    taken = {x.i for es in groups.values() for e in es for x in e.units}
    if doc.fmt == "pdf":
        at = {u.page for u in toc}
        near = lambda u: u.page in at
    else:
        lo, hi = toc[0].i - 6, front_toc_end(doc) + 6       # ('제1편 …' without a page, over the first entry)
        near = lambda u: lo <= u.i <= hi
    lines = [u for u in doc.units if u.key and u.kind == "body" and u.i not in taken and near(u) and not T.is_toc_title(u.text)]
    mine, text, start = {u.i for u in lines}, "", []
    for u in lines:
        start.append(len(text))
        text += u.key

    same = {u.key: u for u in reversed(lines)}

    def find(u):
        if len(u.key) < 6:
            return same.get(u.key) if u.i not in mine else None      # ('패널 토론')
        k = text.find(u.key) if u.i not in mine else -1
        return lines[bisect.bisect_right(start, k) - 1] if k >= 0 else None
    return find


def _own_style(doc, body, main, claimed, listing, groups):
    """HWP: units whose paragraph style only headings of the TOC have, but for this one ('**간지-제목' on three 간지,
    two of them in the TOC). The look rule needs three found headings and a place between them; a lecture book has
    two or three titles without a number, and one left out was told in 3 of 32 (measured; 16 with this). A style with
    two or more such paragraphs says nothing: a level the TOC lists in part ('국내문헌' / '해외문헌' under 참고문헌).
    A title that holds an entry's, or stands in one, is in the TOC, whatever place that entry was given ('사업안내' for
    'Ⅲ. (사업안내) R&D …', '기조강연 | … ○○○ (○○청 국장)', the 간지 of an entry found on the cover's list: 8 false lines
    without this); so is one among the TOC's other lines (`_unread`: an entry's second line, a part's title)."""
    bare = lambda t: T.fold(T.scheme(t)[2]).replace("\x00", "")
    hits = {body.units[e.hit].style for e in main} - {"", "바탕글", "Normal"}
    listed = [bare(e.title) for es in groups.values() for e in es]
    unread = _unread(doc, groups)
    rest, past = collections.defaultdict(list), -1
    for k, u in enumerate(body.units):
        if k <= past or u.style not in hits or k in claimed or k in listing or u.i <= body.toc_end \
                or u.kind == "running" or len(u.key) < 2 or body.numonly(k):
            continue
        past = body.run_end(k)
        core = bare(" ".join(x.spaced for x in body.units[k:past + 1]))
        if not any(core in t or len(t) >= 6 and t in core for t in listed) and unread(u) is None:
            rest[u.style].append(k)
    return {ks[0] for ks in rest.values() if len(ks) == 1}


def check_reverse(doc, groups, body, pages, listing):
    """Headings and captions that no TOC entry lists."""
    out = []
    claimed = set()
    for es in groups.values():
        for e in es:
            if e.hit is not None:
                claimed.update(range(e.hit, e.hit + e.span))
                claimed.update(e.range_at.get((e.hit, e.span), []))
            elif e.fuzzy:
                claimed.update(range(e.fuzzy[0], e.fuzzy[0] + e.fuzzy[1]))
    # the lines a found heading wraps onto are that heading (the TOC may list only its start:
    # '16-1. 임원 및 사무직 명단' for '… 명단 - 성명, 생년월일, 입사일 및' / '주요 경력' — measured)
    for k in sorted(claimed):
        claimed.update(range(k + 1, body.run_end(k) + 1))
    # the same heading again right after the one found, before the next found heading: one answer
    # in two parts ('31. … 고유 업무와 관련한' on p.45 and on p.46, two teams' answers — a 국정감사
    # book, measured) — in the TOC already. Before the found one, the TOC's page may not be the first.
    found = sorted({e.hit if e.hit is not None else e.fuzzy[0] for e in groups.get("본문", [])
                    if e.hit is not None or e.fuzzy})
    run_key = lambda k: "".join(body.keys[k:body.run_end(k) + 1])
    found_key = {h: run_key(h) for h in found}
    # a heading that opens a paragraph has the paragraph's (body text) look: not a heading look
    # (nor the weak places: a 간지's '위 원 ○ ○ ○' set like a TOC's '- 목 차 -' — measured)
    main = [e for e in groups.get("본문", []) if e.hit is not None and ("lead" not in e.why or e.hit in body.notes)
            and e.why != "words"]
    heads = [e.hit for e in main]
    # the alignment's pairs with a difference are headings too ('5. X' paired with '6. X' where
    # the TOC left an item out) — for the numbering rule below, not the look rule
    heads += [e.fuzzy[0] for e in groups.get("본문", []) if e.hit is None and e.fuzzy]
    if len(heads) >= 2:
        if doc.fmt == "pdf":
            sig = lambda u: u.style                                   # font + size
        else:
            sig = lambda u: (u.style, u.outline)
        distinct = set()
        if len(main) >= 3:
            hit_sig = collections.Counter(sig(body.units[e.hit]) for e in main)
            all_sig = collections.Counter(sig(u) for u in body.units)
            distinct = {s for s, n in hit_sig.items() if n >= 2 and all_sig[s] <= 2 * n + 3}
        es = groups.get("본문", [])
        at = lambda e: e.hit if e.hit is not None else e.fuzzy[0] if e.fuzzy else None
        listed = {(at(e), p.num) for p, e in zip(es, es[1:]) if at(e) is not None}
        in_seq = _in_sequence(body, heads, claimed, sig, listed)
        own = _own_style(doc, body, main, claimed, listing, groups) if doc.fmt != "pdf" else set()
        first, last = min(heads), max(heads)
        if len(main) >= 3:
            first, last = min(e.hit for e in main), max(e.hit for e in main)
        top_sig = {sig(body.units[e.hit]) for e in main if e.sch == "장"}
        missing, skip = [], set()
        rowed = [e for es in groups.values() for e in es if e.row]
        for k, u in enumerate(body.units):
            if k in claimed or k in skip or k in listing or not (2 <= len(u.key) <= 80) or u.caption \
                    or body.numonly(k) or u.kind == "running" or T.is_toc_title(u.text):
                continue
            s = sig(u)
            if s not in distinct and k not in in_seq and k not in own:
                continue
            if k not in in_seq and k not in own and not (first <= k <= last or (k > last and s in top_sig)):
                continue
            if re.search(r"(다|음|함|임|됨)[.。]?$", u.spaced) and len(u.key) > 30:
                continue
            end = body.run_end(k)
            skip.update(range(k + 1, end + 1))       # its wrapped lines: one heading, said once
            j = bisect.bisect_left(found, k)
            rk = run_key(k)
            if j and found_key[found[j - 1]] == rk:
                continue
            if j < len(found) and found_key[found[j]] == rk and len(rk) >= 4:
                h = found[j]
                hp, kp = pages.of(body.units[h]), pages.of(u)
                out.append(finding("check", "쪽번호", "같은 제목이 앞 쪽에도 있음",
                                   f"목차가 가리키는 {hp['text']}쪽 제목과 같은 글이 {kp['text']}쪽에 먼저 나옵니다 — "
                                   f"목차 쪽번호가 첫 쪽을 가리키는지 확인해 주세요", None, loc(u, pages),
                                   None, "본문"))
                continue
            if any(T.fold(u.key).endswith(T.fold(e.key)) and T.fold(T.key(strip_row(e, u.spaced))) == T.fold(e.key)
                   for e in rowed):
                continue            # the title of a TOC table's row, after the texts of its other cells
            missing.append(u)
        # a kind of heading the TOC never lists ('부칙' in a 규정집 — measured): said once in the reason
        first = lambda t: (t.split() or [""])[0]
        toc_first = {first(e.title) for es in groups.values() for e in es}
        words = collections.Counter(first(u.spaced) for u in missing)
        unread = _unread(doc, groups) if missing else None
        for u in missing:
            line = unread(u)
            if line is not None:
                out.append(finding("check", "누락", "목차의 항목을 읽지 못함", UNREAD.format(gl="목차"), loc(line, pages),
                                   loc(u, pages), None, "본문"))
                continue
            what = f"스타일 '{u.style}'" if doc.fmt != "pdf" else f"글꼴 {u.style}"
            w = first(u.spaced)
            why = f"목차의 다른 제목들과 같은 모양({what})인데 목차에 없습니다"
            if body.pos[u.i] in own:
                why = f"목차에 있는 제목에만 쓴 {what}인데 이 제목만 목차에 없습니다"
            if words[w] >= 3 and w not in toc_first and not re.fullmatch(r"[\dⅠ-ⅻ.()]+", w):
                why += f" — 목차에는 '{w}' 항목이 하나도 없으니, 일부러 뺀 것이면 넘어가세요"
            out.append(finding("check", "누락", "목차에 없는 제목", why, None, loc(u, pages), None, "본문"))
            out[-1]["_missing"] = (u.i, u.spaced)
    for gname in ("표", "그림"):
        es = groups.get(gname, [])
        if len(es) < 2:
            continue
        hit_styles = collections.Counter(body.units[e.hit].style for e in es if e.hit is not None)
        unread = _unread(doc, groups)
        for k, u in enumerate(body.units):
            if k in claimed or k in listing or len(u.key) > 150 or u.kind == "running":
                continue
            s2, n2, _ = body.scheme(k)
            if s2 != gname or not n2:
                continue
            auto = any(kind == (3 if gname == "그림" else 4) for kind, _ in u.autonum)
            if not (u.caption or auto or hit_styles.get(u.style, 0) >= 2):
                continue
            line = unread(u)
            if line is not None:
                out.append(finding("check", "누락", f"{GROUP_NAME[gname]}의 항목을 읽지 못함", UNREAD.format(gl=GROUP_NAME[gname]),
                                   loc(line, pages), loc(u, pages), None, gname))
                continue
            out.append(finding("check", "누락", f"{GROUP_NAME[gname]}에 없는 {gname} 제목",
                               f"본문에 {gname} 제목이 있는데 {GROUP_NAME[gname]}에 없습니다", None, loc(u, pages), None, gname))
    return out


# ═══════════════════════ combined mode ═══════════════════════

def pdf_only_lists(hdoc, pdoc, pages):
    """Combined mode: the PDF's TOC lists the HWP was not read to have — half of their lines or more no line of an
    HWP list: [(entries, what the PDF alone says of them)]. Without this they would go unsaid: the letters are the
    same in both files, so nothing differs (a table of 152 projects, 2026-12-22)."""
    keys = {(e.key, e.ptok) for e in hdoc.entries}
    lines = {pages.pdfmap[u.i].i for e in hdoc.entries for u in e.units if u.i in pages.pdfmap}
    by_sec = collections.defaultdict(list)
    for e in pdoc.entries:
        by_sec[e.sec].append(e)
    out = []
    for es in by_sec.values():
        new = [e for e in es if (e.key, e.ptok) not in keys and not any(u.i in lines for u in e.units)]
        if len(new) >= 3 and 2 * len(new) >= len(es):
            out.append((new, [f for e in new for f in pages.pdf_told.get(e.title + "  …  " + e.ptok, [])]))
    return out


def chapter_titles_in_print(findings, pages):
    """Combined mode: a chapter title written otherwise on its 간지 or at the head of its pages that the PDF alone tells
    (in the HWP the number stands in a box of its own, or the TOC line lacks it). Of the heads only those on 3 pages or
    more: a line printed at the same height on one page is a table's title (measured). The line 'not in the TOC' for
    that same title goes: this says what it is."""
    of = lambda f: {k for x in [f] + (f.get("more") or []) if x.get("body")
                    for k in (T.key(x["body"]["text"]), T.scheme(x["body"]["text"])[2]) if k}
    said = {k for f in findings if f["sev"] == "error" for k in of(f)}
    new = []
    for fs in list(pages.pdf_told.values()):
        for f in fs:
            if f["sev"] == "error" and "_weak" not in f and not of(f) & said and (
                    f["title"] == "같은 장 제목이 다르게 적힌 곳" or
                    f["title"] == "머리말·꼬리말의 제목 글자 다름" and f.get("_pages", 0) >= 3):
                said |= of(f)
                new.append(dict(f))
    keys = {k for f in new for k in of(f)}
    return [f for f in findings if "_missing" not in f or T.key(f["_missing"][1]) not in keys] + new


def printed_at(pdoc, told=None):
    """{(key, page token) and the entry line's unit.i: findings} of the PDF's TOC entries whose title the PDF
    alone finds on the very page the TOC says, with what it says about each (nothing: the title is right).
    The print is the truth both files are checked against."""
    pages = Pages(pdoc, None, pdoc)
    groups, body, _, findings = analyse(pdoc, pages, True)
    told = collections.defaultdict(list) if told is None else told
    for f in findings:
        for x in [f] + (f.get("more") or []):
            if x.get("toc"):
                g = {k: v for k, v in f.items() if k not in ("more", "toc", "body", "diff")}
                g.update({k: x[k] for k in ("toc", "body", "diff") if x.get(k)})
                g["title"] = re.sub(r" \(\d+곳\)$", "", g["title"])
                told[x["toc"]["text"]].append(g)
    out = {}
    for es in groups.values():
        for e in es:
            k = e.hit if e.hit is not None else e.fuzzy[0] if e.fuzzy else None
            if k is None or e.pv is None:
                continue
            if body.units[k].kind == "running" and (e.hit is None or body.units[k].key != e.key):
                continue            # (the title word for word, repeated at the top of its pages: its first page is the place)
            p = pages.of(body.units[k])
            if p["value"] is not None and T.same_page(e.pv, p["value"]):
                out[(e.key, e.ptok)] = out[e.units[-1].i] = told[e.title + "  …  " + e.ptok]
    return out


def map_to_pdf(hdoc, pdoc, need):
    """HWP unit → PDF unit for the units in `need`: equal text, and the k-th HWP
    occurrence of that text ↔ the k-th PDF occurrence (counts must agree)."""
    pbody = Body(pdoc)
    pbody.set_units([u for u in pdoc.units if u.kind == "body" and u.key])
    # both sides counted alike — one unit or 1–3 joined: the PDF line on p.2 of a summary table
    # once paired with the HWP heading on p.13 because the HWP's p.2 copy was two boxes and only
    # single HWP units were counted (시행계획(안) HWPX, measured)
    hbody = Body(hdoc)
    hbody.set_units([u for u in hdoc.units if u.kind == "body" and u.key])
    out, cache = {}, {}
    for u in need:
        if u.key not in cache:
            cache[u.key] = ([pbody.units[i] for i, n, how in pbody.exact(u.key) if not how],
                            [hbody.units[i].i for i, n, how in hbody.exact(u.key) if not how])
        pcs, hs = cache[u.key]
        if not pcs:
            # a symbol-font character prints as something else in the PDF: folded, same counting rule
            fk = T.fold(u.key)
            if ("f", fk) not in cache:
                cache[("f", fk)] = ([pbody.units[i] for i, n, how in pbody.exact(fk, fold=True) if not how],
                                    [hbody.units[i].i for i, n, how in hbody.exact(fk, fold=True) if not how])
            pcs, hs = cache[("f", fk)]
        if pcs and len(pcs) == len(hs) and u.i in hs:
            out[u.i] = pcs[hs.index(u.i)]
    return out


def _toc_line_in_pdf(e, pdoc):
    """Is the TOC line of HWP entry e printed in the PDF: its title with its page number before
    or after it (leaders and spaces aside), on one line or wrapped over several (a 국감 질의
    title runs to 8 PDF lines)?"""
    if getattr(pdoc, "_toc_keys", None) is None:
        import toc_doc
        # leaders: a run of three, or any run right before the page number ('상황 · 1', '것인지·· 9'
        # — a tab leader the PDF draws short, measured) — not the '.' of '1.'
        L = re.escape(toc_doc.LEADER_CHARS)
        strip = re.compile(f"[{L}]{{3,}}|[{L}]+(?=[0-9ivxlcIVXLC]+$)")
        pdoc._toc_keys = [strip.sub("", u.key) for u in pdoc.units if u.key]
        pdoc._toc_first = collections.defaultdict(list)
        for i, k in enumerate(pdoc._toc_keys):
            pdoc._toc_first[k[:4]].append(i)
    ks = pdoc._toc_keys
    pt = re.sub(r"\s", "", e.ptok)
    for p in {pt, pt.lstrip("0") or pt}:
        for target in (e.key + p, p + e.key):
            for i in pdoc._toc_first.get(target[:4], []):
                joined = ""
                for k in ks[i:i + 12]:
                    joined += k
                    if not target.startswith(joined):
                        break
                    if joined == target:
                        return True
    return False


def compare_tocs(hgroups, pgroups, pages_h, pages_p):
    """The HWP's TOC against the PDF's TOC: a difference means they may not be the same 판.
    Read differences are not 판 differences: a merged table cell ('구두질의') read into one side
    only, or a wrapped line joined on one side — same page and one title inside the other."""
    out = []
    import difflib
    al = pages_h.aligned
    if al is not None:
        # by the letters on the TOC's pages, not by how each side was read into entries
        pkeys = {(e.key, e.ptok) for es in pgroups.values() for e in es}
        hkeys = {(e.key, e.ptok) for es in hgroups.values() for e in es}
        hgroups = {g: [e for e in es if (e.key, e.ptok) not in pkeys and not al.same_line(e.units)] for g, es in hgroups.items()}
        pgroups = {g: [e for e in es if (e.key, e.ptok) not in hkeys and not al.in_hwp(e.units)] for g, es in pgroups.items()}
    for g in ("본문", "표", "그림"):
        a, b = hgroups.get(g, []), pgroups.get(g, [])
        if not a and not b:
            continue
        if al is None and (not a or not b):
            # one side found no such list. HWP has it: is each line (title + page number, either
            # order — '01 ○○의 이해', the 교육 자료 layout the PDF reader does not take
            # as a TOC) printed in the PDF? Then nothing differs. Else one finding listing them.
            have, side, other = (a, "HWP", "PDF") if a else (b, "PDF", "HWP")
            pg = pages_h if a else pages_p
            miss = have
            if a:
                miss = [e for e in a if not _toc_line_in_pdf(e, pages_p.doc)]
                if not miss:
                    continue
            rows = [{"toc": loc(e.units[-1], pg, f"{e.title} … {e.ptok}")} for e in miss]
            f = finding("check", "판", f"{other}에서 {GROUP_NAME[g]}를 찾지 못함 — {side}에는 {len(have)}항목"
                        + (f" (그중 {len(miss)}항목이 {other}에 없음)" if a and len(miss) < len(have) else ""),
                        f"{other}의 {GROUP_NAME[g]} 쪽이 빠졌거나, {other}에서 목차 모양을 읽지 못했습니다 — "
                        f"{other}의 {GROUP_NAME[g]} 쪽을 눈으로 확인해 주세요", rows[0]["toc"], None, None, g)
            if len(rows) > 1:
                f["more"] = rows[1:]
            out.append(f)
            continue
        sm = difflib.SequenceMatcher(None, [(e.key, e.ptok) for e in a], [(e.key, e.ptok) for e in b], autojunk=False)
        diffs = []
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                continue
            xs, ys = a[i1:i2], b[j1:j2]
            # inside the block, pair entries by page token; a paired entry whose title holds the
            # other's is a read difference
            sub = difflib.SequenceMatcher(None, [e.ptok for e in xs], [e.ptok for e in ys], autojunk=False)
            for op2, a1, a2, b1, b2 in sub.get_opcodes():
                if op2 == "equal":
                    for ea, eb in zip(xs[a1:a2], ys[b1:b2]):
                        if not (min(len(ea.key), len(eb.key)) >= 2 and (ea.key in eb.key or eb.key in ea.key)):
                            diffs.append((ea, eb))
                else:
                    xa, yb = xs[a1:a2], ys[b1:b2]
                    for t in range(max(len(xa), len(yb))):
                        diffs.append((xa[t] if t < len(xa) else None, yb[t] if t < len(yb) else None))
        if not diffs:
            continue
        rows = []
        for ea, eb in diffs:
            ta = f"{ea.title} … {ea.ptok}" if ea else "(없음)"
            tb = f"{eb.title} … {eb.ptok}" if eb else "(없음)"
            rows.append({"toc": loc(ea.units[-1], pages_h, ta) if ea else None,
                         "body": loc(eb.units[-1], pages_p, tb) if eb else None, "diff": T.diff(ta, tb)})
        f = finding("check", "판", f"HWP와 PDF의 {GROUP_NAME[g]}가 다름 ({len(rows)}곳)" if len(rows) > 1
                    else f"HWP와 PDF의 {GROUP_NAME[g]}가 다름",
                    (f"HWP {len(a)}항목 / PDF {len(b)}항목 — 같은 자리의 항목이 다릅니다. 다른 판이거나, 한쪽 목차를 "
                     "잘못 읽었을 수 있습니다") if al is None else
                    "HWP의 목차 글과 PDF에 찍힌 목차 글이 다릅니다 — 다른 판이거나, PDF에서 글자가 그림으로 찍힌 것일 수 있습니다",
                    rows[0]["toc"], rows[0]["body"], rows[0]["diff"], g)
        if len(rows) > 1:
            f["more"] = [{"toc": r["toc"], "body": r["body"], "diff": r["diff"]} for r in rows[1:]]
        out.append(f)
    return out


def _pdf_same(hkey, e, pk, before, last):
    """The PDF text pk (lines joined; `before` = the key before the last line `last`) prints
    the HWP heading hkey: the same text (counted apart / a symbol-font character / a word drawn
    twice for a shadow or outline effect — 'Ⅱ. 2025년도 2025년도 주요성과', measured); its
    printed part covers the TOC's whole text (a long heading running on past the sheet); the
    heading ends inside the last line joined (the next paragraph's words after it); a heading
    that opens its paragraph, the article's text after it; or the heading then a wide gap and
    another table cell on the same line ('2. 비급여 관리 필요   ○○총괄과 …', measured)."""
    if pk == hkey or T.fold(pk) == T.fold(hkey) or _undouble(pk) == hkey:
        return True
    if hkey.startswith(pk) and len(pk) >= len(e.key):
        return True
    if not pk.startswith(hkey) or len(pk) == len(hkey):
        return False
    if "lead" in e.why or (before is not None and len(hkey) > len(before)):
        return True
    return _cell_gap(last, len(hkey) - len(before or ""))


def _cell_gap(pu, n):
    """A wide gap after the first n characters of the PDF line: what follows is another cell."""
    ln = getattr(pu, "line", None)
    if ln is None or not getattr(ln, "xs", None):
        return False
    xs = [x for x in ln.xs if not x[0].isspace()]
    if len(xs) != len(pu.key) or not 0 < n < len(xs):
        return False
    return xs[n][1] - xs[n - 1][2] > 1.5 * ln.size


_DOUBLE = re.compile(r"(.{2,}?)\1")


def _undouble(k):
    """A key with each piece repeated right after itself kept once."""
    prev = None
    while prev != k:
        prev, k = k, _DOUBLE.sub(r"\1", k)
    return k


def _printed(w, joined, al):
    """Is the HWP heading (toc_both's place w) printed there: all its letters, or all but its number
    where the line shows no other number (one drawn as a picture, or apart: a big '01.' on a cover)."""
    if w["share"] == 1 or w["letters"] in w["text"]:
        return True
    s2, n2, c2 = T.scheme(joined)
    core = toc_both.letters(c2) if s2 and c2 else ""
    if len(core) < 2 or core not in w["text"]:
        return False
    line = al.P.unit(w["at"] + w["text"].index(core))
    s3, n3, _ = T.scheme(line.spaced)
    return not s3 or n3 == n2


def check_pdf_headings(groups, body, pages, pdoc, same_count, blank):
    """Combined mode: a located HWP heading the PDF does not print with the same text. The
    PDF line most like it — on the sheet 한글 draws it on (± 1), or between the PDF sheets of
    the neighbouring headings — is what was printed, and is judged against the TOC: the
    print may differ although the HWP agrees (measured: a 시안 HWP whose 표·그림 numbers 한글
    2010 and 2022 both draw as 'Ⅰ-1', while the delivered PDF prints 'Ⅰ-2' and 'Ⅰ-21'; the
    PDF-only check saw it, the combined check said only 'PDF에서 찾지 못한 제목 5개').
    Not found at all → one check that lists every place."""
    import toc_doc
    out, lost = [], []
    ppages = Pages(pdoc, None, pdoc)
    pentry = {pe.units[-1].i: pe for es in group_entries(pdoc).values() for pe in es}
    lines = collections.defaultdict(list)
    for pu in pdoc.units:
        # a repeated line's first page too: a question title repeated at the top of its
        # answer's pages is printed there (국감 답변서 — 9 'PDF에서 찾지 못한 제목', measured)
        if (pu.kind == "body" or pu.first_run) and pu.key and not pu.toc and len(pu.key) <= 150:
            lab = pdoc.labels[pu.page] if pdoc.labels else None
            if lab is not None and in_margin(pdoc, pu) and toc_doc.strip_own_page(pu.raw, lab) != pu.raw:
                continue                # a head with the page's own number ('… 경영분석 13') that stands on one page only
            lines[pu.page].append(pu)

    def sheet(e):
        pu = pages.pdfmap.get(body.units[e.hit].i) if e.hit is not None else None
        return pu.page if pu is not None else None

    for gname, es in groups.items():
        gl = GROUP_NAME.get(gname, "목차")
        sheets = [sheet(e) for e in es]
        for ei, e in enumerate(es):
            if e.hit is None or (sheets[ei] is not None and pages.aligned is None):
                continue
            u = body.units[e.hit]
            if blank(u):
                continue
            us, joined = body.joined(e.hit, e.span, e.why)
            hkey = T.key(joined)
            if len(hkey) < 2:
                continue
            w = None
            if pages.aligned is not None:
                w = pages.aligned.where(us, first=len(toc_both.letters(joined)))
                if w is not None and _printed(w, joined, pages.aligned):
                    continue
                pu = pages.pdfmap.get(u.i)
                if pu is not None and T.fold(pu.key) == T.fold(hkey):
                    continue                    # printed, in another order than the HWP's (a text box)
            cand = set()
            hg = pages.hangul.get(u.i) if (pages.hangul and same_count) else None
            if hg is not None:
                cand |= {hg[1] - 2, hg[1] - 1, hg[1]}
            p0 = next((s for s in reversed(sheets[:ei]) if s is not None), None)
            p1 = next((s for s in sheets[ei + 1:] if s is not None), None)
            if p0 is not None and p1 is not None and 0 <= p1 - p0 <= 8:
                cand |= set(range(p0, p1 + 1))
            elif p0 is not None and p1 is None:
                cand |= set(range(p0, p0 + 4))
            elif p1 is not None and p0 is None:
                cand |= set(range(max(0, p1 - 3), p1 + 1))
            near = None
            if w is not None and w["pages"][1] - w["pages"][0] <= 3:
                # between the letters around it: a title like it further on is another heading ('<표
                # Ⅰ-16> 전문가/수요자 감수 개요' for '<표 Ⅰ-17> 전문가 감수 결과', a picture there — measured)
                cand |= set(range(w["pages"][0], w["pages"][1] + 1))
                near = {x.i for x in pages.aligned.lines(w)}
            if e.pv is not None:
                cand |= {pi for pi, lab in enumerate(pdoc.labels or []) if lab is not None and T.same_page(e.pv, lab)}
            num, core = toc_find.bare(joined)
            after = {core + num, core + num.strip(".)")} if num and len(core) >= 4 else set()      # its number under the title
            best, same = None, False            # (similarity, text, PDF unit, key, key before the last line)
            for s in sorted(cand):
                ls = lines.get(s, [])
                for j, pu in enumerate(ls):
                    # a heading wrapped over several PDF lines (a 국감 질의 title runs to 3–4):
                    # join while the joined text is still shorter than the HWP heading
                    k, txt, before = pu.key, pu.spaced, None
                    for m in range(j, min(j + 12, len(ls))):
                        if m > j:
                            before = k
                            k, txt = k + ls[m].key, txt + " " + ls[m].spaced
                        if _pdf_same(hkey, e, k, before, ls[m]) or k in after or (after and k == core and any(
                                len(x.key) <= 4 and re.sub(r"\D", "", x.key) == re.sub(r"\D", "", num) != "" for x in ls)):
                            same = True
                            break
                        sim = T.similarity(hkey, k) if near is None or pu.i in near else 0.0
                        if sim and (best is None or sim > best[0]):
                            best = (sim, txt, pu, k, before)
                        if len(k) >= len(hkey):
                            break
                    if same:
                        break
                if same:
                    break
            if same:
                # any place near there that prints the heading's text is enough: the most
                # similar line can be a shorter piece of it ('9. (○○진흥원)' above its
                # wrapped rest — a 질의답변서, measured)
                continue
            if best is None or best[0] < 0.6 or (near is not None and _SENTENCE_END.search(best[1])
                                                 and not _SENTENCE_END.search(joined)):
                # (nothing like it, or a sentence that names it: '안건상정 「○○ 의결의 건」을 상정합니다.')
                lost.append((e, T.spaced(joined)))
                continue
            sim, ptxt, pu, pk, before = best
            s2, _, c2 = T.scheme(joined)
            nk = hkey[:-len(c2)] if s2 and c2 and hkey.endswith(c2) else ""
            alone = next((x for s in sorted(cand) for x in lines.get(s, []) if nk and x.key == nk and e.pv is not None
                          and pdoc.labels and pdoc.labels[s] is not None and T.same_page(e.pv, pdoc.labels[s])), None)
            if alone is not None and (pk == nk or pu.page != alone.page):
                out.append(finding("check", "판", "인쇄본(PDF)에 제목의 번호만 글자로 있음",
                                   "PDF의 그 쪽에는 제목의 번호만 글자로 있고 제목은 없습니다 — 그림이나 윤곽선으로 찍힌 제목일 수 있으니 "
                                   "눈으로 확인해 주세요", loc(e.units[-1], pages, e.title + "  …  " + e.ptok), loc(alone, ppages),
                                   None, e.group))
                continue
            if hkey in pk and body.exact(pk.replace(hkey, "", 1)):
                continue                        # two captions side by side read as one PDF line, both HWP text
            toc_loc = loc(e.units[-1], pages, e.title + "  …  " + e.ptok)
            body_loc = loc(pu, ppages, ptxt)
            hwp_txt = T.spaced(joined)
            at = f"PDF {body_loc['page']}쪽" if body_loc["page"] != "?" else f"PDF {body_loc['phys']}번째 쪽"
            pt = pages.pdfmap.get(e.units[-1].i)
            pe = pentry.get(pt.i) if pt is not None else None
            same_toc = pe is not None and pe.key == e.key
            why_toc = "" if same_toc else " (PDF 목차의 이 항목은 따로 확인하지 못함)"
            if pk == e.key:
                out.append(finding("check", "판", "HWP 제목과 PDF 제목이 다름 — PDF는 목차와 같음",
                                   f"HWP에는 '{hwp_txt}', {at}에는 '{ptxt}'로 있습니다 — "
                                   f"PDF가 이 HWP와 다른 판일 수 있습니다", toc_loc, body_loc, T.diff(hwp_txt, ptxt), e.group))
            elif T.lookalike_only(e.key, pk) or (len(e.key) >= 2 and DECOR.sub("", e.key) == DECOR.sub("", pk)):
                # generic reason: many of one kind (a dash the PDF font does not map to a character) group
                out.append(finding("check", "판", "인쇄본(PDF) 제목이 목차와 조금 다름",
                                   "PDF에 찍힌 제목이 목차·HWP 제목과 비슷하게 보이는 문자·괄호·점만 다릅니다 — PDF 글꼴에 "
                                   "따라 그 문자가 글자로 읽히지 않았을 수도 있으니 PDF의 그 쪽을 눈으로 확인해 주세요",
                                   toc_loc, body_loc, T.diff(e.title, ptxt), e.group))
            elif T.fold(pk) in {T.fold(x) for x in (e.core, T.scheme(joined)[2]) if x and x not in (e.key, hkey)}:
                out.append(finding("check", "판", "인쇄본(PDF) 제목에 번호가 보이지 않음",
                                   "HWP 제목에는 번호가 있는데 PDF의 그 제목에는 글자로 없습니다 — 그림이나 윤곽선으로 찍힌 "
                                   "번호일 수 있으니 PDF의 그 쪽을 눈으로 확인해 주세요",
                                   toc_loc, body_loc, T.diff(e.title, ptxt), e.group))
            else:
                out.append(finding("error", "판", f"인쇄본(PDF) 제목이 {gl}와 다름",
                                   f"HWP 제목은 '{hwp_txt}'인데 {at}에는 '{ptxt}'로 찍혀 있습니다 — "
                                   f"PDF가 이 HWP와 다른 판이거나, 인쇄할 때 자동 번호·글자가 달라졌습니다{why_toc}",
                                   toc_loc, body_loc, T.diff(e.title, ptxt), e.group))
                out[-1]["_weak"] = "print"
    if lost:
        rows = [{"toc": loc(e.units[-1], pages, e.title + "  …  " + e.ptok), "body": loc(body.units[e.hit], pages, txt)}
                for e, txt in lost]
        f = finding("check", "판", f"PDF에서 같은 글을 찾지 못한 제목 {len(lost)}개",
                    "HWP의 이 제목들이 PDF의 그 쪽 근처에 글자로 없습니다 — 다른 판이거나, PDF에서 그림·윤곽선으로 "
                    "찍혀 글자를 읽지 못한 것일 수 있습니다. PDF의 그 쪽을 눈으로 확인해 주세요",
                    rows[0]["toc"], rows[0]["body"])
        if len(rows) > 1:
            f["more"] = rows[1:]
        out.append(f)
    return out


# ═══════════════════════ run ═══════════════════════

def group_entries(doc):
    groups = collections.OrderedDict()
    for e in doc.entries:
        groups.setdefault(e.group, []).append(e)
    return groups


def analyse(doc, pages, pdf_mode):
    """Locate every entry and collect the findings for one document."""
    body = Body(doc)
    body.toc_end_pos = max((k for k, u in enumerate(body.units) if u.i <= body.toc_end), default=-1)
    if getattr(doc, "blocks", None):
        body.block_of = {u.i: b for b in doc.blocks for u in b.units}
    groups = group_entries(doc)
    for es in groups.values():
        find_candidates(es, body)
        keep_on_page(es, body, pages)
        if pages is not None and body.pdf_pages is not None:
            inner_candidates(es, body, pages)
        if pages is not None:
            words_candidates(es, body, pages)
    listing = detect_listings(groups, body, pages)
    for _ in range(4):
        for es in groups.values():
            toc_align.assign(es, body, listing, pages, _above)
        dense = dense_runs(groups, body, pages) - listing if pages is not None else ()
        if not dense:
            break
        listing |= dense
    if pages is not None:
        for es in groups.values():
            own_page(es, body, pages, listing)
            if pages.pdf_told:
                heading_in_print(es, body, pages, listing)
        for es in groups.values():
            for e in es:
                if e.hit is not None and e.span > 1 and "lead" not in e.why:
                    pages.map_span(body.units[e.hit:e.hit + e.span], body)
                elif e.hit is not None and "lead" in e.why:
                    pages.map_lead(body.units[e.hit], e.key, body)
    f = []
    f += check_entries(doc, groups, body, pages, listing, pdf_mode)
    numbers, lost = check_numbering(doc, groups, pages)
    f += numbers
    f += check_listings(doc, groups, body, pages, listing)
    f += check_running(doc, groups, body, pages)
    f += check_reverse(doc, groups, body, pages, listing)
    f += tell_unread(lost, f, pages)
    f += check_first_page(groups, body, pages, listing)
    return groups, body, listing, tell_shifts(f, groups, body)


def tell_shifts(findings, groups, body):
    """Numbers that run one behind (or ahead) from some entry on are one mistake, told once, with every
    place under 'more' — and with its cause where the body shows it: the heading the TOC left out right
    before them ('5. X' in the TOC, '5. Y' then '6. X' in the body)."""
    runs = []
    for f in findings:
        if "_shift" not in f:
            continue
        g, sch, off, ei, k = f["_shift"]
        if runs and runs[-1][0] == (g, sch, off) and not any(
                e.sch == sch for e in groups[g][runs[-1][1][-1]["_shift"][3] + 1:ei]):
            runs[-1][1].append(f)
        else:
            runs.append(((g, sch, off), [f]))
    drop, told = set(), []
    for (g, sch, off), fs in runs:
        ei, k = fs[0]["_shift"][3:]
        e, gl = groups[g][ei], GROUP_NAME.get(g, "목차")
        prev = next((x.hit for x in reversed(groups[g][:ei]) if x.hit is not None), -1)
        cause = None
        for f in findings if off == 1 else ():
            if "_missing" in f and id(f) not in drop:
                at = next((n for n in range(prev + 1, k) if body.units[n].i == f["_missing"][0]), None)
                if at is not None and body.scheme(at)[:2] == (sch, e.num):
                    cause = f
        if len(fs) < (2 if cause else 3):
            continue
        way = f"{abs(off)}씩 {'작음' if off > 0 else '큼'}"
        h = dict(fs[0])
        h["title"] = f"{gl} 번호가 '{e.title[:24]}'부터 {way} ({len(fs)}곳)"
        h["reason"] = (f"{gl}의 번호가 여기서부터 {len(fs)}곳 모두 본문보다 {way.replace('작음', '작습니다').replace('큼', '큽니다')} — "
                       + (f"본문의 '{cause['_missing'][1]}'({cause['body']['page']}쪽)이(가) {gl}에 빠져 "
                          "번호가 밀린 것으로 보입니다" if cause else "앞에서 항목 하나가 빠지거나 더 들어갔는지 확인해 주세요"))
        h["more"] = [{x: f[x] for x in ("toc", "body", "diff") if f.get(x)} for f in fs[1:]]
        if cause:
            h["title"] = f"{gl}에 빠진 제목이 있어 뒤 번호가 {way} ({len(fs)}곳)"
            h["more"].insert(0, {"toc": h["toc"], "body": h["body"], "diff": h.get("diff")})
            h["toc"], h["body"] = None, cause["body"]
            h.pop("diff", None)
            drop.add(id(cause))
        h = {a: b for a, b in h.items() if b is not None}
        told.append(all_weak(h, fs))
        drop.update(id(f) for f in fs)
    out = [f for f in findings if id(f) not in drop] + told
    for f in out:
        f.pop("_shift", None)
    return out


def _title_change(f):
    """The way a title differs, as keys another title may share — the most telling first. The title
    is whole on one side when all that differs is a word or a mark before or after it."""
    a = T.spaced(f["toc"]["text"].split("  …  ")[0])
    b = T.spaced(f["body"]["text"])
    ka, kb = T.key(a), T.key(b)
    fa, fb = _ENDS.sub("", ka), _ENDS.sub("", kb)

    def apart(text, extra, front):
        # the extra part stands apart from the title: a space or a mark between them ('연구 방법론' is no
        # '연구 방법' with a word after it)
        t = text if front else text[::-1]
        n = i = 0
        while i < len(t) and n < len(extra):
            n += not t[i].isspace()
            i += 1
        return i < len(t) and (t[i].isspace() or not t[i].isalnum() or not t[i - 1].isalnum())
    out = []
    for side, long, short, text in (("목차", fa, fb, a), ("본문", fb, fa, b)):
        extra = len(long) - len(short)
        if extra <= 0 or len(short) < 4:
            continue
        if long.endswith(short) and extra <= 14 and apart(text, long[:extra], True):
            out.append((side, "앞", ""))
        elif long.startswith(short) and apart(text, long[len(short):], False):
            out.append((side, "뒤", ""))
    p = len(os.path.commonprefix([fa, fb]))
    q = len(os.path.commonprefix([fa[p:][::-1], fb[p:][::-1]]))
    da, db = fa[p:len(fa) - q], fb[p:len(fb) - q]

    def shown(text, part):
        m = re.search(r"\s*".join(map(re.escape, part)), text)
        return m.group() if m else part
    core = lambda t, k: T.scheme(t)[2] or k
    if da and db and not p and q >= 4 and max(len(da), len(db)) <= 14 and apart(a, da, True) and apart(b, db, True) \
            and not (re.search(r"\d", da) and re.search(r"\d", db)) \
            and len(os.path.commonprefix([core(a, ka), core(b, kb)])) < 2:
        # a label in front on both sides ('<제1호> 전회 이사회 …' ↔ the form's '안 건 명 전회 이사회 …');
        # two numbers in front are no labels but another number, and '12. 자료 수집 …' ↔ '자료 구입 …' (the
        # number not in the line) is another word in the title
        out.append(("둘", "앞", ""))
    if da and db:
        # the same words in place of others at every entry ('1.1 ○○○ ○○대학교 교수' ↔ '1.1 ○○○ 후보자
        # 주요 인적사항')
        if len(db) >= 2:
            out.append(("본문", "모두", shown(b, db)))
        if len(da) >= 2:
            out.append(("목차", "모두", shown(a, da)))
    return out


CHANGE_TEXT = {
    ("둘", "앞"): ("제목 앞에 붙은 말이 다름", "제목은 같고, 제목 앞에 붙은 말(번호·꼬리표)이 목차와 본문에서 다릅니다"),
    ("목차", "앞"): ("목차에만 제목 앞에 붙은 말이 있음", "제목은 같고, 목차 항목의 제목 앞에 붙은 말(번호·꼬리표)이 본문 제목에는 없습니다"),
    ("목차", "뒤"): ("목차에만 제목 뒤에 붙은 말이 있음", "제목은 같고, 목차 항목의 제목 뒤에 붙은 말이 본문 제목에는 없습니다"),
    ("본문", "앞"): ("본문에만 제목 앞에 붙은 말이 있음", "제목은 같고, 본문 제목 앞에 붙은 말(번호·꼬리표)이 목차에는 없습니다"),
    ("본문", "뒤"): ("본문에만 제목 뒤에 붙은 말이 있음", "제목은 같고, 본문 제목 뒤에 붙은 말이 목차에는 없습니다"),
}


def group_same(findings, least=3):
    """Checks with the same title and reason (the same bullet, spacing that differs the
    same way over many headings) become one finding with every place under 'more' —
    nothing is dropped, the list just stays short. Errors stay one by one, except titles
    that differ by the very same change."""
    out, groups = [], collections.OrderedDict()
    # the very same finding twice (two TOC lines alike on one page — '부칙 … 212' for the law
    # and for its decree side by side, measured): said once
    seen, uniq = set(), []
    for f in findings:
        sig = json.dumps(f, ensure_ascii=False, sort_keys=True, default=str)
        if sig not in seen:
            seen.add(sig)
            uniq.append(f)
    # titles that differ by the very same change ('(2021~)' only in the body, 25 times — a 국정감사
    # book whose TOC left the period out, measured): one decision, one finding with every place
    changes = collections.defaultdict(list)
    for f in uniq:
        if f["sev"] == "error" and f["title"] in ("제목 글자 다름", "문장부호 다름") and f.get("diff") and "more" not in f:
            sig = tuple((d[0],) + tuple(re.sub(r"\s", "", x) for x in d[1:]) for d in f["diff"] if d[0] != "=")
            sig = tuple(d for d in sig if any(d[1:]))
            if sig:
                changes[(f["title"],) + sig].append(id(f))
    change_of = {i: sig for sig, ids in changes.items() if len(ids) >= least for i in ids}
    # … or by a change of the same kind: a word before or after every title ('발표 …', '… / 저자'), or
    # one text in the place of others. One line says it, every place is under it
    ways = collections.defaultdict(list)
    for f in uniq:
        if f["sev"] == "error" and f["title"] == "제목 글자 다름" and id(f) not in change_of and "more" not in f \
                and f.get("toc") and f.get("body"):
            for w in _title_change(f):
                ways[w + (f.get("group"),)].append(id(f))
    way_of = {}
    for w, ids in sorted(ways.items(), key=lambda x: -len(x[1])):
        ids = [i for i in ids if i not in way_of]
        if len(ids) >= least:
            way_of.update({i: w for i in ids})
    for f in uniq:
        if id(f) in change_of:
            sig = change_of[id(f)][1:]
            what = ", ".join(f"본문에만 '{d[1]}'" if d[0] == "+" else f"목차에만 '{d[1]}'" if d[0] == "-"
                             else f"목차 '{d[1]}' → 본문 '{d[2]}'" for d in sig)
            g = dict(f)
            g["title"] = f"{f['title']} — {what}"
            g["reason"] = "목차와 본문 제목이 여러 곳에서 똑같은 식으로 다릅니다"
            groups.setdefault((g["kind"], g["title"], g["reason"], g.get("group")), []).append(g)
        elif id(f) in way_of:
            side, where, what = way_of[id(f)][:3]
            g = dict(f)
            if what:
                g["title"] = f"제목 글자 다름 — {'본문은' if side == '본문' else '목차는'} 모두 '{what[:24]}'"
                g["reason"] = "여러 항목의 제목이 같은 자리에서 똑같은 식으로 다릅니다"
            else:
                g["title"], g["reason"] = CHANGE_TEXT[(side, where)]
                g["reason"] += " — 일부러 그렇게 적은 것인지 확인해 주세요"
                g["sev"] = "check"
            groups.setdefault((g["kind"], g["title"], g["reason"], g.get("group")), []).append(g)
        elif f["sev"] == "check" and "more" not in f and (f.get("toc") or f.get("body")):
            # (a guessed page's number stands with each place)
            groups.setdefault((f["kind"], f["title"], f["reason"].split(" (추정 ")[0], f.get("group")), []).append(f)
        else:
            out.append(f)
    for fs in groups.values():
        if len(fs) >= least:
            g = dict(fs[0])
            all_weak(g, fs)
            g["title"] = f"{g['title']} ({len(fs)}곳)"
            g["reason"] = g["reason"].split(" (추정 ")[0]
            g["more"] = [{k: v for k, v in (("toc", f.get("toc")), ("body", f.get("body")), ("diff", f.get("diff"))) if v}
                         for f in fs[1:]]
            out.append(g)
        else:
            out += fs
    return out


def unchecked_findings(doc, pages):
    """TOC lists that could not be compared with the body (toc_find's 'unchecked')."""
    out = []
    for why, u, n in getattr(doc, "unchecked", None) or []:
        sp = list_split(u)
        out.append(finding("blocked", "검토불가", f"대조하지 못한 목차 ({n}항목)", f"{why} — 이 목차는 눈으로 확인해 주세요",
                           loc(u, pages, T.spaced(sp[0]) + "  …  " + sp[1] if sp else None)))
    return out


def in_use(path: str) -> bool:
    """Has 한글 this .hwp open? It keeps the file open for writing, and the compound file cannot be opened then
    ('한글 파일이 아닙니다'), though its bytes can be read. A .hwpx is not held (both measured with 한글 2010)."""
    import pythoncom
    try:
        pythoncom.StgOpenStorage(path, None, 0x20, None, 0)         # read, deny write
        return False
    except pythoncom.com_error as e:
        return e.hresult in (-2147287008, -2147287007)              # STG_E_SHAREVIOLATION, STG_E_LOCKVIOLATION


def run(job: dict) -> dict:
    """The check. A .hwp that 한글 has open is checked from a copy — our reader and our hidden 한글 both get it."""
    hwp = job.get("hwp") or ""
    if not hwp.lower().endswith(".hwp") or not in_use(hwp):
        try:
            return check(job)
        except Exception:
            if not hwp.lower().endswith(".hwp") or not in_use(hwp):
                raise                   # (else 한글 opened it just before we read it)
    work = tempfile.mkdtemp(prefix="toc-", dir=job.get("work") or None)
    try:
        copy_of = os.path.join(work, os.path.basename(hwp))
        shutil.copyfile(hwp, copy_of)
        res = check({**job, "hwp": copy_of})
        res["notes"].insert(0, "HWP가 한글에 열려 있어 마지막으로 저장한 내용으로 검토했습니다 — 저장하지 않은 수정은 들어 있지 않습니다")
        return res
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check(job: dict) -> dict:
    import toc_doc
    hwp_path, pdf_path = job.get("hwp") or "", job.get("pdf") or ""
    findings, requests, notes = [], [], []
    summary = {"mode": "both" if hwp_path and pdf_path else ("hwp" if hwp_path else "pdf")}
    t0 = time.time()
    hdoc = pdoc = None
    pdf_ok = False
    if pdf_path:
        progress("pdf", "PDF 읽는 중")
        pdoc = toc_doc.read_pdf(pdf_path, lambda i, n: progress("pdf", f"PDF 읽는 중 ({i}/{n}쪽)", int(100 * i / max(n, 1))))
        h = pdoc.info["health"]
        summary["pdfPages"] = h["pages"]
        pdf_ok = h["hangul"] >= 200 and h["common"] >= 0.15
        if not pdf_ok:
            if h["empty"] >= h["pages"] * 0.9:
                msg = f"PDF에 글자가 없습니다 (쪽이 그림으로 되어 있음: 글자 없는 쪽 {h['empty']}/{h['pages']})"
            else:
                msg = (f"PDF의 글자를 읽을 수 없습니다 (글꼴 정보가 깨져 있음: 상용 음절 {h['common'] * 100:.0f}%, "
                       f"글자 없는 쪽 {h['empty']}/{h['pages']})")
            if hwp_path:
                notes.append(msg + " — PDF 쪽 대조는 하지 않고 HWP와 한글로만 검토했습니다")
            else:
                findings.append(finding("blocked", "검토불가", "PDF 글자를 읽을 수 없음", msg))
                requests.append({"want": "hwp", "reason": "PDF 글자가 깨져 있어 검토할 수 없습니다. HWP를 함께 첨부하면 HWP로 검토합니다."})
        elif h["empty"] > max(3, h["pages"] * 0.05):
            notes.append(f"글자가 없는 쪽이 {h['empty']}쪽 있습니다 (그림으로 된 쪽·제목은 확인하지 못함)")
        if pdf_ok and not any(how == "seen" for how in pdoc.how):
            notes.append("PDF에 쪽번호가 글자로 찍힌 쪽이 없습니다 (쪽번호가 그림이거나 없는 문서) — "
                         + ("쪽 대조는 한글이 센 쪽으로 했습니다" if hwp_path else "쪽번호는 대조하지 못했습니다"))
        if pdf_ok and pdoc.breaks:
            # one finding per kind, every place listed: the same number on two pages in a row (a
            # 시나리오 whose script page carries the number of the page it reads — measured) or
            # a number out of order
            def at(pi):
                return {"text": f"{T.page_text(pdoc.labels[pi])}쪽", "page": T.page_text(pdoc.labels[pi]),
                        "phys": pi + 1, "src": "PDF", "sure": True, "where": ""}
            same = [(a, b) for a, b in pdoc.breaks if pdoc.labels[a] == pdoc.labels[b]]
            jump = [(a, b) for a, b in pdoc.breaks if pdoc.labels[a] != pdoc.labels[b]]

            def blank(k):
                return sum(len(T.key(ln.text)) for ln in pdoc.pages[k]["lines"]) < 5
            # pages without text the numbering does not count ('- 15 -', an empty page, '- 16 -' 19
            # times in a 경영실적 report — measured): said as what it is
            fewer = [(a, b) for a, b in jump if pdoc.labels[a][0] == pdoc.labels[b][0]
                     and 0 <= pdoc.labels[b][1] - pdoc.labels[a][1] < b - a]
            skipped = [(a, b) for a, b in fewer if all(blank(k) for k in range(a + 1, b))]
            # pages with text but no number between, not counted either (a report's 지표 tables,
            # 3 pages between '- 16 -' and '- 17 -' — measured)
            unnumbered = [r for r in fewer if r not in skipped]
            jump = [r for r in jump if r not in fewer]
            for rows, title, why in (
                    (same, "같은 쪽번호가 두 쪽에 찍혀 있음",
                     "이어진 두 쪽에 같은 쪽번호가 찍혀 있습니다 — 끼워 넣은 쪽이면 괜찮지만, 아니면 쪽번호가 잘못된 것입니다"),
                    (skipped, "쪽번호가 세지 않은 빈 쪽이 있음",
                     "앞 쪽과 이 쪽 사이에 글자 없는 쪽이 있는데, 쪽번호는 그 쪽을 세지 않고 이어집니다 — "
                     "인쇄용으로 넣은 빈 쪽이면 괜찮지만, 그림만 있는 쪽이면 쪽번호를 확인해 주세요"),
                    (unnumbered, "쪽번호가 세지 않은 쪽이 있음",
                     "앞 쪽과 이 쪽 사이에 쪽번호가 보이지 않는 쪽이 있는데, 쪽번호는 그 쪽을 세지 않고 이어집니다 — "
                     "끼워 넣은 쪽(별지·접지)이면 괜찮지만, 아니면 쪽번호를 확인해 주세요"),
                    (jump, "쪽번호 순서가 어긋남", "쪽번호가 앞 쪽에서 이어지지 않습니다 (앞 쪽 → 이 쪽)")):
                if not rows:
                    continue
                f = finding("check", "쪽순서", title + (f" ({len(rows)}곳)" if len(rows) > 1 else ""), why,
                            at(rows[0][0]), at(rows[0][1]))
                if len(rows) > 1:
                    f["more"] = [{"toc": at(a), "body": at(b)} for a, b in rows[1:]]
                findings.append(f)
    if hwp_path:
        progress("read", "HWP 읽는 중")
        hdoc = toc_doc.read_hwp(hwp_path)
        summary["stale"] = hdoc.info.get("stale_autonum", 0)
    for d in (pdoc if pdf_ok else None, hdoc):
        if d is not None and getattr(d, "blocks", None) is None:
            progress("read", "목차 찾는 중")
            toc_find.attach(d)
    hwp_textless = hdoc is not None and sum(len(u.key) for u in hdoc.units if u.kind == "body") < 200
    if hdoc is not None and not hdoc.entries and pdoc is not None and pdf_ok and pdoc.entries:
        # the HWP gives no TOC (its pages pasted in as pictures — an HWPX of 29 pictures beside a
        # 144-page PDF with text, measured) but the PDF does: checked from the PDF alone
        notes.append(("HWP에 글자가 거의 없어 (쪽이 그림으로 들어 있음)" if hwp_textless else "HWP에서 목차를 찾지 못해")
                     + " PDF만으로 검토했습니다")
        hdoc = None

    aligned = None
    if hdoc is not None and pdoc is not None and pdf_ok:
        aligned = toc_both.Aligned(hdoc, pdoc)
        toc_find.as_printed(hdoc, pdoc, aligned)

    # ── pages ──
    if hdoc is not None:
        import toc_pages
        hangul, hname = None, ""
        if toc_pages.hangul_available():
            progress("pages", "한글로 문서 여는 중")
            r = toc_pages.scan(hwp_path, 60 + 0.01 * len(hdoc.units),
                               on_piece=lambda cur, tot: progress("pages", f"한글로 쪽번호 확인 중 ({cur}/{tot}쪽)",
                                                                  min(99, int(100 * cur / max(tot, 1)))),
                               on_pid=lambda pid: emit({"event": "hwpPid", "pid": pid}))
            if "pieces" in r:
                hangul, stats = toc_pages.map_units(hdoc.units, r["pieces"])
                hangul.update({u.i: hangul[u.piece] for u in hdoc.units if u.piece in hangul})
                v = r.get("version", "")
                major = v.split(",")[0].strip() if v else ""
                hname = {"8": "한글 2010", "9": "한글 2014", "10": "한글 NEO", "11": "한글 2020", "12": "한글 2022",
                         "13": "한글 2024", "7": "한글 2007"}.get(major, f"한글 {v}".strip())
                summary["hangul"] = hname
                summary["hwpPages"] = r.get("total")
            else:
                notes.append(f"한글로 쪽을 확인하지 못했습니다: {r.get('error')}")
        else:
            notes.append("이 PC에 한글이 없어 HWP만으로는 쪽번호를 확인할 수 없습니다")
        pdfmap = {}
        if pdoc is not None and pdf_ok:
            need = [u for u in hdoc.units if u.kind == "body" and u.key and len(u.key) <= 150]
            pdfmap = map_to_pdf(hdoc, pdoc, need)
            if aligned is not None:
                for u in need:
                    w = aligned.where([u])
                    if w is None or (w["unit"].kind == "running" and u.i in pdfmap):
                        continue            # a head repeats the title of the 간지 before it: the 간지's own line
                    # every letter there: surer than the k-th copy of the text; not printed as text, but
                    # the letters before and after it stand on one sheet: that sheet
                    if w["share"] == 1 or (u.i not in pdfmap and (w["share"] >= 0.9 or (
                            w["share"] < 0.5 and w["pages"][0] == w["pages"][1] and w["gap"] <= 1500))):
                        pdfmap[u.i] = w["unit"]
            # TOC lines (their leaders differ between the two): pair equal entries in order
            import difflib
            hg, pg = group_entries(hdoc), group_entries(pdoc)
            for g in hg:
                a, b = hg[g], pg.get(g, [])
                sm = difflib.SequenceMatcher(None, [(e.key, e.ptok) for e in a], [(e.key, e.ptok) for e in b], autojunk=False)
                for i, j, n in sm.get_matching_blocks():
                    for k in range(n):
                        pdfmap[a[i + k].units[-1].i] = b[j + k].units[-1]
        pages = Pages(hdoc, hangul, pdoc if pdf_ok else None, pdfmap, hname)
        pages.total = summary.get("hwpPages")
        pages.aligned = aligned
        if aligned is not None and pdoc.entries:
            pages.pdf_told = collections.defaultdict(list)          # TOC line → what the PDF alone says of it
            pages.printed = printed_at(pdoc, pages.pdf_told)
        if hangul is None and not pdfmap:
            findings.append(finding("blocked", "검토불가", "쪽번호를 확인할 수 없음",
                                    "한글로 쪽을 확인하지 못했고 PDF도 없어 목차의 쪽번호는 대조하지 않았습니다 (제목 글자는 대조함)"))
            requests.append({"want": "pdf", "reason": "쪽번호를 확인하려면 인쇄용 PDF를 함께 첨부해 주세요."})
        progress("check", "대조하는 중")
        doc, pdf_mode = hdoc, False
    elif pdoc is not None and pdf_ok:
        pages = Pages(pdoc, None, pdoc)
        doc, pdf_mode = pdoc, True
        progress("check", "대조하는 중")
    else:
        summary.update(lists={}, entries=0, clean=0, seconds=round(time.time() - t0, 1),
                       **{k: sum(1 for x in findings if x["sev"] == v)
                          for k, v in (("errors", "error"), ("checks", "check"), ("blocked", "blocked"))})
        return {"summary": summary, "findings": findings, "requests": requests, "notes": notes}

    if not doc.entries and not pdf_mode and hwp_textless:
        findings.append(finding("blocked", "검토불가", "HWP에 글자가 거의 없음",
                                "문서의 쪽이 그림으로 들어 있어 목차와 본문을 글자로 읽을 수 없습니다"
                                + ("" if pdoc is not None else " — 글자가 있는 인쇄용 PDF가 있으면 함께 첨부해 주세요")))
        if pdoc is None:
            requests.append({"want": "pdf", "reason": "HWP에 글자가 거의 없습니다. 글자가 있는 인쇄용 PDF를 첨부하면 PDF로 검토합니다."})
        groups, f = {}, []
    elif not doc.entries and getattr(doc, "unchecked", None):
        # a list set as a TOC, and nothing in the body answers to it: its headings are pictures, or it
        # is no TOC of this book
        for f in unchecked_findings(doc, pages):
            findings.append(f)
        if pdf_mode and not hwp_path:
            requests.append({"want": "hwp", "reason": "PDF에서는 목차의 제목을 본문에서 찾지 못했습니다. HWP를 함께 첨부하면 HWP로 다시 대조합니다."})
        groups, f = {}, []
    elif not doc.entries:
        findings.append(finding("blocked", "검토불가", "목차를 찾지 못함",
                                "‘제목 … 쪽번호’ 모양의 목차를 찾지 못했습니다. 목차가 그림이거나 특이한 모양이면 직접 확인해 주세요"))
        if pdf_mode and not hwp_path:
            requests.append({"want": "hwp", "reason": "PDF에서 목차를 찾지 못했습니다. HWP를 함께 첨부하면 HWP로 다시 찾습니다."})
        groups, f = {}, []
    else:
        groups, body, listing, f = analyse(doc, pages, pdf_mode)
        f += unchecked_findings(doc, pages)
    findings += f
    if hdoc is not None and pdoc is not None and pdf_ok and hdoc.entries:
        pdf_only = []
        for new, said in pdf_only_lists(hdoc, pdoc, pages):
            findings += said
            notes.append(f"HWP에서 읽지 못한 목차({len(new)}항목, '{new[0].title[:24]}'부터)는 PDF로만 대조했습니다")
            pdf_only += new
        # … and their titles are in the TOC
        in_toc = {T.fold(k) for e in pdf_only for k in (e.key, e.core) if k}
        findings = [x for x in findings if "_missing" not in x or T.fold(T.key(x["_missing"][1])) not in in_toc]
        findings = chapter_titles_in_print(findings, pages)
        findings += compare_tocs(group_entries(hdoc), group_entries(pdoc), pages, Pages(pdoc, None, pdoc))
        # HWP headings the PDF does not have at all
        heads = [e for es in groups.values() for e in es if e.hit is not None]
        same_count = pages.hangul is not None and summary.get("hwpPages") == len(pdoc.labels or [])
        chars = pdoc.info.get("page_chars") or []

        def pdf_blank(u):
            # the same page of the PDF has no text (a 간지 whose title is drawn as curves)
            hg = pages.hangul.get(u.i) if same_count else None
            return hg is not None and 0 < hg[1] <= len(chars) and chars[hg[1] - 1] < 15
        if heads:
            findings += check_pdf_headings(groups, body, pages, pdoc, same_count, pdf_blank)
        for g, es in group_entries(pdoc).items():
            es = [e for e in es if any(e is x for x in pdf_only)]
            if es:
                groups[g] = groups.get(g, []) + es
    if doc.info.get("row_silent"):
        cells = ", ".join(f"'{t[:20]}'" for t in dict.fromkeys(doc.info["row_silent"]))
        notes.append(f"표로 된 목차에서 {cells} 같은 칸은 본문 제목 옆에 없어 대조하지 않았습니다 (제목과 쪽번호는 대조함)")
    if pdf_mode:
        notes.append("PDF만으로는 띄어쓰기를 확인하지 않습니다 (PDF의 빈칸 정보는 믿을 수 없음)"
                     + ("" if hwp_path else " — HWP를 함께 첨부하면 띄어쓰기까지 봅니다"))
        # entries past the file's last page are said apart (a book split into parts)
        last = last_printed(pages)
        unresolved = sum(1 for es in groups.values() for e in es if e.hit is None and not (
            last and e.pv is not None and e.pv[0] in ("a", "n") and e.pv[1] > last))
        if groups and not hwp_path and unresolved >= max(5, 0.2 * sum(len(es) for es in groups.values())):
            requests.append({"want": "hwp", "reason": f"PDF만으로는 목차 {unresolved}개 항목의 제목을 찾지 못했습니다 "
                                                      "(레이아웃이 복잡함). HWP를 함께 첨부하면 더 정확히 판정합니다."})
    elif pages.hangul is not None and pages.pdf is None and not pdf_path:
        notes.append(f"쪽번호는 이 PC의 {pages.hangul_name or '한글'}로 조판한 결과입니다 — 인쇄용 PDF를 함께 첨부하면 실제 인쇄본 쪽으로 대조합니다")
    if hdoc is not None and not pdf_path and summary.get("stale"):
        # measured (g20): a PDF made earlier can print the numbers stored in the file, not the
        # ones 한글 counts when it opens the file now
        why = (f"표·그림·수식 자동 번호 {summary['stale']}곳이 문서에 저장된 번호와 다릅니다. 한글은 지금 센 번호로 "
               "인쇄하지만 이미 만든 PDF는 다른 번호일 수 있습니다 — 인쇄용 PDF를 함께 첨부하면 실제로 찍힌 번호로 확인합니다.")
        have = next((r for r in requests if r["want"] == "pdf"), None)
        if have:
            have["reason"] += " " + why
        else:
            requests.append({"want": "pdf", "reason": why})
    if hdoc is not None and hdoc.info.get("track_changes"):
        notes.append("변경 내용 추적 기록이 있는 문서입니다 — 지운 글은 빼고 보이는 글로 검토했습니다")
    for x in findings:
        x.pop("_missing", None)
        x.pop("_pages", None)
    findings = tell_weak(group_same(findings))
    # summary
    lists = {g: len(es) for g, es in groups.items()}
    flagged = set()
    for x in findings:
        for l in [x.get("toc")] + [m.get("toc") for m in x.get("more", [])]:
            if l:
                flagged.add(l["text"])
    summary.update(lists=lists, entries=sum(lists.values()),
                   errors=sum(1 for x in findings if x["sev"] == "error"),
                   checks=sum(1 for x in findings if x["sev"] == "check"),
                   blocked=sum(1 for x in findings if x["sev"] == "blocked"),
                   clean=sum(1 for es in groups.values() for e in es if e.title + "  …  " + e.ptok not in flagged),
                   seconds=round(time.time() - t0, 1))
    order = {"blocked": 0, "error": 1, "check": 2}
    findings.sort(key=lambda x: (order[x["sev"]],))
    return {"summary": summary, "findings": findings, "requests": requests, "notes": notes}


def main(cmd: str, job_path: str) -> int:
    try:
        with open(job_path, encoding="utf-8") as f:
            job = json.load(f)
    except Exception as e:
        emit({"event": "error", "error": f"작업 정보를 읽지 못했습니다: {e}"})
        return 1
    for k in ("hwp", "pdf"):
        p = job.get(k)
        if p and not os.path.isfile(p):
            emit({"event": "error", "error": f"파일을 찾을 수 없습니다: {p}"})
            return 1
    job["work"] = os.path.dirname(os.path.abspath(job_path))        # the server removes it, also after a cancel
    try:
        res = run(job)
    except Exception as e:
        import traceback
        emit({"event": "error", "error": f"검토 중 오류: {type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]})
        return 1
    emit({"event": "result", **res})
    return 0
