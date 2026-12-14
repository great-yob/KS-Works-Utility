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
합친 데이터는 Flate(zlib)로 압축해 쓴다(`_FLATE_SOURCE` — PS 크기·두 번째 Distiller 시간을 줄이려고).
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
import zlib

BAND_BYTES = 3 * 2 ** 20        # 한글 2010의 띠 하나(24비트 기준) 상한
TOLERANCE = 3.0                 # pt — PS 좌표(1200dpi)에서 옮긴 사각형과 PDF 그림 위치 비교 여유
PAGE_MARK = b"%%Page: "

# 그림 한 장(띠 하나)의 머리: `iw ih bpc 0 dw dh x y polarity smooth proc [maskcolor] mask? \n X`
# polarity·smooth·mask? = F, proc = 3(ASCII85 + RunLength) 만 다룬다.
_HDR_KEY = b" F F 3 ["            # 머리의 고정 부분 — ASCII85 데이터엔 공백이 없어 데이터 안에선 나올 수 없다
_HDR = re.compile(rb"(?<![\d-])(\d+) (\d+) (\d+) 0 (\d+) (\d+) (-?\d+) (-?\d+) F F 3 \[([\d ]*)\] F[ \t]*\r?\nX\r?\n")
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

# 속도(2026-12-10, 130쪽 · 그림 40여 장이 2362×4199인 문서에서 10분 넘게 걸림): 표준 base64.a85decode/
# a85encode는 바이트마다 도는 파이썬이라 30 MB에 7.1 s / 2.7 s. numpy로 5글자 묶음을 한꺼번에 계산하면
# 0.17 s / 0.22 s(결과 바이트 동일 — 시험으로 확인). RunLength 풀기는 Pillow의 packbits(같은 규칙: 0–127
# 리터럴, 129–255 반복, 128은 PS에선 끝 · PackBits에선 건너뜀 — 필요한 길이만큼 채우면 멈추므로 같다).
# 단 Pillow packbits는 줄 경계를 넘는 반복을 못 다뤄 한 줄짜리 그림으로 푼다. numpy는 Pillow와 함께 이미
# 워커 exe에 들어 있다; 없으면 표준 함수로(느리지만 결과 같음).
try:
    import numpy as _np
except Exception:                                   # pragma: no cover
    _np = None

_WS = b" \t\r\n\f\v\x00"
_A85_STEP = 5 << 20                                  # 한 번에 계산할 글자 수(5의 배수) — 32비트 메모리 아끼기


def _a85_decode(s: bytes) -> bytes:
    s = s.translate(None, _WS)
    if s.endswith(b"~>"):
        s = s[:-2]
    if b"z" in s:
        s = s.replace(b"z", b"!!!!!")
    if _np is None:
        return base64.a85decode(s)
    n = len(s) // 5 * 5
    out = []
    for i in range(0, n, _A85_STEP):
        a = _np.frombuffer(s, _np.uint8, count=min(_A85_STEP, n - i), offset=i).reshape(-1, 5)
        if a.min() < 33 or a.max() > 117:
            raise StitchError("ASCII85 데이터가 아님")
        v = a[:, 0].astype(_np.uint32) - 33
        for k in range(1, 5):
            v = v * 85 + (a[:, k] - 33)
        out.append(v.astype(">u4").tobytes())
    if n < len(s):
        out.append(base64.a85decode(s[n:]))
    return b"".join(out)


def _rl_decode(b: bytes, need: int) -> bytes:
    """RunLength 데이터에서 need 바이트."""
    if need <= 0:
        return b""
    from PIL import Image
    try:
        return Image.frombytes("L", (need, 1), b, "packbits", "L").tobytes()
    except ValueError:
        raise StitchError("그림 데이터 길이가 맞지 않음")


# 합친 그림의 데이터는 Flate로(한글 2010의 RunLength 그대로면 띠 데이터를 그대로 늘어놓은 셈이라 1.2 GB
# PS가 3.7 GB가 되어 두 번째 Distiller가 그만큼 오래 걸렸다). X가 정해 둔 데이터 읽기 절차 /s
# (setup2asciiproc = currentfile/ASCII85Decode filter/RunLengthDecode filter)를 이 그림에서만 FlateDecode로
# 바꾼다 — doNimage/doclutimage가 /DataSource s 로 읽을 때 쓰이고, Z(im_save restore)가 원래대로 돌린다.
# Distiller는 풀어 낸 화소로 압축을 다시 고르므로 결과 PDF는 같다(검증: verify + 화소 비교).
_FLATE_SOURCE = b"/s{currentfile/ASCII85Decode filter/FlateDecode filter}def\r\n"


def _flate(body: bytes) -> bytes:
    return _a85(zlib.compress(body, 1))


def _a85(b: bytes, col: int = 76) -> bytes:
    if _np is None:
        return base64.a85encode(b, wrapcol=col) + b"~>"
    n = len(b) // 4 * 4
    w = _np.frombuffer(b, ">u4", count=n // 4).astype(_np.uint32)
    d = _np.empty((len(w), 5), _np.uint8)
    for k in range(4, -1, -1):
        d[:, k] = w % 85 + 33
        w //= 85
    del w
    s = d.tobytes() + (base64.a85encode(b[n:]) if n < len(b) else b"")
    del d
    rows = len(s) // col
    o = _np.empty((rows, col + 1), _np.uint8)
    o[:, :col] = _np.frombuffer(s, _np.uint8, count=rows * col).reshape(rows, col)
    o[:, col] = 10
    return o.tobytes() + s[rows * col:] + b"~>"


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


def _headers(page: bytes):
    """그림 머리들. 쪽 전체에 정규식을 돌리면(그림 데이터가 대부분) 1.2 GB PS에서 37 s — 고정 부분을
    bytes.find로 찾고 그 둘레만 맞춰 본다(같은 결과, 1 s 안팎)."""
    j = page.find(_HDR_KEY)
    while j >= 0:
        hit = None
        for m in _HDR.finditer(page, max(0, j - 120), j + 80):
            if m.start() < j < m.end():
                hit = m
                break
        if hit:
            yield hit
            j = page.find(_HDR_KEY, hit.end())
        else:
            j = page.find(_HDR_KEY, j + 1)


def _units(page: bytes):
    """쪽 안의 그림 한 장(띠 하나)들 — 다룰 수 있는 형태만."""
    for m in _headers(page):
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


def _span(u) -> tuple:
    """띠 하나가 PS에서 차지하는 범위 — 잘라내기로 감쌌으면 그것까지."""
    return (u["wstart"], u["wend"]) if "wrap" in u else (u["start"], u["end"])


def _clip(g):
    """합친 그림을 감쌀 잘라내기: None = 없음, (x, y, w, h), False = 이 묶음은 한 그림으로 못 합침.

    * 모든 띠가 감싸였고 잘라내기가 좌우 같고 위아래로 이어짐 → 그 합(쪽 밖으로 크게 나간 그림).
    * 일부만 감싸임(2026-12-15 — 쪽 전체 배경 그림: 쪽 위로 12 단위 나간 첫 띠만 `: 0 0 9165 1764 rc`로
      감싸이고 나머지는 그대로라, 예전 규칙은 첫 띠를 떼고 6개만 합쳐 이음매가 하나 남았다): 감싼 잘라내기가
      띠의 폭을 다 덮고, 묶음 바깥쪽 끝(첫 띠의 위·끝 띠의 아래)만 자를 때만 — 합친 그림 하나를 첫 띠의
      잘린 위부터 끝 띠의 잘린 아래까지로 감싸면 보이는 곳이 띠마다 그대로다."""
    wr = [u for u in g if "wrap" in u]
    if not wr:
        return None
    if len(wr) == len(g) and all(u["wrap"][0] == p["wrap"][0] and u["wrap"][2] == p["wrap"][2]
                                 and u["wrap"][1] == p["wrap"][1] + p["wrap"][3] for p, u in zip(g, g[1:])):
        wx, wy, ww, _ = g[0]["wrap"]
        return (wx, wy, ww, sum(u["wrap"][3] for u in g))
    last = len(g) - 1
    for k, u in enumerate(g):
        if "wrap" not in u:
            continue
        wx, wy, ww, wh = u["wrap"]
        top, bottom = u["y"], u["y"] + u["dh"]
        if not (wx <= u["x"] and wx + ww >= u["x"] + u["dw"]):
            return False                                    # 좌우를 자름 — 다른 띠까지 자르게 됨
        if not (wy < bottom and wy + wh > top):
            return False
        if wy > top and k != 0:
            return False                                    # 위를 자르는 건 첫 띠만
        if wy + wh < bottom and k != last:
            return False                                    # 아래를 자르는 건 끝 띠만
    u0, ul = g[0], g[-1]
    top = max(u0["y"], u0["wrap"][1]) if "wrap" in u0 else u0["y"]
    bottom = ul["y"] + ul["dh"]
    if "wrap" in ul:
        bottom = min(bottom, ul["wrap"][1] + ul["wrap"][3])
    return (u0["x"], top, u0["dw"], bottom - top)


def _banded(g) -> bool:
    """한글 2010 띠 나누기 표식: 띠 높이가 같고(끝만 같거나 작음) 띠 수 = 올림(폭 × 높이 × 3 ÷ 3 MiB)."""
    if len(g) < 2:
        return False
    H = sum(u["ih"] for u in g)
    first = g[0]["ih"]
    return (first >= 8 and all(u["ih"] == first for u in g[:-1]) and g[-1]["ih"] <= first
            and len(g) == math.ceil(g[0]["iw"] * 3 * H / BAND_BYTES))


def _groups(page: bytes):
    """한글 2010이 한 그림을 나눈 띠 묶음들."""
    found, cur = [], []
    for u in _units(page):
        if cur:
            p = cur[-1]
            same = (u["iw"] == p["iw"] and u["dw"] == p["dw"] and u["x"] == p["x"] and u["y"] == p["y"] + p["dh"])
            if same and not page[_span(p)[1]:_span(u)[0]].strip():
                cur.append(u)
                continue
            found.append(cur)
        cur = [u]
    if cur:
        found.append(cur)
    out = []
    for run in found:
        if _clip(run) is not False:
            parts = [run]
        else:                       # 한 그림으로 감쌀 수 없음 — 감싼 것/안 감싼 것끼리 나눠서(예전 규칙)
            parts, piece = [], [run[0]]
            for u in run[1:]:
                if ("wrap" in u) == ("wrap" in piece[-1]):
                    piece.append(u)
                else:
                    parts.append(piece)
                    piece = [u]
            parts.append(piece)
        out += [g for g in parts if _clip(g) is not False and _banded(g)]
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


JOIN = 0.5                      # pt — 이어진 조각 사이 틈 허용


def _pieces(images, rect, M) -> list:
    """1차 PDF에서 이 띠 묶음이 남긴 조각들(2개 이상일 때만 찢어진 것).

    '영역 안'만으로 세면 안 된다(2026-12-14, 실제 문서 두 개에서 합치기 전체가 버려짐):
      * 그림 둘레의 장식 테두리(3 pt 두께의 작은 그림 8개)가 영역 가장자리 3 pt 여유 안에 들어와 조각으로
        세어졌다 → 이미 한 장인 그림까지 '찢어짐'으로 합치고, 확인에서 '한 장이 아님'으로 실패.
      * 쪽 밖으로 크게 나간 그림은 영역이 쪽 폭만 해서, 옆에 따로 놓인 그림이 영역 안에 들어왔다.
    그래서 조각 = 자기 넓이의 절반 이상이 영역과 겹치고, 띠가 쌓이는 방향과 직각인 두 변(세로로 쌓이면
    왼·오른쪽)이 같으며, 쌓이는 방향으로 틈 없이 이어진 것들 중 가장 긴 줄. Distiller가 보이는 부분만
    남기므로(잘라내기) 조각의 변이 영역의 변과 같다고 볼 수는 없다."""
    a, b, c, d = M[:4]
    vertical = abs(d) >= abs(c)                     # 장치 y(띠가 쌓이는 방향)가 PDF에서 세로인가
    x0, y0, x1, y1 = rect
    cand = []
    for img in images:
        L, B, R, T = img[:4]
        area = (R - L) * (T - B)
        ov = max(0.0, min(R, x1) - max(L, x0)) * max(0.0, min(T, y1) - max(B, y0))
        if area > 0 and _inside(img, rect) and ov >= 0.5 * area:
            cand.append(img)
    rows = {}
    for img in cand:
        key = (round(img[0], 1), round(img[2], 1)) if vertical else (round(img[1], 1), round(img[3], 1))
        rows.setdefault(key, []).append(img)
    best = []
    for row in rows.values():
        lo, hi = (1, 3) if vertical else (0, 2)
        row.sort(key=lambda t: t[lo])
        chain = [row[0]]
        for img in row[1:]:
            if abs(img[lo] - chain[-1][hi]) <= JOIN:
                chain.append(img)
            else:
                if len(chain) > len(best):
                    best = chain
                chain = [img]
        if len(chain) > len(best):
            best = chain
    return best if len(best) >= 2 else []


def _same_px(img, t) -> bool:
    """합친 그림의 화소 수가 조각들을 이은 것과 같은가(해상도 그대로). 띠는 그림의 행 단위라 그림 자신의
    좌표로는 늘 폭이 같고 높이가 합이다(쪽 방향과 무관). Distiller가 다운샘플한 그림은 조각마다 따로
    줄일 때와 한 장으로 줄일 때 반올림이 달라(실측 1222 → 1221, 무손실로 합쳐도 같음) 폭 1화소, 높이
    조각 수 − 1 화소까지는 같은 것으로 본다."""
    parts = t["parts"]
    return abs(img[4] - parts[0][4]) <= 1 and abs(img[5] - sum(p[5] for p in parts)) <= max(1, len(parts) - 1)


def _box(images) -> tuple:
    return (min(t[0] for t in images), min(t[1] for t in images), max(t[2] for t in images), max(t[3] for t in images))


def _near(img, box) -> bool:
    return all(abs(img[k] - box[k]) <= TOLERANCE for k in range(4))


# ─────────────────────────────────────────
# 합치기
# ─────────────────────────────────────────

def _decode(page: bytes, u):
    iw, ih = u["iw"], u["ih"]
    need = {"rgb": iw * 3 * ih, "mask": (iw + 7) // 8 * ih}.get(u["kind"]) or (iw * u["bpc"] + 7) // 8 * ih
    raw = _rl_decode(_a85_decode(page[u["data"][0]:u["data"][1]]), need)
    from PIL import Image
    if u["kind"] == "rgb":
        return "rgb", Image.frombytes("RGB", (iw, ih), raw)
    if u["kind"] == "mask":
        bits = Image.frombytes("1", (iw, ih), raw)                          # 0 = 칠함(fg), 1 = 바탕(bg)
        idx = bits.convert("L").tobytes().translate(bytes([0]) + bytes(254) + bytes([1]))
        return "idx", idx, [u["fg"], u["bg"]]
    bpc = u["bpc"]
    im = Image.frombytes("P", (iw, ih), raw, "raw", {8: "P", 4: "P;4", 2: "P;2", 1: "P;1"}[bpc])
    return "idx", im.tobytes(), u["pal"]


def _merged_unit(page: bytes, g) -> tuple:
    """(합친 그림의 PS, JPEG로 저장할 그림인가 — 24비트이고 JPEG가 확실히 작을 때만)."""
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
            return (b": %d %d 8 0 %d %d %d %d F F 3 [ 0 ] F \r\nX\r\n%s<\r\n%s\r\n>\r\ndoclutimage\r\n%s Z\r\n;"
                    % (iw, H, u0["dw"], DH, u0["x"], u0["y"], _FLATE_SOURCE, lut, _flate(body))), False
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
    return (b": %d %d 24 0 %d %d %d %d F F 3 [ 0 0 0 ] F \r\nX\r\n%sdoNimage\r\n%s Z\r\n;"
            % (iw, H, u0["dw"], DH, u0["x"], u0["y"], _FLATE_SOURCE, _flate(big.tobytes()))), _jpeg_pays(big)


# 합친 24비트 그림만 JPEG로(2026-12-14, 사용자 요청 — 파일 크기). Distiller의 자동 선택은 한글 2010이 보낸
# 그림 데이터에 무손실 ZIP을 자주 골라(130쪽 문서: 2010 그대로 146 MB, 2007은 45 MB) 합친 그림도 ZIP이 된다.
# 이 그림 앞에서만 setdistillerparams로 자동 선택을 끄고 DCT(JPEG)를 쓰게 하고, 품질 사전은 자동 선택이
# JPEG를 고를 때 쓰는 /ColorACSImageDict(경성인쇄용: QFactor 0.15, 색 줄이기 없음)를 그대로 쓴다. 그림이
# 끝나면 처음 값으로 되돌린다. 다운샘플링 설정은 건드리지 않으므로 화소 수는 그대로다(verify가 확인).
# 색 압축을 끈 설정(EncodeColorImages false)이면 바꾸지 않고, 설정이 잠겨 있으면(LockDistillerParams)
# Distiller가 무시하므로 지금까지처럼 자동 선택. 팔레트(8비트) 그림은 JPEG 대상이 아니라 그대로 무손실.
_JPEG_ON = (b"\r\nuserdict /ksw_dp currentdistillerparams put\r\n"
            b"userdict /ksw_dp get /EncodeColorImages get { << /AutoFilterColorImages false "
            b"/ColorImageFilter /DCTEncode /ColorImageDict userdict /ksw_dp get /ColorACSImageDict get >> "
            b"setdistillerparams } if\r\n")
_JPEG_OFF = (b"\r\n<< /AutoFilterColorImages userdict /ksw_dp get /AutoFilterColorImages get "
             b"/ColorImageFilter userdict /ksw_dp get /ColorImageFilter get "
             b"/ColorImageDict userdict /ksw_dp get /ColorImageDict get >> setdistillerparams\r\n")


JPEG_GAIN = 0.6                 # 견본에서 JPEG 크기 / 무손실(zlib) 크기가 이보다 작을 때만 JPEG
_SAMPLE_ROWS, _SAMPLE_EVERY = 64, 256


def _jpeg_pays(im) -> bool:
    """JPEG가 무손실보다 확실히 작은 그림인가. 글자·선 위주 그림(스캔한 표 등)은 JPEG가 오히려 2–3배 커지고
    화질만 잃는다(130쪽 문서 실측: 96장 중 41장). 256행마다 64행씩 뽑은 견본을 zlib(1)과 JPEG(품질 90,
    색 줄이기 없음)로 눌러 본 비율로 판단 — Distiller 결과의 비율과 거의 같았고(0.12↔0.12, 0.45↔0.39),
    0.6 미만이면 실제로 30% 넘게 작았다(0.34–0.70). 그림 한 장에 0.1 s 안팎."""
    import io
    from PIL import Image
    rows = [im.crop((0, y, im.width, min(im.height, y + _SAMPLE_ROWS))) for y in range(0, im.height, _SAMPLE_EVERY)]
    sample = Image.new("RGB", (im.width, sum(r.height for r in rows)))
    y = 0
    for r in rows:
        sample.paste(r, (0, y))
        y += r.height
    z = len(zlib.compress(sample.tobytes(), 1))
    buf = io.BytesIO()
    sample.save(buf, "JPEG", quality=90, subsampling=0)
    return z > 0 and len(buf.getvalue()) < JPEG_GAIN * z


def _replace(page: bytes, g, jpeg: bool = True) -> list:
    """묶음을 바꿀 (시작, 끝, 새 내용)."""
    blob, to_jpeg = _merged_unit(page, g)
    clip = _clip(g)
    start, end = _span(g[0])[0], _span(g[-1])[1]
    if clip:
        blob = b": %d %d %d %d rc " % clip + blob + b"\r\n;"
    if jpeg and to_jpeg:
        blob = _JPEG_ON + blob + _JPEG_OFF
    return [start, end, blob], bool(jpeg and to_jpeg)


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

def stitch(ps_path: str, pdf_path: str, out_ps: str, heartbeat=None, progress=None, jpeg: bool = True,
           skip=(), failed=None) -> list:
    """1차 PDF(pdf_path)에서 조각난 2010 띠 묶음만 합친 PS를 out_ps에 쓴다.
    progress(단계, 한 것, 전체): "scan" = 살펴본 쪽 / 쪽 수, "merge" = 합친 그림 / 합칠 그림.
    skip: 합치지 않을 묶음의 key((쪽, PS 위치) — 앞선 시도에서 확인에 실패한 것).
    failed: 주면 합치다 오류가 난 묶음을 {key, page, reason}으로 담고 그 묶음만 건너뛴다(없으면 오류를 올림).
    반환: 합친 묶음 [{key, page(0부터), rect, strips, pieces, parts, box, width, height, jpeg}]
    — 비었으면 out_ps는 쓰였더라도 쓸모없다."""
    beat = heartbeat or (lambda: None)
    step = progress or (lambda *a: None)
    pdf = _Pdf(pdf_path)
    try:
        M, torn = None, {}
        pages = len(pdf)
        for k, seg in enumerate(_segments(ps_path)):
            beat()
            if k == 0:
                M = _mysetup(seg)
                if M is None:
                    return []
                continue
            i = k - 1
            if i >= pages:
                break
            step("scan", i + 1, pages)
            for g in _groups(seg):
                rect = _rect(g, M)
                parts = _pieces(pdf.images(i), rect, M)
                if parts and (i, g[0]["start"]) not in skip:
                    torn.setdefault(i, []).append(dict(key=(i, g[0]["start"]), page=i, start=g[0]["start"],
                                                       rect=rect, strips=len(g),
                                                       pieces=len(parts), parts=parts, box=_box(parts),
                                                       width=g[0]["iw"], height=sum(u["ih"] for u in g)))
        if not torn:
            return []
        merged, done = [], 0
        total = sum(len(v) for v in torn.values())
        step("merge", 0, total)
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
                        try:
                            edit, t["jpeg"] = _replace(seg, g, jpeg)
                        except Exception as e:              # 이 그림만 건너뛴다 — 찢어진 채로(1차 그대로)
                            if failed is None:
                                raise
                            failed.append(dict(key=t["key"], page=i, reason=f"{type(e).__name__}: {e}"))
                            done += 1
                            continue
                        edits.append(edit)
                        merged.append(t)
                        done += 1
                        beat()
                        step("merge", done, total)
                pos = 0
                for s, e, blob in sorted(edits):
                    out.write(seg[pos:s])
                    out.write(blob)
                    pos = e
                out.write(seg[pos:])
        if done != total:
            raise StitchError("PS를 두 번 읽은 결과가 다름")
        return merged
    finally:
        pdf.close()


def check(first_pdf: str, second_pdf: str, merged: list):
    """다시 만든 PDF 확인 → (문서 전체 문제, {key: 그 그림의 문제}). 둘 다 비면 통과.
    합친 묶음마다 조각들이 있던 자리(조각들을 감싸는 사각형)에 그림이 정확히 1장이고 화소 수가 조각을 이은
    것과 같아야 하며, 그것을 뺀 나머지 그림은(테두리·옆 그림 포함) 1차 PDF의 조각 아닌 그림과 위치·크기가
    같아야 한다. 그림별 문제는 그 그림만 빼고 다시 합치면 되고(한 쪽의 나머지 그림이 달라지면 그 쪽의 합친
    그림 모두), 문서 전체 문제(쪽 수가 바뀜, 합친 그림이 없는 쪽이 바뀜)면 1차 PDF를 쓴다."""
    a, b = _Pdf(first_pdf), _Pdf(second_pdf)
    bad = {}
    try:
        if len(a) != len(b):
            return f"쪽 수가 달라짐 ({len(a)} → {len(b)})", bad
        by_page = {}
        for t in merged:
            by_page.setdefault(t["page"], []).append(t)
        for i in range(len(a)):
            rest_a, rest_b = list(a.images(i)), list(b.images(i))
            here = by_page.get(i, [])
            for t in here:
                hits = [img for img in rest_b if _near(img, t["box"])]
                if len(hits) != 1:
                    bad[t["key"]] = "한 장으로 합쳐지지 않음"
                    continue
                if not _same_px(hits[0], t):
                    bad[t["key"]] = (f"화소 수가 달라짐 ({t['parts'][0][4]}×"
                                     f"{sum(p[5] for p in t['parts'])} → {hits[0][4]}×{hits[0][5]})")
                    continue
                if any(part not in rest_a for part in t["parts"]):
                    bad[t["key"]] = "조각을 가를 수 없음"     # 두 묶음이 같은 조각을 잡음
                    continue
                rest_b.remove(hits[0])
                for part in t["parts"]:
                    rest_a.remove(part)
            if any(t["key"] in bad for t in here):
                continue                                    # 그 그림을 빼고 다시 — 이 쪽은 그때 다시 본다
            if rest_a != rest_b:
                if not here:
                    return f"합치지 않은 {i + 1}쪽의 그림이 달라짐", bad
                for t in here:
                    bad[t["key"]] = "같은 쪽 다른 그림이 달라짐"
        return "", bad
    finally:
        a.close()
        b.close()


def verify(first_pdf: str, second_pdf: str, merged: list) -> str:
    """check의 요약 — 문제가 있으면 첫 이유(빈 문자열 = 통과)."""
    fatal, bad = check(first_pdf, second_pdf, merged)
    return fatal or next(iter(bad.values()), "")
