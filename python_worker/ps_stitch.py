# -*- coding: utf-8 -*-
"""그림 조각 합치기 — 한글 2010이 띠로 나눠 인쇄해 PDF에서 찢어진 그림을 PostScript 단계에서 다시 한 장으로.

왜(2026-12-10 실측, 한글 2010 + Adobe PDF + Distiller 10, `D:\\작업방` 16개 문서):
  * 한글 2010은 큰 그림을 **약 3 MiB(24비트 기준)씩 가로 띠로 나눠** GDI로 보낸다. 띠 수 =
    올림(폭 × 높이 × 3 ÷ 3 MiB)이고 띠 높이는 같다(마지막만 같거나 작음). 2007·2022는 한 번에 보낸다.
  * 띠마다 따로 판단한다: 쓰인 색이 256색 이하인 띠는 그 띠의 색만으로 만든 팔레트(8/4비트, `doclutimage`),
    두 색뿐인 띠는 흰 바탕 + 1비트 마스크(`Y` = imagemask), 나머지는 24비트(`doNimage`).
  * Distiller는 이어진 띠가 같은 색 공간·같은 압축이면 다시 붙이지만, 띠마다 팔레트가 다르거나 압축 방식을
    다르게 고르면 그대로 둔다 → PDF에서 그림이 여러 조각(화면·인쇄에서 이음매). 실제 문서에서 띠로 나뉜
    그림 29개가 **모두** 찢어졌다(24비트 사진만으로 된 것도 — 띠마다 JPEG/ZIP을 다르게 고름).
  * 그래서 미리 판단하지 않는다: 1차 PDF에서 **실제로 조각난** 묶음만 골라(`stitch`) PS에서 한 그림으로
    합치고 다시 변환한 뒤, 다른 그림이 그대로인지 확인한다(`verify`). 찢어지지 않은 그림은 건드리지 않는다.

합치는 방법: 띠의 데이터(ASCII85 + RunLength)를 풀어 세로로 잇는다. 모든 띠가 팔레트/흑백이고 합친 색이
256색 이하면 색 번호를 공통 팔레트로 바꿔 끼운 8비트 팔레트 그림 하나(무손실), 아니면 24비트 그림 하나.
위치·크기는 띠들이 차지하던 영역 그대로(첫 띠의 x·y, 높이 = 띠 높이의 합). 띠마다 감싼 잘라내기
(`: x y w h rc … ;`)가 있으면 그것도 하나로 합친다. 형식이 조금이라도 다르면(회전, 투명색, 다른 데이터
인코딩, 띠 크기 규칙과 다른 묶음 …) 그 묶음은 건드리지 않는다.

검증(같은 16개 문서 + 시험 문서): 찢어진 그림 28개가 모두 한 장, 합친 그림이 없는 621쪽은 PDF 안의 그림
데이터와 렌더링이 바이트·화소 단위로 같음, 합친 그림은 2010이 보낸 화소 그대로(무손실 압축이면 오차 0,
Distiller가 JPEG를 고르면 그 설정의 JPEG). PDF 판독은 pypdfium2(PDFium, BSD/Apache — 32비트 휠 있음).
"""

import base64
import math
import re

BAND_BYTES = 3 * 2 ** 20        # 한글 2010의 띠 하나(24비트 기준) 상한
TOLERANCE = 3.0                 # pt — PS 좌표(1200dpi)에서 옮긴 사각형과 PDF 그림 위치 비교 여유
PAGE_MARK = b"%%Page: "

# 그림 한 장(띠 하나)의 머리: `iw ih bpc 0 dw dh x y polarity smooth proc [maskcolor] mask? \n X`
# polarity·smooth·mask? = F, proc = 3(ASCII85 + RunLength) 만 다룬다.
_HDR = re.compile(rb"(\d+) (\d+) (\d+) 0 (\d+) (\d+) (-?\d+) (-?\d+) F F 3 \[([\d ]*)\] F[ \t]*\r?\nX\r?\n")
_LUT = re.compile(rb"<([0-9A-Fa-f\s]+)>\s*doclutimage\s*")
_RGB = re.compile(rb"doNimage\s*")
_MASK_OP = re.compile(rb"([\d.]+) ([\d.]+) ([\d.]+) 1 Y\s*")
_MASK_PRE = re.compile(rb": : N (-?\d+) (-?\d+) (\d+) (\d+) irp C\s*\r?\n([\d.]+) ([\d.]+) ([\d.]+) 1 scol O ; $")
_WRAP = re.compile(rb": (-?\d+) (-?\d+) (\d+) (\d+) rc $")
_END = re.compile(rb"~> Z\s*;")


class StitchError(Exception):
    pass


# ─────────────────────────────────────────
# 데이터 인코딩
# ─────────────────────────────────────────

def _rl_decode(b: bytes) -> bytes:
    out, i, n = bytearray(), 0, len(b)
    while i < n:
        c = b[i]
        i += 1
        if c == 128:
            break
        if c < 128:
            out += b[i:i + c + 1]
            i += c + 1
        else:
            out += bytes((b[i],)) * (257 - c)
            i += 1
    return bytes(out)


def _rl_literal(b: bytes) -> bytes:
    """RunLength 인코딩 — 128바이트 리터럴 묶음만(빠름; 압축은 Distiller가 다시 한다)."""
    parts = [bytes((len(b[i:i + 128]) - 1,)) + b[i:i + 128] for i in range(0, len(b), 128)]
    return b"".join(parts) + b"\x80"


def _a85(b: bytes) -> bytes:
    return base64.a85encode(b, wrapcol=76) + b"~>"


def _c255(v: bytes) -> int:
    return max(0, min(255, round(float(v) * 255)))


# ─────────────────────────────────────────
# PS 읽기
# ─────────────────────────────────────────

def _segments(path: str, chunk: int = 8 << 20):
    """PS를 [머리, 1쪽, 2쪽, …]으로 흘려 읽는다(32비트 워커 — 수백 MB를 한 번에 올리지 않음).
    쪽 경계 = 줄 처음의 '%%Page: '(ASCII85 데이터엔 공백이 없어 섞일 수 없다)."""
    buf = b""
    with open(path, "rb") as f:
        eof = False
        while True:
            j = 0
            while True:
                j = buf.find(PAGE_MARK, j + 1)
                if j < 0 or buf[j - 1:j] in (b"\n", b"\r"):
                    break
            if j > 0:
                yield buf[:j]
                buf = buf[j:]
                continue
            if eof:
                if buf:
                    yield buf
                return
            more = f.read(chunk)
            if more:
                buf += more
            else:
                eof = True


def _mysetup(head: bytes):
    """페이지 장치 행렬 `/mysetup [ a b c d tx ty ] def`(1200dpi 장치 좌표 → PDF 기본 좌표). `x y V` = x/y."""
    m = re.search(rb"/mysetup \[([^\]]*)\] def", head)
    if not m:
        return None
    stack = []
    for t in m.group(1).split():
        if t == b"V":
            if len(stack) < 2:
                return None
            y, x = stack.pop(), stack.pop()
            stack.append(x / y)
        else:
            try:
                stack.append(float(t))
            except ValueError:
                return None
    return stack if len(stack) == 6 else None


def _units(page: bytes):
    """쪽 안의 그림 한 장(띠 하나)들 — 다룰 수 있는 형태만."""
    for m in _HDR.finditer(page):
        iw, ih, bpc, dw, dh, x, y = map(int, m.groups()[:7])
        if iw <= 0 or ih <= 0 or dw <= 0 or dh <= 0:
            continue
        z = page.find(b"~> Z", m.end())
        e = _END.match(page, z) if z >= 0 else None
        if not e:
            continue
        u = dict(iw=iw, ih=ih, bpc=bpc, dw=dw, dh=dh, x=x, y=y, end=e.end())
        lm, rm, ym = _LUT.match(page, m.end()), _RGB.match(page, m.end()), _MASK_OP.match(page, m.end())
        plain = page[m.start() - 2:m.start()] == b": "
        if lm and plain and bpc in (1, 2, 4, 8):
            pal = bytes.fromhex(re.sub(rb"\s", b"", lm.group(1)).decode("ascii"))
            if len(pal) != 3 * 2 ** bpc:                     # 팔레트 칸 수 = 2^bpc (hival)
                continue
            u.update(kind="lut", pal=[tuple(pal[i:i + 3]) for i in range(0, len(pal), 3)],
                     data=(lm.end(), z), start=m.start() - 2)
        elif rm and plain and bpc == 24 and m.group(8).split() == [b"0", b"0", b"0"]:
            u.update(kind="rgb", data=(rm.end(), z), start=m.start() - 2)
        elif ym and bpc == 1:
            pre = _MASK_PRE.search(page, max(0, m.start() - 200), m.start())
            if not pre or tuple(map(int, pre.groups()[:4])) != (x, y, dw, dh):   # 바탕 = 이 띠 영역 그대로
                continue
            u.update(kind="mask", fg=tuple(_c255(v) for v in ym.groups()),
                     bg=tuple(_c255(v) for v in pre.groups()[4:7]), data=(ym.end(), z), start=pre.start())
        else:
            continue
        w = _WRAP.search(page, max(0, u["start"] - 80), u["start"])
        c = re.match(rb"\s*;", page[u["end"]:u["end"] + 4])
        if w and c:
            u.update(wrap=tuple(map(int, w.groups())), wstart=w.start(), wend=u["end"] + c.end())
        yield u


def _groups(page: bytes):
    """한글 2010이 한 그림을 나눈 띠 묶음들."""
    found, cur = [], []
    for u in _units(page):
        if cur:
            p = cur[-1]
            same = (u["iw"] == p["iw"] and u["dw"] == p["dw"] and u["x"] == p["x"] and u["y"] == p["y"] + p["dh"])
            plain = ("wrap" not in p and "wrap" not in u and not page[p["end"]:u["start"]].strip())
            wrapped = ("wrap" in p and "wrap" in u and all("wrap" in q for q in cur)
                       and not page[p["wend"]:u["wstart"]].strip()
                       and u["wrap"][0] == p["wrap"][0] and u["wrap"][2] == p["wrap"][2]
                       and u["wrap"][1] == p["wrap"][1] + p["wrap"][3])
            if same and (plain or wrapped):
                cur.append(u)
                continue
            found.append(cur)
        cur = [u]
    if cur:
        found.append(cur)
    out = []
    for g in found:
        if len(g) < 2:
            continue
        H = sum(u["ih"] for u in g)
        first = g[0]["ih"]
        if (first >= 8 and all(u["ih"] == first for u in g[:-1]) and g[-1]["ih"] <= first
                and len(g) == math.ceil(g[0]["iw"] * 3 * H / BAND_BYTES)):        # 2010 띠 나누기 표식
            out.append(g)
    return out


def _rect(g, M):
    """띠 묶음이 차지하는 PDF 기본 좌표 사각형 (x0, y0, x1, y1)."""
    a, b, c, d, tx, ty = M
    u = g[0]
    dh = sum(v["dh"] for v in g)
    pts = [(a * x + c * y + tx, b * x + d * y + ty)
           for x in (u["x"], u["x"] + u["dw"]) for y in (u["y"], u["y"] + dh)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _inside(img, rect) -> bool:
    L, B, R, T = img[:4]
    x0, y0, x1, y1 = rect
    return L > x0 - TOLERANCE and R < x1 + TOLERANCE and B > y0 - TOLERANCE and T < y1 + TOLERANCE


# ─────────────────────────────────────────
# 합치기
# ─────────────────────────────────────────

def _decode(page: bytes, u):
    raw = _rl_decode(base64.a85decode(re.sub(rb"\s", b"", page[u["data"][0]:u["data"][1]])))
    iw, ih = u["iw"], u["ih"]
    from PIL import Image
    if u["kind"] == "rgb":
        need = iw * 3 * ih
        if len(raw) < need:
            raise StitchError("그림 데이터 길이가 맞지 않음")
        return "rgb", Image.frombytes("RGB", (iw, ih), raw[:need])
    if u["kind"] == "mask":
        need = (iw + 7) // 8 * ih
        if len(raw) < need:
            raise StitchError("그림 데이터 길이가 맞지 않음")
        bits = Image.frombytes("1", (iw, ih), raw[:need])                   # 0 = 칠함(fg), 1 = 바탕(bg)
        idx = bits.convert("L").tobytes().translate(bytes([0]) + bytes(254) + bytes([1]))
        return "idx", idx, [u["fg"], u["bg"]]
    bpc = u["bpc"]
    need = (iw * bpc + 7) // 8 * ih
    if len(raw) < need:
        raise StitchError("그림 데이터 길이가 맞지 않음")
    im = Image.frombytes("P", (iw, ih), raw[:need], "raw", {8: "P", 4: "P;4", 2: "P;2", 1: "P;1"}[bpc])
    return "idx", im.tobytes(), u["pal"]


def _merged_unit(page: bytes, g) -> bytes:
    from PIL import Image
    iw, u0 = g[0]["iw"], g[0]
    H = sum(u["ih"] for u in g)
    DH = sum(u["dh"] for u in g)
    parts = [_decode(page, u) for u in g]
    if all(p[0] == "idx" for p in parts):
        colors, where = [], {}
        for p in parts:
            for c in p[2]:
                if c not in where:
                    where[c] = len(colors)
                    colors.append(c)
        if len(colors) <= 256:
            body = b"".join(p[1].translate(bytes(where[c] for c in p[2]) + bytes(256 - len(p[2]))) for p in parts)
            padded = colors + [(0, 0, 0)] * (256 - len(colors))         # 8비트: hival 255 → 팔레트 256칸
            lut = b"\r\n".join(b" ".join(b"%02X%02X%02X" % c for c in padded[i:i + 8]) for i in range(0, 256, 8))
            return (b": %d %d 8 0 %d %d %d %d F F 3 [ 0 ] F \r\nX\r\n<\r\n%s\r\n>\r\ndoclutimage\r\n%s Z\r\n;"
                    % (iw, H, u0["dw"], DH, u0["x"], u0["y"], lut, _a85(_rl_literal(body))))
    big = Image.new("RGB", (iw, H))
    top = 0
    for u, p in zip(g, parts):
        if p[0] == "rgb":
            im = p[1]
        else:
            im = Image.frombytes("P", (iw, u["ih"]), p[1])
            flat = b"".join(bytes(c) for c in p[2])
            im.putpalette(flat + bytes(768 - len(flat)))
            im = im.convert("RGB")
        big.paste(im, (0, top))
        top += u["ih"]
    return (b": %d %d 24 0 %d %d %d %d F F 3 [ 0 0 0 ] F \r\nX\r\ndoNimage\r\n%s Z\r\n;"
            % (iw, H, u0["dw"], DH, u0["x"], u0["y"], _a85(_rl_literal(big.tobytes()))))


def _replace(page: bytes, g) -> list:
    """묶음을 바꿀 (시작, 끝, 새 내용)."""
    blob = _merged_unit(page, g)
    if all("wrap" in u for u in g):
        wx, wy, ww, _ = g[0]["wrap"]
        wh = sum(u["wrap"][3] for u in g)
        return [g[0]["wstart"], g[-1]["wend"], b": %d %d %d %d rc " % (wx, wy, ww, wh) + blob + b"\r\n;"]
    return [g[0]["start"], g[-1]["end"], blob]


# ─────────────────────────────────────────
# PDF 읽기 (pypdfium2)
# ─────────────────────────────────────────

class _Pdf:
    def __init__(self, path: str):
        import pypdfium2 as pdfium
        import pypdfium2.raw as pdfium_c
        self._c = pdfium_c
        self.doc = pdfium.PdfDocument(path)
        self.cache = {}

    def __len__(self):
        return len(self.doc)

    def images(self, i: int) -> list:
        """i쪽 그림들: (왼, 아래, 오른, 위 — PDF 기본 좌표 pt, 폭 px, 높이 px)."""
        if i not in self.cache:
            page = self.doc[i]
            try:
                items = []
                for o in page.get_objects(filter=[self._c.FPDF_PAGEOBJ_IMAGE], max_depth=15):
                    L, B, R, T = o.get_bounds()
                    w, h = o.get_px_size()
                    items.append((round(L, 2), round(B, 2), round(R, 2), round(T, 2), int(w), int(h)))
                self.cache[i] = sorted(items)
            finally:
                page.close()
        return self.cache[i]

    def close(self):
        try:
            self.doc.close()
        except Exception:
            pass


# ─────────────────────────────────────────
# 바깥에서 쓰는 것
# ─────────────────────────────────────────

def stitch(ps_path: str, pdf_path: str, out_ps: str, heartbeat=None) -> list:
    """1차 PDF(pdf_path)에서 조각난 2010 띠 묶음만 합친 PS를 out_ps에 쓴다.
    반환: 합친 묶음 [{page(0부터), rect, strips, pieces, width, height}] — 비었으면 out_ps를 쓰지 않음."""
    beat = heartbeat or (lambda: None)
    pdf = _Pdf(pdf_path)
    try:
        M, torn = None, {}
        for k, seg in enumerate(_segments(ps_path)):
            beat()
            if k == 0:
                M = _mysetup(seg)
                if M is None:
                    return []
                continue
            i = k - 1
            if i >= len(pdf):
                break
            for g in _groups(seg):
                rect = _rect(g, M)
                n = sum(1 for img in pdf.images(i) if _inside(img, rect))
                if n >= 2:
                    torn.setdefault(i, []).append(dict(page=i, start=g[0]["start"], rect=rect, strips=len(g),
                                                       pieces=n, width=g[0]["iw"], height=sum(u["ih"] for u in g)))
        if not torn:
            return []
        merged = []
        with open(out_ps, "wb") as out:
            for k, seg in enumerate(_segments(ps_path)):
                beat()
                i = k - 1
                if i not in torn:
                    out.write(seg)
                    continue
                want = {t["start"]: t for t in torn[i]}
                edits = []
                for g in _groups(seg):
                    t = want.get(g[0]["start"])
                    if t is not None:
                        edits.append(_replace(seg, g))
                        merged.append(t)
                        beat()
                pos = 0
                for s, e, blob in sorted(edits):
                    out.write(seg[pos:s])
                    out.write(blob)
                    pos = e
                out.write(seg[pos:])
        if len(merged) != sum(len(v) for v in torn.values()):
            raise StitchError("PS를 두 번 읽은 결과가 다름")
        return merged
    finally:
        pdf.close()


def verify(first_pdf: str, second_pdf: str, merged: list) -> str:
    """다시 만든 PDF 확인 — 문제가 있으면 이유(빈 문자열 = 통과).
    합친 자리마다 그림이 정확히 1장이고, 그 밖의 그림은 모든 쪽에서 1차 PDF와 위치·크기가 같아야 한다."""
    a, b = _Pdf(first_pdf), _Pdf(second_pdf)
    try:
        if len(a) != len(b):
            return f"쪽 수가 달라짐 ({len(a)} → {len(b)})"
        rects = {}
        for t in merged:
            rects.setdefault(t["page"], []).append(t["rect"])
        for i in range(len(a)):
            ia, ib = a.images(i), b.images(i)
            rs = rects.get(i, [])
            for r in rs:
                if sum(1 for img in ib if _inside(img, r)) != 1:
                    return f"{i + 1}쪽 그림이 한 장으로 합쳐지지 않음"
            rest_a = [img for img in ia if not any(_inside(img, r) for r in rs)]
            rest_b = [img for img in ib if not any(_inside(img, r) for r in rs)]
            if rest_a != rest_b:
                return f"{i + 1}쪽의 다른 그림이 달라짐"
        return ""
    finally:
        a.close()
        b.close()
