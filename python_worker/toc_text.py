"""목차 검토 — text rules shared by every format: what counts as "the same text",
numbering schemes, page tokens, and the character diff shown to people.

The comparison is a WHITELIST (docs/modules/toc-check.md "Text rules"): only what is
certainly invisible or certainly the same in print is dropped or merged. Stripping
more once hid a real error (KWAN 제4장 간지 `중장기\\uF09E개선방안` printed as
`중장기·개선방안` became equal to the TOC's `중장기 개선방안`).
"""

import difflib
import functools
import re

# Pure functions of short strings, asked again and again for the same lines (one 174-page report: 137,000
# numberings read while its blocks are built — measured): their answers are remembered.
_memo = functools.lru_cache(maxsize=1 << 15)

# KS-Tracker's stand-ins for control characters (U+E000 + control code). Only these
# are removed — any other private-use character is a real glyph of a symbol font.
CTRL = re.compile("[\ue000-\ue01f]")
ZERO_WIDTH = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
WS = re.compile(r"\s+")
# A control character a PDF font's blank came as, right beside a space or at the end ('사업개요\x06',
# '주요\x06 성과' — measured): nothing is drawn. Between two letters it may stand for a mark: kept.
BLANK_CTRL = re.compile(r"[\x01-\x08\x0e-\x1f]+(?=\s|$)")


@_memo
def visible(text: str) -> str:
    """The text as printed, controls and zero-width characters removed."""
    return BLANK_CTRL.sub("", ZERO_WIDTH.sub("", CTRL.sub("", text)))


@_memo
def spaced(text: str) -> str:
    """Visible text with every run of whitespace (tab, line break, 묶음/고정폭 빈칸,
    U+3000 …) as one space — for the spacing comparison."""
    return WS.sub(" ", visible(text)).strip()


@_memo
def key(text: str) -> str:
    """Comparison key: visible text without any whitespace."""
    return WS.sub("", visible(text))


# Characters that look alike but are different: a difference made only of these is
# reported as `check` (보기에는 비슷하지만 다른 문자), never merged.
_LOOKALIKE_SETS = [
    "·ㆍ‧∙•・⋅･․\u119e", "-–—‐‑‒−－﹣", "~∼～〜", "(（", ")）", ":：", ";；", ",，", ".．",
    "'‘’`´′", "\"“”″", "<〈＜‹", ">〉＞›", "[［", "]］", "「『｢", "」』｣", "/／",
    "%％", "&＆", "+＋", "=＝", "?？", "!！", "*＊※",
]
LOOKALIKE = {}
for _group in _LOOKALIKE_SETS:
    for _ch in _group:
        LOOKALIKE[_ch] = _group
_ROMAN_UPPER = dict(zip("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ", ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]))
_ROMAN_LOWER = dict(zip("ⅰⅱⅲⅳⅴⅵⅶⅷⅸⅹⅺⅻ", ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"]))


def lookalike_only(a: str, b: str) -> bool:
    """True when a and b differ only by look-alike characters (incl. Ⅱ ↔ II)."""
    def fold(s):
        s = "".join(_ROMAN_UPPER.get(c, _ROMAN_LOWER.get(c, c)) for c in s)
        return "".join(LOOKALIKE.get(c, c)[0] for c in s)
    return a != b and fold(a) == fold(b)


# word characters: digits, Latin, Hangul, CJK — and numbering characters (Roman numerals
# Ⅰ…ⅻ, circled/parenthesised numbers ①…⒇): 'Ⅲ' is a number, never punctuation
# ('ㆍ' U+318D is a Hangul letter to Unicode but a middle dot in every title: punctuation here)
_WORD = r"0-9A-Za-z\uac00-\ud7a3\u3131-\u318c\u318e\u4e00-\u9fff\u2160-\u217f\u2460-\u24ff\u3200-\u32ff"
_NONWORD = re.compile(rf"[^{_WORD}]")
# bullets and markers that decorate a line ('● 제2호 안건', '▪ …', '▶ 회의순서')
BULLETS = "●○◎◉■□▪▫◆◇▶▷►▸•‣※★☆✔✓➤➢◈◐◑"
# (∙ ⦁ ◦ in front of a line are bullets, inside it middle dots; a lone ㅇ is typed for ○)
_MARKS = BULLETS + "∙⦁◦·ㆍ-–"
_LEAD_BULLET = re.compile(rf"^(?:[{BULLETS}∙⦁◦\-–]+|ㅇ(?=\s))\s*")


@_memo
def fold(k: str) -> str:
    """A key with every non-letter, non-digit character as one placeholder — only for
    FINDING near-equal text (a symbol-font dot where the TOC has '·'). Never a verdict:
    `classify_near` says how the two really differ."""
    return _NONWORD.sub("\x00", k)


_NONWORD_SP = re.compile(rf"[^{_WORD}\s]")


def fold_spaced(s: str) -> str:
    """fold() for spaced text: keeps the spaces, so spacing can still be compared."""
    return _NONWORD_SP.sub("\x00", s)


def is_pua(c: str) -> bool:
    # BMP private use (symbol fonts: U+F09E) and the supplementary planes 15–16, where 한글
    # keeps its own symbol glyphs (a circled number U+F02B1 in an HWPX, measured)
    o = ord(c)
    return 0xE020 <= o <= 0xF8FF or 0xF0000 <= o <= 0x10FFFD


# A character drawn on a PDF page but missing from its text layer (pdfium made up a space in
# its gap — a dot drawn as a picture or an unmapped glyph): what it is cannot be read.
UNREAD = "\ufffc"


def classify_near(a: str, b: str):
    """a and b fold equal: how do they differ? ('lookalike' | 'symbol' | 'punct', a's
    differing characters, b's). symbol = a private-use (symbol font) character against
    punctuation — what it prints as depends on the font, so it is only a doubt."""
    kinds, da, db, lead = set(), "", "", True
    for x, y in zip(a, b):
        lead = lead and not re.match(rf"[{_WORD}]", x)
        if x == y:
            continue
        da += x
        db += y
        if x == UNREAD or y == UNREAD:
            kinds.add("unread")
        elif is_pua(x) or is_pua(y):
            kinds.add("symbol")
        elif (x in BULLETS and y in BULLETS) or (lead and x in _MARKS and y in _MARKS):
            kinds.add("bullet")
        elif LOOKALIKE.get(x, x) == LOOKALIKE.get(y, y) and x in LOOKALIKE:
            kinds.add("lookalike")
        else:
            kinds.add("punct")
    kind = next(k for k in ("punct", "unread", "symbol", "bullet", "lookalike") if k in kinds or k == "lookalike")
    return kind, da, db


def describe_char(c: str) -> str:
    if c == UNREAD:
        return "읽지 못한 글자"
    if is_pua(c):
        return f"기호 글꼴 문자 U+{ord(c):04X}"
    return f"'{c}' (U+{ord(c):04X})"


def diff(a: str, b: str) -> list:
    """Character diff as segments: ["=", common] / ["-", only in a] / ["+", only in b] /
    ["~", a part, b part] for a replaced run."""
    out = []
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append(["=", a[i1:i2]])
        elif op == "delete":
            out.append(["-", a[i1:i2]])
        elif op == "insert":
            out.append(["+", b[j1:j2]])
        else:
            out.append(["~", a[i1:i2], b[j1:j2]])
    return out


def describe_chars(s: str) -> str:
    """'·' → '· (U+00B7)' — names characters people cannot tell apart on screen."""
    return ", ".join(f"'{c}' (U+{ord(c):04X})" for c in s if not c.isspace())


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def bigrams(s: str) -> set:
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def jaccard(a: str, b: str) -> float:
    ga, gb = bigrams(a), bigrams(b)
    return len(ga & gb) / len(ga | gb) if ga | gb else 0.0


# ─────────────────────── Page tokens ───────────────────────

_RV = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def roman_value(s: str):
    s = s.lower()
    if not s or any(c not in _RV for c in s):
        return None
    total = 0
    for a, b in zip(s, s[1:] + " "):
        v = _RV[a]
        total += -v if b in _RV and _RV[b] > v else v
    return total


def page_value(tok: str):
    """'12' → ('a', 12); 'vii' / 'ⅶ' / 'VII' → ('r', 7); anything else (별첨, 부록 …) → None."""
    t = "".join(_ROMAN_UPPER.get(c, _ROMAN_LOWER.get(c, c)) for c in key(tok)).strip("-–—|·.()[] ")
    if re.fullmatch(r"\d{1,4}", t):
        return ("a", int(t))
    if re.fullmatch(r"[ivxlIVXL]{1,7}", t):
        r = roman_value(t)
        if r and r < 60:
            return ("r", r)
    return None


def same_page(toc, printed) -> bool:
    """TOC page value vs a printed page. printed ('n', v) comes from 한글, which gives the
    number without its format, so it matches arabic or roman of the same value."""
    if toc is None or printed is None:
        return False
    if printed[0] == "n" or toc[0] == "n":
        return toc[1] == printed[1]
    return toc == printed


_ROMAN_OUT = ["", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv",
              "xv", "xvi", "xvii", "xviii", "xix", "xx", "xxi", "xxii", "xxiii", "xxiv", "xxv", "xxvi",
              "xxvii", "xxviii", "xxix", "xxx"]


def page_text(v) -> str:
    if v is None:
        return "?"
    kind, n = v
    if kind == "r":
        return _ROMAN_OUT[n] if 0 < n < len(_ROMAN_OUT) else f"r{n}"
    return str(n)


# ─────────────────────── Numbering schemes ───────────────────────

_ROMAN_NUM = r"(?:XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I|Ⅻ|Ⅺ|Ⅹ|Ⅸ|Ⅷ|Ⅶ|Ⅵ|Ⅴ|Ⅳ|Ⅲ|Ⅱ|Ⅰ)"
_GANADA = "가나다라마바사아자차카타파하거너더러머버서어저처커터퍼허"
SCHEMES = [
    ("장", r"^(제\s*(\d+)\s*[장편부])"),
    ("장", rf"^(({_ROMAN_NUM})\s*[.．])"),
    ("장", r"^(([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]))(?=\s)"),
    ("호", r"^(제\s*(\d+)\s*호(?:\s*(?:안건|의안))?\s*[:：]?)"),
    ("장", r"^((?:PART|Part|CHAPTER|Chapter)\s*(\d+)\s*[.．]?)"),
    ("장", r"^((\d+)\s*장)(?=\s|$)"),
    ("절", r"^(제\s*(\d+)\s*절)"),
    # 규정집: 제N관 above 제N조; an article's number keeps its branch ('제50조의2' → '50의2')
    ("관", r"^(제\s*(\d+)\s*관)"),
    ("조", r"^(제\s*(\d+\s*조(?:\s*의\s*\d+)?))"),
    # '1.2' / '1. 2' — a spaced dot only before a number that ends there ('2. 2025년' is 2.)
    ("dec", r"^((\d+(?:\s*[.．]\s*\d+(?=[\s.．]|$)|[.．]\d+)+)\s*[.．]?)(?=\s|[^\d.．]|$)"),
    # '1-1. 사업 개요' — one- or two-digit parts, then a space ('3-4세' is not a number)
    ("dec", r"^((\d{1,2}(?:[-‐–]\d{1,2})+)\s*[.．)]?)(?=\s)"),
    ("절", r"^((\d+)\s*[.．])(?!\d)"),
    ("항", r"^((\d+)\s*\))"),
    ("목", r"^([(（]\s*(\d+)\s*[)）])"),
    # 가. 나. … 하. then 거. 너. … 허. — not any syllable: [가-하] is the whole block up to 하, and
    # '급) 및 관리자급 …', a TOC title wrapped after '과장급(4', read as a number (measured)
    ("가", rf"^(([{_GANADA}])\s*[.．])"),
    ("가", rf"^(([{_GANADA}])\s*\))"),
    ("그림", r"^([\[<〈【《(（]?\s*(?:그림|Figure|Fig\.)\s*([\dⅠ-Ⅻ][\d\-‐–.．]*\d|[\dⅠ-Ⅻ])\s*[\]>〉】》)）]?\s*[.．:]?)"),
    ("표", r"^([\[<〈【《(（]?\s*(?:표|Table)\s*([\dⅠ-Ⅻ][\d\-‐–.．]*\d|[\dⅠ-Ⅻ])\s*[\]>〉】》)）]?\s*[.．:]?)"),
]
_ROMAN_INT = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
              "XI": 11, "XII": 12}


_LABEL = re.compile(r"[\[<〈【《(（]?\s*(?:참고|부록|별첨|붙임|첨부|별표|서식|사례|요약|보론|해설)\s*\d{0,2}\s*[\]>〉】》)）]?")


def split_lead(text: str):
    """('●', '제2호 안건 …') — a leading bullet or dash and the rest (spaced)."""
    t = spaced(text)
    m = _LEAD_BULLET.match(t)
    return (m.group().strip(), t[m.end():]) if m else ("", t)


def label_only(text: str) -> bool:
    """'참고', '[부록 2]', '<붙임>' — a box holding only a label that designs put before a
    title in another cell, like a heading number."""
    return _LABEL.fullmatch(spaced(text)) is not None


def numbering_only(text: str) -> bool:
    """'제1절', 'Ⅱ.', '01', 'Chapter 3' — a unit that is only a heading number (report
    designs put the number and the title in separate boxes)."""
    t = spaced(text)
    if re.fullmatch(r"\d{1,2}|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]|(?:XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)", t):
        return True
    if re.match(r"(?:19|20)\d\d\s*[.．\-]", t):
        return False                    # a date ('2025. 2. 6' in the box above a title)
    if re.fullmatch(r"\d{1,2}-\d{1,2}", t):
        return True                     # '24-01'
    s = scheme(t)
    return bool(s[0]) and not s[2] and s[0] not in ("그림", "표")


@_memo
def numbering_pattern(text: str) -> str:
    """The numbering part of a heading, its number as the first of its kind:
    '제3절 개요' → '제1절', 'Ⅳ. 결론' → 'Ⅰ.', '다. 범위' → '가.' (so '1.' and 'Ⅰ.' differ)."""
    t = _LEAD_BULLET.sub("", spaced(text))
    if re.fullmatch(r"\d{1,2}", t):
        return "1"
    if re.fullmatch(r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]", t):
        return "Ⅰ"
    for name, rx in SCHEMES:
        m = re.match(rx, t)
        if m:
            p = re.sub(r"\d+", "1", m.group(1))
            p = re.sub(r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]", "Ⅰ", p)
            p = re.sub(r"\b(?:XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)\b", "I", p)
            if name == "가":
                p = re.sub(rf"[{_GANADA}]", "가", p, count=1)
            return re.sub(r"\s*[:：]$", "", p.strip())       # '제1호 안건 :' ↔ '제1호 안건'

    return ""


def after_numbering(text: str) -> str:
    """The visible text after its heading number (line breaks kept, for the spacing
    check): 'Ⅱ. 2025년\n업무' → '2025년\n업무'. Text without a number comes back whole."""
    v = visible(text)
    t = spaced(v)
    b = _LEAD_BULLET.match(t)
    off = b.end() if b else 0
    for name, rx in SCHEMES:
        m = re.match(rx, t[off:])
        if m:
            cut = off + m.end(1)
            break
    else:
        return v.strip()
    need, pos = len(WS.sub("", t[:cut])), 0
    while pos < len(v) and need:
        if not v[pos].isspace():
            need -= 1
        pos += 1
    return v[pos:].strip()


@_memo
def scheme(text: str):
    """('장'|'절'|'dec'|'항'|'목'|'가'|'그림'|'표'|'', number as text, title after the number
    (key form)). The numbering is read from the spaced text so '1. 서론' and '1.서론' agree.
    A leading bullet ('● 제2호 안건') is not part of the numbering."""
    t = _LEAD_BULLET.sub("", spaced(text))
    if re.fullmatch(r"\d{1,2}", t):
        return "번호", str(int(t)), ""
    bare = "".join(_ROMAN_UPPER.get(c, c) for c in t)
    if bare in _ROMAN_INT:
        return "번호", str(_ROMAN_INT[bare]), ""
    for name, rx in SCHEMES:
        m = re.match(rx, t)
        if m:
            num = m.group(2)
            if name == "장":
                r = "".join(_ROMAN_UPPER.get(c, c) for c in num)
                num = str(_ROMAN_INT.get(r, num))
            elif name == "조":
                num = re.sub(r"\s|조", "", num)
            num = re.sub(r"\s", "", num).replace("．", ".").replace("‐", "-").replace("–", "-")
            if num.isdigit():
                num = str(int(num))
            return name, num, key(t[m.end(1):])
    return "", "", key(t)


def cut_to_key(text: str, target: str):
    """The shortest start of text whose key is target ('제1조(목적) 이 법은 …' → '제1조(목적)'), or None."""
    if not target or not key(text).startswith(target):
        return None
    for n in range(len(target), len(text) + 1):
        if key(text[:n]) == target:
            return text[:n]
    return None


def group_of(text: str) -> str:
    """Which list a TOC entry belongs to: '그림' / '표' / '본문'."""
    s = scheme(text)[0]
    return s if s in ("그림", "표") else "본문"


# '순 서' titles a 회의 자료's list of its parts with pages (a 자문회의 HWPX — measured); a 회의
# 순서 without pages still gives no entries
TOC_TITLE = re.compile(r"^(목\s*차|차\s*례|순\s*서|contents|table\s*of\s*contents|표\s*목\s*차|그\s*림\s*목\s*차|"
                       r"list\s*of\s*(tables|figures)|<?표\s*차\s*례>?|<?그림\s*차\s*례>?|사진\s*목\s*차|"
                       r"(표|그림|사진|도표)\s*목\s*록)$", re.I)


def is_toc_title(text: str) -> bool:
    # brackets or dashes around it ('- 목 차 -' on every TOC page of a 국정감사 답변 book — measured)
    t = spaced(text)
    if len(t) <= 80 and re.search(r"[┃│|｜]", t):
        # beside the book's title ('Contents ┃ 2025년 … 컨설팅')
        a, *_, z = re.split(r"\s*[┃│|｜]\s*", t)
        if is_toc_title(a) or is_toc_title(z):
            return True
    return bool(TOC_TITLE.match(t.strip("<>[]〈〉【】《》「」『』-–—─·•※ ").strip()))
