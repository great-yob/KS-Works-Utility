# -*- coding: utf-8 -*-
"""그림 조각 합치기 — 한글이 띠로 나눠 인쇄해 PDF에서 찢어진 그림을 PostScript 단계에서 다시 한 장으로.
모든 버전에서 쓴다: 2010은 큰 그림 모두, 2007도 색이 적은 그림(팔레트·CMYK에서 바뀐 그림)은 같은 3 MiB 띠로
나눠 보낸다(2026-12-16 실측 — cmyk2·huge1에서 7장이 찢어짐). 24비트 사진은 2007이 8000×11000도 한 번에 보냈다.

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

같은 자리에서 더 고친다: 그러데이션 띠 이음매(_grads — 256개 띠를 그림 한 장으로), 투명도를 준 색 채우기의
바둑판 무늬(_dithers — GDI+의 1비트 무늬 반복을 진짜 투명으로), 투명도를 준 그러데이션(_rows — 흰 바탕에 섞여
아래를 가린 1행 그림 묶음을 원래 색의 투명한 그림 한 장으로; 투명도는 문서에서 읽음, doc_gradients). 투명을
넣은 PS는 AllowTransparency를 켠 joboptions 사본으로 변환한다(hwp_topdf.transparency_settings).
그림자·옅은 테두리를 준 그림(_shapes — 줄마다 폭이 다른 1행 그림 묶음을 계단 모양 잘라내기 + 그림 한 장으로)도.
"""

import base64
import bisect
import math
import re
import struct
import zlib

BAND_BYTES = 3 * 2 ** 20        # 한글 2010(과 2007의 색 적은 그림)의 띠 하나(24비트 기준) 상한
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


_A85_CHUNK = 4 * 76 * 8192       # 바이트 — 76글자 줄이 조각 경계에서 끊기지 않게 4×76의 배수(출력 5×76×8192)


def _a85_parts(b: bytes, col: int = 76) -> list:
    """_a85와 같은 결과를 조각 목록으로 — 큰 그림에서 중간 배열이 입력의 5배까지 커지지 않게(2026-12-16)."""
    if _np is None or len(b) <= _A85_CHUNK or col != 76:
        return [_a85(b, col)]
    parts = []
    whole = len(b) // _A85_CHUNK * _A85_CHUNK
    if whole == len(b):
        whole -= _A85_CHUNK                         # 마지막 조각(끝 표시 ~>)은 _a85가 만든다
    view = memoryview(b)
    for i in range(0, whole, _A85_CHUNK):
        parts.append(_a85(view[i:i + _A85_CHUNK].tobytes(), col)[:-2])  # 꽉 찬 줄만 — 끝 표시 떼기
    parts.append(_a85(view[whole:].tobytes(), col))
    return parts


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


def _split_like(g) -> bool:
    """띠 수 공식은 다르지만 한 그림을 띠로 나눈 모양 — 아직 본 적 없는 나누기 방식에 대비(2026-12-16).

    실측한 나누기는 모두 3 MiB 규칙(_banded)이었다: 2010은 큰 그림 모두, 2007은 색이 적은 그림
    (팔레트·CMYK에서 바뀐 그림 — cmyk2·huge1 7장), 2022는 없음. 다른 크기로 나누는 경우가 생겨도 잡도록
    띠 모양만 본다: 띠 높이가 같고(끝만 같거나 작음) 8줄 이상, 세로 배율이 띠마다 같고, 그림이 3 MiB보다
    커서 나눌 만한 것. 1줄짜리 그러데이션 띠(gray2), 작은 장식은 여기서 빠진다. 실제로 찢어졌는지는
    여전히 1차 PDF가 정하고(_pieces), 합친 뒤엔 check가 다른 그림이 그대로인지 확인한다."""
    if len(g) < 2:
        return False
    first = g[0]["ih"]
    if first < 8 or any(u["ih"] != first for u in g[:-1]) or g[-1]["ih"] > first:
        return False
    if g[0]["iw"] * 3 * sum(u["ih"] for u in g) <= BAND_BYTES:
        return False
    # 세로 배율: 한글은 띠의 출력 높이를 띠마다 반올림해, 끝 띠가 비례보다 몇 단위 크기도 하다(테스트.hwp,
    # 2010: 322줄 → 760, 끝 318줄 → 756 — 비례면 750.5). 그래서 2% 안쪽이면 같은 배율로 본다.
    scale = g[0]["dh"] / first
    return all(abs(u["dh"] - u["ih"] * scale) <= 2 + 0.02 * u["dh"] for u in g)


def _groups(page: bytes):
    """한글이 한 그림을 나눈 띠 묶음들(3 MiB 규칙 _banded, 그 밖의 띠 모양 _split_like)."""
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
        out += [g for g in parts if _clip(g) is not False and (_banded(g) or _split_like(g))]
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


def _touching(images) -> bool:
    """이 쪽에 끝이 맞닿아 쌓인(옆으로 겹치는) 그림 쌍이 있나 — 띠 조각(_pieces: 두 변이 같음)과 모양 있는
    그림의 조각(_shape_parts: 폭이 서로 다름)이 있을 수 있는 쪽의 필요조건(쌓이는 방향은 /mysetup을 읽기
    전이라 세로·가로 둘 다 본다). 없으면 그 쪽은 PS에서 살필 필요가 없다."""
    for a, b, lo, hi in ((0, 2, 1, 3), (1, 3, 0, 2)):
        row = sorted(images, key=lambda t: t[lo])
        starts = [t[lo] for t in row]
        for j, t in enumerate(row):
            k = bisect.bisect_left(starts, t[hi] - JOIN)
            while k < len(row) and starts[k] <= t[hi] + JOIN:
                o = row[k]
                if k != j and min(t[b], o[b]) - max(t[a], o[a]) > 0:
                    return True
                k += 1
    return False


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


def _colors(u) -> list:
    """팔레트/흑백 띠의 색 목록(색 번호 순) — 풀지 않고 머리에서."""
    return u["pal"] if u["kind"] == "lut" else [u["fg"], u["bg"]]


def _merged_unit(page: bytes, g) -> tuple:
    """([합친 그림의 PS 조각들], JPEG로 저장할 그림인가 — 24비트이고 JPEG가 확실히 작을 때만).

    띠를 하나씩 풀어 곧바로 압축한다(2026-12-16): 예전엔 합친 그림 전체를 띠 목록 · 큰 그림 · tobytes로
    세 벌 들고 있어서, 한글 2022가 84띠로 나눈 8000×11000 그림(24비트 252 MiB)에서 32비트 워커가
    MemoryError로 그 그림을 못 합쳤다. 결과 바이트는 예전과 같다(zlib는 입력을 나눠 넣어도 같은 출력)."""
    from PIL import Image
    iw, u0 = g[0]["iw"], g[0]
    H = sum(u["ih"] for u in g)
    DH = sum(u["dh"] for u in g)
    if all(u["kind"] in ("lut", "mask") for u in g):
        colors, where = [], {}
        for u in g:
            for c in _colors(u):
                if c not in where:
                    where[c] = len(colors)
                    colors.append(c)
        if len(colors) <= 256:
            z, packed = zlib.compressobj(1), []
            for u in g:
                p = _decode(page, u)
                packed.append(z.compress(p[1].translate(bytes(where[c] for c in p[2]) + bytes(256 - len(p[2])))))
            packed.append(z.flush())
            padded = colors + [(0, 0, 0)] * (256 - len(colors))         # 8비트: hival 255 → 팔레트 256칸
            lut = b"\r\n".join(b" ".join(b"%02X%02X%02X" % c for c in padded[i:i + 8]) for i in range(0, 256, 8))
            head = (b": %d %d 8 0 %d %d %d %d F F 3 [ 0 ] F \r\nX\r\n%s<\r\n%s\r\n>\r\ndoclutimage\r\n"
                    % (iw, H, u0["dw"], DH, u0["x"], u0["y"], _FLATE_SOURCE, lut))
            return [head, *_a85_parts(b"".join(packed)), b" Z\r\n;"], False
    # 견본(JPEG 판단): 256행마다 64행 — 그림이 아주 크면 견본이 SAMPLE_CAP을 넘지 않게 간격만 넓힌다
    every = _SAMPLE_EVERY * max(1, math.ceil(iw * 3 * H * _SAMPLE_ROWS / _SAMPLE_EVERY / SAMPLE_CAP))
    z, packed, rows, top = zlib.compressobj(1), [], [], 0
    for u in g:
        p = _decode(page, u)
        if p[0] == "rgb":
            im = p[1]
        else:
            im = Image.frombytes("P", (iw, u["ih"]), p[1])
            flat = b"".join(bytes(c) for c in p[2])
            im.putpalette(flat + bytes(768 - len(flat)))
            im = im.convert("RGB")
        del p
        packed.append(z.compress(im.tobytes()))
        bottom = top + u["ih"]
        for y in range(top // every * every, bottom, every):
            a, b = max(y, top), min(y + _SAMPLE_ROWS, bottom)
            if a < b:
                rows.append(im.crop((0, a - top, iw, b - top)))
        top = bottom
        del im
    packed.append(z.flush())
    head = (b": %d %d 24 0 %d %d %d %d F F 3 [ 0 0 0 ] F \r\nX\r\n%sdoNimage\r\n"
            % (iw, H, u0["dw"], DH, u0["x"], u0["y"], _FLATE_SOURCE))
    body = b"".join(packed)
    del packed
    return [head, *_a85_parts(body), b" Z\r\n;"], _jpeg_pays(rows)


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
SAMPLE_CAP = 32 << 20           # 견본 24비트 바이트 상한 — 넘으면 간격을 넓힌다(보통 그림은 그대로 256행마다)


def _jpeg_pays(rows) -> bool:
    """JPEG가 무손실보다 확실히 작은 그림인가(rows = 견본 행 묶음들, 위에서부터). 글자·선 위주 그림(스캔한 표
    등)은 JPEG가 오히려 2–3배 커지고 화질만 잃는다(130쪽 문서 실측: 96장 중 41장). 256행마다 64행씩 뽑은
    견본을 zlib(1)과 JPEG(품질 90, 색 줄이기 없음)로 눌러 본 비율로 판단 — Distiller 결과의 비율과 거의
    같았고(0.12↔0.12, 0.45↔0.39), 0.6 미만이면 실제로 30% 넘게 작았다(0.34–0.70). 그림 한 장에 0.1 s 안팎."""
    import io
    from PIL import Image
    if not rows:
        return False
    sample = Image.new("RGB", (rows[0].width, sum(r.height for r in rows)))
    y = 0
    for r in rows:
        sample.paste(r, (0, y))
        y += r.height
    z = len(zlib.compress(sample.tobytes(), 1))
    buf = io.BytesIO()
    sample.save(buf, "JPEG", quality=90, subsampling=0)
    return z > 0 and len(buf.getvalue()) < JPEG_GAIN * z


def _replace(page: bytes, g, jpeg: bool = True) -> list:
    """묶음을 바꿀 (시작, 끝, [새 내용 조각들]) — 큰 그림을 한 덩어리로 잇지 않으려고 조각째."""
    blob, to_jpeg = _merged_unit(page, g)
    clip = _clip(g)
    start, end = _span(g[0])[0], _span(g[-1])[1]
    if clip:
        blob = [b": %d %d %d %d rc " % clip, *blob, b"\r\n;"]
    if jpeg and to_jpeg:
        blob = [_JPEG_ON, *blob, _JPEG_OFF]
    return [start, end, blob], bool(jpeg and to_jpeg)


# ─────────────────────────────────────────
# 그러데이션 띠 (2026-12-16)
# ─────────────────────────────────────────
# 한글은 셀·글상자의 그러데이션 채우기를 색이 조금씩 다른 띠 256개로 그려 보낸다 — 띠마다
# `: x y w h rc N <사각형> C [색 공간] <색> scol O ;` (잘라내기 + 채운 사각형). PDF에서도 사각형 256개라,
# 가장자리를 부드럽게 그리는 뷰어(Acrobat 등)에서는 맞닿은 띠 사이마다 옅은 세로줄이 보인다(사용자 신고:
# "그러데이션 배경이 찢어짐", 테스트.hwp — 2010·2007·2022 모두, Ghostscript 안티에일리어싱 렌더에서도 보임).
# 띠 묶음을 1200 dpi 장치 단위마다 한 화소인 1줄짜리 그림(가로 그러데이션이면 1×N 세로)으로 바꾼다 — 그림
# 안에는 가장자리가 없어 줄이 생기지 않고, 색은 띠 그대로다. 마지막 띠는 원래대로 남겨(그 위에 다시 칠함)
# 뒤 내용이 쓰는 색 공간 상태(colspABC 등)가 원래와 같게 한다. 오탐 막기: 맞닿은 띠 GRAD_MIN개 이상,
# 이웃 띠의 색 차가 GRAD_STEP 이하이고 처음과 끝 색이 다를 것(같은 색 셀 배경 줄, 줄무늬 표는 제외).
_BAND_KEY = b" rc N "
_BAND = re.compile(rb": (-?\d+) (-?\d+) (\d+) (\d+) rc N (-?\d+) (-?\d+) M (-?\d+) (-?\d+) I (-?\d+) (-?\d+) I "
                   rb"(-?\d+) (-?\d+) I (-?\d+) (-?\d+) I C[ \t]*\r?\n"
                   rb"(?:(/Device(?:Gray|RGB|CMYK)) dup setcolorspace /colspABC exch def[ \t]*\r?\n)?"
                   rb"((?:[\d.]+ )+)scol[ \t]+O ;")
GRAD_MIN = 16                   # 이만큼 이어진 띠부터 그러데이션으로 본다(한글은 256개)
GRAD_STEP = 0.02                # 이웃 띠 색 차 상한(0~1) — 그러데이션은 1/255 안팎


def _bands(page: bytes):
    """쪽 안의 띠 블록들: dict(start, end, rect=(x0, y0, x1, y1) 보이는 곳, color=(성분…), cs)."""
    j = page.find(_BAND_KEY)
    while j >= 0:
        k = page.rfind(b": ", max(0, j - 40), j)
        m = _BAND.match(page, k) if k >= 0 else None
        if m:
            cx, cy, cw, ch = map(int, m.group(1, 2, 3, 4))
            px = [int(v) for v in m.group(5, 7, 9, 11, 13)]
            py = [int(v) for v in m.group(6, 8, 10, 12, 14)]
            nums = m.group(16).split()
            comps = tuple(float(v) for v in nums[:-1])
            x0, x1 = max(cx, min(px)), min(cx + cw, max(px))
            y0, y1 = max(cy, min(py)), min(cy + ch, max(py))
            if x1 > x0 and y1 > y0 and len(comps) in (1, 3, 4) and all(0 <= v <= 1 for v in comps):
                yield dict(start=m.start(), end=m.end(), rect=(x0, y0, x1, y1), color=comps, cs=m.group(15))
            j = page.find(_BAND_KEY, m.end())
        else:
            j = page.find(_BAND_KEY, j + 1)


def _rgb(c) -> tuple:
    return c * 3 if len(c) == 1 else c


def _grad_ok(run) -> bool:
    if len(run) < GRAD_MIN:
        return False
    if any(len(b["color"]) == 4 for b in run) and not all(len(b["color"]) == 4 for b in run):
        return False                                    # CMYK와 다른 색 공간이 섞임 — 건드리지 않음
    cols = [b["color"] if len(b["color"]) == 4 else _rgb(b["color"]) for b in run]
    if cols[0] == cols[-1]:
        return False
    return all(max(abs(p - q) for p, q in zip(a, b)) <= GRAD_STEP for a, b in zip(cols, cols[1:]))


def _grads(page: bytes) -> list:
    """그러데이션 띠 묶음들: [dict(start, end, keep, axis, rect, bands)] — keep = 남겨 둘 마지막 띠의 시작."""
    out, cur = [], []

    def close():
        if _grad_ok(cur):
            x0 = min(b["rect"][0] for b in cur)
            y0 = min(b["rect"][1] for b in cur)
            x1 = max(b["rect"][2] for b in cur)
            y1 = max(b["rect"][3] for b in cur)
            out.append(dict(start=cur[0]["start"], end=cur[-1]["end"], keep=cur[-1]["start"], axis=cur[0]["axis"],
                            rect=(x0, y0, x1, y1), bands=list(cur)))

    for b in _bands(page):
        if cur:
            p = cur[-1]
            (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = p["rect"], b["rect"]
            gap = not page[p["end"]:b["start"]].strip()
            horiz = (ay0, ay1) == (by0, by1) and (abs(bx1 - ax0) <= 2 or abs(bx0 - ax1) <= 2)
            vert = (ax0, ax1) == (bx0, bx1) and (abs(by1 - ay0) <= 2 or abs(by0 - ay1) <= 2)
            axis = "x" if horiz else "y" if vert else None
            if gap and axis and p.get("axis", axis) == axis:
                b["axis"] = axis
                if len(cur) == 1:
                    cur[0]["axis"] = axis
                cur.append(b)
                continue
            close()
        b.pop("axis", None)
        cur = [b]
    if cur:
        close()
    return out


def _grad_unit(g) -> list:
    """그러데이션 묶음을 바꿀 PS 조각들: 1줄짜리 그림 + 남겨 둔 마지막 띠 앞의 색 공간 줄."""
    x0, y0, x1, y1 = g["rect"]
    horiz = g["axis"] == "x"
    n = (x1 - x0) if horiz else (y1 - y0)
    cmyk = len(g["bands"][0]["color"]) == 4
    gray = all(len(b["color"]) == 1 for b in g["bands"])
    ncomp = 4 if cmyk else 1 if gray else 3
    line = bytearray(n * ncomp)
    for b in g["bands"]:                                # 칠한 순서대로 — 겹친 곳은 나중 띠
        bx0, by0, bx1, by1 = b["rect"]
        lo, hi = ((bx0 - x0, bx1 - x0) if horiz else (by0 - y0, by1 - y0))
        c = b["color"] if (cmyk or gray) else _rgb(b["color"])
        px = bytes(max(0, min(255, round(v * 255))) for v in c)
        line[lo * ncomp:hi * ncomp] = px * (hi - lo)
    cs = (b"/DeviceCMYK", b"/DeviceGray", b"/DeviceRGB")[0 if cmyk else 1 if gray else 2]
    w, h = (n, 1) if horiz else (1, n)
    hexdata = bytes(line).hex().upper().encode("ascii")
    rows = b"\r\n".join(hexdata[i:i + 78] for i in range(0, len(hexdata), 78))
    blob = (b": %d %d %d %d rc %d %d translate %d %d scale %s setcolorspace\r\n"
            b"<</ImageType 1/Width %d/Height %d/BitsPerComponent 8/Decode[%s]/ImageMatrix[%d 0 0 %d 0 0]"
            b"/Interpolate false/DataSource currentfile/ASCIIHexDecode filter>>image\r\n%s>\r\n;\r\n"
            % (x0, y0, x1 - x0, y1 - y0, x0, y0, x1 - x0, y1 - y0, cs, w, h, b" ".join([b"0 1"] * ncomp), w, h, rows))
    last = g["bands"][-1]
    if last["cs"] is None:                              # 마지막 띠가 앞 띠의 색 공간을 이어 씀 — 그 줄을 다시 둔다
        before = next((b["cs"] for b in reversed(g["bands"][:-1]) if b["cs"]), None)
        if before:
            blob += b": %s dup setcolorspace /colspABC exch def ;\r\n" % before
    return [blob]


def _dev_box(rect, M) -> tuple:
    """장치 좌표 사각형 (x0, y0, x1, y1) → PDF 기본 좌표 상자 (왼, 아래, 오른, 위)."""
    a, b, c, d, tx, ty = M
    x0, y0, x1, y1 = rect
    pts = [(a * x + c * y + tx, b * x + d * y + ty) for x in (x0, x1) for y in (y0, y1)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _grad_box(g, M) -> tuple:
    return _dev_box(g["rect"], M)


def _band_paths(paths) -> bool:
    """1차 PDF 쪽에 맞닿은 같은 높이(또는 같은 폭) 사각형이 GRAD_MIN개 넘게 이어졌나 — 그러데이션 띠가 있을
    수 있는 쪽(PS를 살필 쪽)의 필요조건."""
    for a, b, lo, hi in ((1, 3, 0, 2), (0, 2, 1, 3)):
        rows = {}
        for t in paths:
            rows.setdefault((round(t[a], 1), round(t[b], 1)), []).append(t)
        for row in rows.values():
            if len(row) < GRAD_MIN:
                continue
            row.sort(key=lambda t: t[lo])
            n = 1
            for p, q in zip(row, row[1:]):
                n = n + 1 if q[lo] <= p[hi] + 0.5 else 1
                if n >= GRAD_MIN:
                    return True
    return False


# ─────────────────────────────────────────
# 원형(동심) 그러데이션 (2026-12-16)
# ─────────────────────────────────────────
# 원형 그러데이션(개체 속성 › 채우기 › 그러데이션 › 원형)은 띠가 아니라 **한가운데로 갈수록 작아지는 원**
# (베지어 4개) 수십 개로 온다 — 겹마다 `: x y w h rc N <원> C [색 공간] <색> scol O ;` (O = eofill, 잘라내기 =
# 개체 상자 ∩ 원의 외접 사각형, 한 잘라내기 안에 원이 둘 들어오기도 함). 바깥 원부터 칠하고 그 위에 작은 원을
# 덮어 칠하므로 PDF에서는 원 경로 수십 개 — 사용자 신고(2026-12-16, 425체계 보고서 표지 1쪽의 막대 3개,
# 2010·2022 같음): "그러데이션 찢어짐" — Acrobat 개체 선택에서 겹친 원 150개로 보임. 선형 띠와 같이 한 장으로
# 바꾼다: 칠한 차례대로 겹을 그린 색 번호 그림(8비트 Indexed — 무손실, 겹 수 ≤ 256) 한 장을 첫 겹의 잘라내기
# ∩ 첫 원으로 잘라 그린다(바깥 테두리는 원래 경로 그대로). 화소 = 1200 dpi 장치 단위 하나(큰 개체만
# RING_PIXELS를 넘지 않게 넓힘). 마지막 겹은 _grad_unit처럼 원래대로 남긴다(뒤 내용이 쓰는 colspABC).
# 오탐 막기: 맞닿아 이어진 겹 GRAD_MIN개 이상, 모양은 모두 첫 겹과 같은 종류(베지어 4개 = 원·타원, 직선 4개 =
# 사각형), 중심이 같고 외접 사각형이 앞 겹 안에 들어가며, 잘라내기도 첫 잘라내기 안, 이웃 겹 색 차 ≤ GRAD_STEP,
# 처음과 끝 색이 다를 것. 사각형 그러데이션도 같은 꼴이면 같이 바뀐다(실제 문서로는 아직 못 봄).
_RING_HEAD = re.compile(rb": (-?\d+) (-?\d+) (\d+) (\d+) rc ")
_RING_FILL = re.compile(rb"N (-?\d+) (-?\d+) M ((?:(?:-?\d+ ){6}-c |(?:-?\d+ ){2}I )+)C[ \t]*\r?\n"
                        rb"(?:(/Device(?:Gray|RGB|CMYK)) dup setcolorspace /colspABC exch def[ \t]*\r?\n)?"
                        rb"((?:[\d.]+ )+)scol[ \t]+O[ \t]*")
_RING_END = re.compile(rb";[ \t]*")
RING_CENTER = 2                 # 장치 단위 — 겹의 중심(외접 사각형 가운데)이 이만큼 안에서 같아야 함
RING_PIXELS = 8 << 20           # 원형 그러데이션 그림 화소 상한(1바이트/화소) — 넘으면 화소를 넓힌다


def _ring_fill(m) -> dict:
    sx, sy = int(m.group(1)), int(m.group(2))
    ops = m.group(3)
    nums = [int(v) for v in re.findall(rb"-?\d+", ops)]
    curves = ops.count(b"-c")
    lines = ops.count(b" I ")
    xs, ys = [sx] + nums[0::2], [sy] + nums[1::2]
    return dict(start=m.start(), end=m.end(), start_pt=(sx, sy), ops=ops, kind=(curves, lines),
                bbox=(min(xs), min(ys), max(xs), max(ys)), cs=m.group(4),
                color=tuple(float(v) for v in m.group(5).split()[:-1]))


def _ring_group(page: bytes, k: int):
    """`: x y w h rc` + 칠한 모양 1개 이상 + `;` 하나 → dict(start, end, clip, fills) — 아니면 None."""
    m = _RING_HEAD.match(page, k)
    if not m:
        return None
    x, y, w, h = map(int, m.groups())
    pos, fills = m.end(), []
    while True:
        f = _RING_FILL.match(page, pos)
        if not f:
            break
        d = _ring_fill(f)
        if len(d["color"]) not in (1, 3, 4) or not all(0 <= v <= 1 for v in d["color"]):
            return None
        d["clip"] = (x, y, x + w, y + h)
        fills.append(d)
        pos = f.end()
    e = _RING_END.match(page, pos)
    if not fills or not e:
        return None
    return dict(start=k, end=e.end(), clip=(x, y, x + w, y + h), fills=fills)


def _ring_groups(page: bytes):
    j = page.find(_BAND_KEY)
    while j >= 0:
        k = page.rfind(b": ", max(0, j - 40), j)
        g = _ring_group(page, k) if k >= 0 else None
        if g:
            yield g
            j = page.find(_BAND_KEY, g["end"])
        else:
            j = page.find(_BAND_KEY, j + 1)


def _center(b) -> tuple:
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _ring_follows(first, prev, f) -> bool:
    """f가 first에서 시작한 동심 그러데이션의 다음 겹인가(prev = 바로 앞 겹)."""
    if f["kind"] != first["kind"] or f["kind"] not in ((4, 0), (0, 4)):
        return False
    (ax, ay), (bx, by) = _center(first["bbox"]), _center(f["bbox"])
    if abs(ax - bx) > RING_CENTER or abs(ay - by) > RING_CENTER:
        return False
    p, q = prev["bbox"], f["bbox"]
    if not (q[0] >= p[0] and q[1] >= p[1] and q[2] <= p[2] and q[3] <= p[3]):
        return False                                        # 앞 겹 안에 들어가야(안쪽으로 줄어듦)
    c0, c1 = first["clip"], f["clip"]
    if not (c1[0] >= c0[0] and c1[1] >= c0[1] and c1[2] <= c0[2] and c1[3] <= c0[3]):
        return False
    a, b = prev["color"], f["color"]
    if (len(a) == 4) != (len(b) == 4):
        return False
    if len(a) != 4:
        a, b = _rgb(a), _rgb(b)
    return max(abs(u - v) for u, v in zip(a, b)) <= GRAD_STEP


def _rings(page: bytes) -> list:
    """동심 그러데이션 묶음들: [dict(start, end, keep, groups, fills, rect, step, size)] — keep = 남겨 둘 마지막
    겹 묶음(`: … ;`)의 시작, rect = 그림을 놓을 장치 사각형(첫 잘라내기 ∩ 첫 모양), step = 화소 하나의 장치
    단위, size = (폭, 높이) 화소."""
    out, cur = [], []

    def close():
        fills = [f for g in cur for f in g["fills"]]
        if len(fills) < GRAD_MIN or fills[0]["color"] == fills[-1]["color"] or fills[0]["bbox"] == fills[-1]["bbox"]:
            return
        c, b = cur[0]["clip"], fills[0]["bbox"]
        x0, y0, x1, y1 = max(c[0], b[0]), max(c[1], b[1]), min(c[2], b[2]), min(c[3], b[3])
        if x1 <= x0 or y1 <= y0:
            return
        s = 1
        while math.ceil((x1 - x0) / s) * math.ceil((y1 - y0) / s) > RING_PIXELS:
            s += 1
        W, H = math.ceil((x1 - x0) / s), math.ceil((y1 - y0) / s)
        out.append(dict(start=cur[0]["start"], end=cur[-1]["end"], keep=cur[-1]["start"], groups=list(cur),
                        fills=fills, step=s, size=(W, H), rect=(x0, y0, x0 + W * s, y0 + H * s)))

    for g in _ring_groups(page):
        fl = g["fills"]
        own = all(_ring_follows(fl[0], p, f) for p, f in zip(fl, fl[1:]))
        if cur and own and not page[cur[-1]["end"]:g["start"]].strip():
            first, prev = cur[0]["fills"][0], cur[-1]["fills"][-1]
            if _ring_follows(first, prev, fl[0]) and all(_ring_follows(first, p, f) for p, f in zip(fl, fl[1:])):
                cur.append(g)
                continue
        close()
        cur = [g] if own else []
    close()
    return out


def _flatten(f, x0: float, y0: float, s: int) -> list:
    """모양 경로 → 그림 화소 좌표의 다각형(화소 가운데가 정수). 베지어는 잘게 꺾은선으로."""
    def px(x, y):
        return ((x - x0) / s - 0.5, (y - y0) / s - 0.5)

    nums = [int(v) for v in re.findall(rb"-?\d+", f["ops"])]
    pts, cur, k = [px(*f["start_pt"])], f["start_pt"], 0
    for op in re.findall(rb"-c|I", f["ops"]):
        if op == b"I":
            cur = (nums[k], nums[k + 1])
            pts.append(px(*cur))
            k += 2
            continue
        p0, p1, p2, p3 = cur, (nums[k], nums[k + 1]), (nums[k + 2], nums[k + 3]), (nums[k + 4], nums[k + 5])
        k += 6
        n = max(8, min(512, int(math.dist(p0, p3) / s / 2)))
        for i in range(1, n + 1):
            t = i / n
            a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
            pts.append(px(a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
        cur = p3
    return pts


def _ring_unit(g) -> list:
    """동심 그러데이션 묶음을 바꿀 PS 조각들: 첫 잘라내기 ∩ 첫 모양으로 자른 색 번호 그림 + 남겨 둔 마지막 겹
    앞의 색 공간 줄."""
    from PIL import Image, ImageDraw
    fills, s = g["fills"], g["step"]
    W, H = g["size"]
    x0, y0 = g["rect"][:2]
    cmyk = len(fills[0]["color"]) == 4
    gray = all(len(f["color"]) == 1 for f in fills)
    palette, index = [], {}
    for f in fills:
        c = f["color"] if (cmyk or gray) else _rgb(f["color"])
        px = bytes(max(0, min(255, round(v * 255))) for v in c)
        if px not in index:
            index[px] = len(palette)
            palette.append(px)
        f["_ix"] = index[px]
    if len(palette) > 256:
        raise StitchError("색이 256개 넘음")
    img = Image.new("L", (W, H), fills[0]["_ix"])          # 첫 겹 = 그림 전체(밖은 아래 잘라내기가 자름)
    for f in fills[1:]:                                     # 칠한 차례대로 — 잘라내기 안 · 모양 안의 화소
        c = f["clip"]
        i0 = max(0, math.ceil((c[0] - x0) / s - 0.5))
        j0 = max(0, math.ceil((c[1] - y0) / s - 0.5))
        i1 = min(W, math.ceil((c[2] - x0) / s - 0.5))
        j1 = min(H, math.ceil((c[3] - y0) / s - 0.5))
        if i1 <= i0 or j1 <= j0:
            continue
        mask = Image.new("L", (i1 - i0, j1 - j0), 0)
        ImageDraw.Draw(mask).polygon([(x - i0, y - j0) for x, y in _flatten(f, x0, y0, s)], fill=255)
        img.paste(f["_ix"], (i0, j0, i1, j1), mask)
    cs = (b"/DeviceCMYK", b"/DeviceGray", b"/DeviceRGB")[0 if cmyk else 1 if gray else 2]
    f0, c0 = fills[0], g["groups"][0]["clip"]
    data = _a85_parts(zlib.compress(img.tobytes(), 6))
    del img
    lut = b"".join(palette).hex().upper().encode("ascii")
    lut = b"\r\n".join(lut[i:i + 78] for i in range(0, len(lut), 78))
    head = (b": %d %d %d %d rc N %d %d M %sC eoclip N\r\n%d %d translate %d %d scale\r\n"
            b"[/Indexed %s %d <%s>] setcolorspace\r\n"
            b"<</ImageType 1/Width %d/Height %d/BitsPerComponent 8/Decode[0 255]/ImageMatrix[%d 0 0 %d 0 0]"
            b"/Interpolate false/DataSource currentfile/ASCII85Decode filter/FlateDecode filter>>image\r\n"
            % (c0[0], c0[1], c0[2] - c0[0], c0[3] - c0[1], f0["start_pt"][0], f0["start_pt"][1], f0["ops"],
               x0, y0, W * s, H * s, cs, len(palette) - 1, lut, W, H, W, H))
    blob = [head, *data, b"\r\n;\r\n"]
    last = g["groups"][-1]
    if last["fills"][0]["cs"] is None:                      # 마지막 겹이 앞 겹의 색 공간을 이어 씀 — 그 줄을 다시 둔다
        before = next((f["cs"] for f in reversed(fills[:-len(last["fills"])]) if f["cs"]), None)
        if before:
            blob.append(b": %s dup setcolorspace /colspABC exch def ;\r\n" % before)
    return blob


# ─────────────────────────────────────────
# 줄로 그린 글자 — 한글 2022의 HFT 글꼴 (2026-12-16)
# ─────────────────────────────────────────
# 한글 2022는 HFT 글꼴(한양신명조·한양중고딕·휴먼명조(HFT) …)을 PostScript 프린터로 보낼 때 글꼴로 내보내지
# 않고 글자를 1200 dpi로 래스터화해 **장치 한 줄의 가로 구간마다 선 하나**를 긋는다: `1 Lw solid N x1 y M x2 y I K`
# (moveto lineto stroke) — 425체계 보고서 3쪽 하나에 85,723개. 2010은 같은 글꼴을 Type 3 글꼴로 보낸다(정상).
# PDF에서도 선 경로 수만 개라 Acrobat 개체 선택에서 글자가 가로줄로 찢겨 보이고(사용자 신고), '가는 선 향상'이
# 선마다 1화소 굵기로 그려 글자가 굵고 번져 보이며, 화면 그리기가 느리다. 이어진 선 묶음(STROKE_MIN개 이상,
# 모두 가로, 사이에 아무것도 없음)을 한 경로로 모아 `strokepath fill` — 선 굵기·끝 모양·점선은 그때의 그래픽
# 상태 그대로 PS가 외곽선으로 바꾸므로 칠해지는 곳은 원래와 정확히 같고, PDF에는 채운 경로 하나만 남는다.
# 그리는 시간 자체(이 문서 4쪽 2022 100 s · 2010 6 s)는 여기서 줄일 수 없어, hwp_topdf는 2022로 인쇄하는 동안
# 'HFT를 다른 방법으로 인쇄'를 켜 이 줄 대신 투명 비트맵으로 받는다(_xors). 이것은 그 설정을 켜지 못했을 때의 대비.
_STROKE_KEY = b" I K"
_STROKE = re.compile(rb"N (-?\d+) (-?\d+) M (-?\d+) (-?\d+) I K[ \t]*\r?\n")
STROKE_MIN = 64                 # 이만큼 이어진 가로선부터 줄로 그린 글자로 본다
STROKE_ROWS = 8                 # 글자는 장치 줄이 위아래로 빈틈없이 쌓인다(실측 83~216줄) — 이보다 적으면 점선
STROKE_LINE = 8                 # 바꾼 PS 한 줄에 넣는 선 수


def _stacked(ys) -> bool:
    """가로선들이 위아래로 맞붙은 장치 줄 STROKE_ROWS개 이상에 걸쳐 있나.

    표의 점선 테두리도 같은 꼴의 짧은 선 수십~수백 개다(2010 실측: `N x y M x+8 y I K`를 20 간격으로) —
    다만 한 줄에 늘어설 뿐이다. 이걸 글자로 세어 글자가 멀쩡한 2010 문서에 '줄무늬 글자 12곳'이라고
    알렸다(2026-12-23 사용자 신고: 어떤 글자인지 찾을 수 없음 — 다섯 쪽 모두 점선 테두리였다).
    2010도 『 』는 줄로 그리므로(83~89줄) 버전으로는 가르지 못한다."""
    run, last = 0, None
    for y in sorted(set(ys)):
        run = run + 1 if last is not None and y == last + 1 else 1
        if run >= STROKE_ROWS:
            return True
        last = y
    return False


def _strokes(page: bytes) -> list:
    """줄로 그린 글자 묶음들: [dict(start, end, lines=[(x1, y, x2)], rect=(x0, y0, x1, y1) 장치 좌표)]."""
    out = []
    j = page.find(_STROKE_KEY)
    while j >= 0:
        k = page.rfind(b"N ", max(0, j - 40), j)
        m = _STROKE.match(page, k) if k >= 0 else None
        if not m or m.end() < j:
            j = page.find(_STROKE_KEY, j + 1)
            continue
        run, pos = [m], m.end()
        while True:
            n = _STROKE.match(page, pos)
            if not n:
                break
            run.append(n)
            pos = n.end()
        lines = [tuple(map(int, r.groups())) for r in run]
        if len(run) >= STROKE_MIN and all(b == d for _, b, _, d in lines) and _stacked(b for _, b, _, _ in lines):
            xs = [v for a, _, c, _ in lines for v in (a, c)]
            ys = [b for _, b, _, _ in lines]
            out.append(dict(start=run[0].start(), end=pos, lines=[(a, b, c) for a, b, c, _ in lines],
                            rect=(min(xs), min(ys), max(xs), max(ys) + 1)))
        j = page.find(_STROKE_KEY, pos)
    return out


def _stroke_unit(g) -> list:
    """선 묶음 → 한 경로의 외곽선 채우기."""
    parts = [b"%d %d M %d %d I" % (a, b, c, b) for a, b, c in g["lines"]]
    body = b"\r\n".join(b" ".join(parts[i:i + STROKE_LINE]) for i in range(0, len(parts), STROKE_LINE))
    return [b"N ", body, b"\r\nstrokepath fill\r\n"]


def _hair_paths(paths) -> bool:
    """1차 PDF 쪽에 아주 얇은(장치 1~2줄) 가로 경로가 STROKE_MIN개 넘게 있나 — 줄로 그린 글자의 필요조건."""
    n = 0
    for L, B, R, T in paths:
        if T - B <= 0.15 and R > L:
            n += 1
            if n >= STROKE_MIN:
                return True
    return False


def _ring_paths(paths) -> bool:
    """1차 PDF 쪽에 중심이 같고 크기가 다른 경로가 GRAD_MIN개 넘게 있나 — 동심 그러데이션이 있을 수 있는 쪽의
    필요조건(경로 상자는 잘라내기 전 모양 그대로라 겹의 원 크기가 다 다르다)."""
    by = {}
    for L, B, R, T in paths:
        by.setdefault((round(L + R), round(B + T)), set()).add((round(R - L, 1), round(T - B, 1)))
    for (x, y) in by:
        n = sum(len(by.get((x + dx, y + dy), ())) for dx in (-1, 0, 1) for dy in (-1, 0, 1))
        if n >= GRAD_MIN:
            return True
    return False


# ─────────────────────────────────────────
# 투명 비트맵으로 그린 글자 — 한글 2022 'HFT를 다른 방법으로 인쇄' (2026-12-16)
# ─────────────────────────────────────────
# 2022의 프린터별 고급 선택 사항 'HFT를 다른 방법으로 인쇄'(레지스트리 Print Setting\Flags\<프린터> 비트 8 —
# hwp_topdf.HftMode)를 켜면 HFT 글자를 줄(_strokes) 대신 글자 덩어리마다 1200 dpi 비트맵 세 장으로 보낸다:
#   `: … 24비트 그림 A doNimage ; : … 1비트 마스크 M  0 0 0 1 Y ; : … 같은 그림 A doNimage ;`
# 같은 자리·같은 크기. GDI의 투명 비트맵 그리기(XOR A → AND M → XOR A: M이 0인 곳은 A 색, 1인 곳은 바탕
# 그대로)를 ROP 없는 PostScript로 그대로 옮긴 것이라 A가 불투명하게 덮여, 색 바탕 위 흰 글자(장 번호 'I')가
# 흰 네모가 된다(흰 바탕 위 글자는 A의 바탕도 흰색이라 멀쩡해 보임). 인쇄는 4쪽 1.6 s(줄로는 80 s).
# 세 장을 원래 뜻대로 바꾼다: M이 0인 곳에 A의 색을 칠하는 imagemask 하나(색마다 하나) — 색 1개면 원래 M 데이터
# 그대로 색만 바꾸고, 칠할 곳이 없는 덩어리(띄어쓰기)는 지운다. 2026-12-16 425체계 보고서: 4쪽 173덩어리 모두
# 앞뒤 A가 바이트까지 같고 글자 색 1개(없음 18), A 바탕은 흰색. 결과 굵기·모양은 2010(Type 1 글꼴)과 같다.
_XOR_COLORS = 16                # 한 덩어리 글자 색 상한 — 넘으면(안티에일리어싱 등) 바꾸지 않는다


def _image_parts(page: bytes):
    """쪽의 그림 머리마다 dict(kind 'rgb'·'mask'·None, start(': ' 앞), data=(시작, 끝), end(';' 뒤), geo, op)."""
    for m in _headers(page):
        if page[m.start() - 2:m.start()] != b": ":
            continue
        z = page.find(b"~> Z", m.end())
        e = _END.match(page, z) if z >= 0 else None
        if not e:
            continue
        iw, ih, bpc, dw, dh, x, y = map(int, m.groups()[:7])
        u = dict(kind=None, start=m.start() - 2, end=e.end(), geo=(iw, ih, dw, dh, x, y), bpc=bpc, head=m.end())
        rm, ym = _RGB.match(page, m.end()), _MASK_OP.match(page, m.end())
        if rm and bpc == 24 and m.group(8).split() == [b"0", b"0", b"0"]:
            u.update(kind="rgb", data=(rm.end(), z))
        elif ym and bpc == 1:
            u.update(kind="mask", data=(ym.end(), z), op=(ym.start(), ym.end()))
        yield u


def _xors(page: bytes) -> list:
    """투명 비트맵 세 장(A · M · A): [dict(start, end, rgb, mask, rect=(x0, y0, x1, y1) 장치 좌표)]."""
    if b" 1 Y" not in page:
        return []
    out, run = [], []
    for u in _image_parts(page):
        run = (run + [u])[-3:]
        if len(run) < 3:
            continue
        a, m, b = run
        if (a["kind"], m["kind"], b["kind"]) != ("rgb", "mask", "rgb") or not a["geo"] == m["geo"] == b["geo"]:
            continue
        if page[a["end"]:m["start"]].strip() or page[m["end"]:b["start"]].strip():
            continue
        if page[a["data"][0]:a["data"][1]] != page[b["data"][0]:b["data"][1]]:
            continue
        iw, ih, dw, dh, x, y = a["geo"]
        out.append(dict(start=a["start"], end=b["end"], rgb=a, mask=m, rect=(x, y, x + dw, y + dh)))
        run = []
    return out


def _c1(v: int) -> bytes:
    return (b"%.4f" % (v / 255)).rstrip(b"0").rstrip(b".") or b"0"


def _xor_unit(page: bytes, g) -> list:
    """세 장 → 글자 색마다 imagemask 하나(칠할 곳이 없으면 아무것도)."""
    if _np is None:
        raise StitchError("numpy 없음")
    iw, ih = g["rgb"]["geo"][:2]
    row = (iw + 7) // 8
    bits = _np.frombuffer(_rl_decode(_a85_decode(page[slice(*g["mask"]["data"])]), row * ih), _np.uint8)
    paint = _np.unpackbits(bits.reshape(ih, row), axis=1)[:, :iw] == 0          # imagemask: 0 = 칠함
    if not paint.any():
        return []                                                               # 띄어쓰기 — 칠할 것 없음
    a = _np.frombuffer(_rl_decode(_a85_decode(page[slice(*g["rgb"]["data"])]), iw * 3 * ih), _np.uint8)
    px = a.reshape(-1, 3)[paint.ravel()]                                       # 칠할 화소의 색만
    if (px == px[0]).all():                                                     # 거의 늘 한 색
        colors = [int(px[0, 0]) << 16 | int(px[0, 1]) << 8 | int(px[0, 2])]
    else:
        rgb = a.reshape(ih, iw, 3).astype(_np.uint32)
        key = (rgb[:, :, 0] << 16) | (rgb[:, :, 1] << 8) | rgb[:, :, 2]
        colors = _np.unique(key[paint])
    if len(colors) > _XOR_COLORS:
        raise StitchError(f"글자 색이 너무 많음 ({len(colors)})")
    m = g["mask"]
    rgb3 = lambda c: b"%s %s %s" % (_c1(int(c) >> 16), _c1(int(c) >> 8 & 255), _c1(int(c) & 255))
    if len(colors) == 1:                                                        # 원래 마스크 그대로, 색만
        return [page[m["start"]:m["op"][0]], rgb3(colors[0]), b" 1 Y\r\n", page[m["op"][1]:m["end"]]]
    blob = []
    for c in colors:
        own = _np.where(paint & (key == c), 0, 1).astype(_np.uint8)
        data = zlib.compress(_np.packbits(own, axis=1).tobytes(), 6)
        blob += [page[m["start"]:m["head"]], _FLATE_SOURCE, rgb3(c), b" 1 Y\r\n", *_a85_parts(data), b" Z\r\n;\r\n"]
    return blob


def unxor(ps_path: str, out_ps: str, heartbeat=None) -> tuple:
    """1차 변환 **전에** PS의 투명 비트맵 글자를 모두 색 마스크로 바꿔 out_ps에 쓴다 → (바꾼 수, 못 바꾼 수).
    바꾼 것이 없으면 out_ps는 쓸모없다. 못 바꾼 덩어리는 그대로 두며 stitch(_xors)가 다시 시도해 알린다.
    왜 앞에서(2026-12-16, 국방기술품질원 보고서 4종 · 2022): 세 장 그대로의 PS는 24비트 1200 dpi 그림이
    덩어리마다 두 장이라 거대하다(원본 5 MB 문서 145쪽 → PS 900 MB, 1.2~1.9 GB) — Distiller 1차 변환만
    문서당 9분 넘게 걸렸다. 바꾼 PS는 174 MB, 바꾸는 데 42 s(22,898덩어리). 바꾸는 것은 원래 뜻 그대로의
    번역(PS 안에서 닫힌 : … ; 단위를 바꿈)이라 1차 PDF와 대조하지 않는다 — Distiller가 이 PS를 거부하면
    hwp_topdf가 원래 PS로 변환한다."""
    beat = heartbeat or (lambda: None)
    done = left = 0
    with open(out_ps, "wb") as out:
        for k, seg in enumerate(_segments(ps_path)):
            beat()
            units = _xors(seg) if k else []
            if not units:
                out.write(seg)
                continue
            pos, view = 0, memoryview(seg)
            for n, g in enumerate(units):
                if n % 200 == 199:
                    beat()
                try:
                    blob = _xor_unit(seg, g)
                except Exception:
                    left += 1
                    continue
                out.write(view[pos:g["start"]])
                for b in blob:
                    out.write(b)
                pos = g["end"]
                done += 1
            out.write(view[pos:])
            view.release()
    return done, left


# ─────────────────────────────────────────
# 투명도 — GDI+의 바둑판 무늬 · 흰 바탕에 섞인 그러데이션
# ─────────────────────────────────────────

# 한글에서 투명도를 준 채우기(개체 속성 › 채우기 › 투명도)는 GDI+가 그리는데, PostScript에는 투명이 없어
# GDI+는 그 영역에 16×16 1비트 무늬(투명도 50%면 한 칸 걸러 한 칸, 켜진 칸 비율 = 1 − 투명도)를 64 장치
# 단위마다 찍는다(`ds imagemask` 반복). Distiller는 이것을 300 dpi 1비트 마스크 그림으로 만들어 PDF를 확대하면
# 바둑판으로 보인다(사용자 신고: 투명도테스트.hwp — 2010·2007·2022가 바이트까지 같다: Windows의 GDI+ → PS
# 드라이버 경로라 한글 버전과 무관). 2026-12-16 실측: 투명도 10·25·30·50·70·75·90% → 켜진 칸 230·192·179·
# 128·77·64·26 / 256, 100%는 아무것도 찍지 않음. 무늬 반복을 같은 영역을 한 번 칠하는 진짜 투명(불투명도 =
# 켜진 칸 비율, `/SetTransparency` pdfmark)으로 바꾼다 — 잘라내기(개체 모양)·색은 GDI+가 앞에서 정한 그대로.
# Distiller는 joboptions의 AllowTransparency가 true일 때만 이 pdfmark를 받는다(false면 작업을 멈춘다 —
# PS 안의 setdistillerparams로는 켜지지 않음, 실측): 이것을 바꾼 PS는 그 값만 true로 바꾼 사본으로 변환한다
# (hwp_topdf.transparency_settings).
_DITHER_KEY = b" ds imagemask grestore"
_DITHER = re.compile(rb"/ds\r?\n<([0-9A-Fa-f\s]+)>\r?\n def\r?\n(-?\d+) (-?\d+) translate\r?\n"
                     rb"(0 (\d+) (\d+) \{ 0 (\d+) (\d+) \{ 1 index\r?\n"
                     rb"gsave translate (\d+) (\d+) scale (\d+) (\d+) (true|false) \[(\d+) 0 0 -(\d+) 0 (\d+)\]"
                     rb" ds imagemask grestore\r?\n\} for pop\} for)\r?\n")
ALPHA_TOL = 0.02                # 확인: PDF에서 읽은 채우기 불투명도와 무늬 비율의 차 상한


def _dither(m):
    """무늬 반복 하나 → dict(start, end, cover, rect 장치 좌표, blob) — 형식이 다르면 None."""
    ystep, ymax, xstep, xmax, sx, sy, w, h = map(int, m.group(5, 6, 7, 8, 9, 10, 11, 12))
    mw, mh, mh2 = map(int, m.group(14, 15, 16))
    if not (ystep == xstep == sx == sy > 0 and w == mw > 0 and h == mh == mh2 > 0):
        return None                                 # 칸 사이가 비거나 겹치는 무늬 — 건드리지 않음
    data = bytes.fromhex(re.sub(rb"\s", b"", m.group(1)).decode("ascii"))
    row = (w + 7) // 8
    if len(data) != row * h:
        return None
    on = sum(bin(int.from_bytes(data[r * row:(r + 1) * row], "big") >> (row * 8 - w)).count("1") for r in range(h))
    cover = on / (w * h) if m.group(13) == b"true" else 1 - on / (w * h)
    if not 0 < cover < 1:
        return None
    s = sx
    tx, ty = int(m.group(2)), int(m.group(3))
    W, H = (xmax // s + 1) * s, (ymax // s + 1) * s  # 반복이 덮는 넓이(잘라내기가 개체 모양으로 줄임)
    a = b"%.4f" % cover
    blob = (b"[/ca %s /CA %s /SetTransparency pdfmark\r\n"
            b"0 0 moveto %d 0 lineto %d %d lineto 0 %d lineto closepath fill\r\n"
            b"[/ca 1 /CA 1 /SetTransparency pdfmark" % (a, a, W, W, H, H))
    return dict(start=m.start(4), end=m.end(4), cover=cover, rect=(tx, ty, tx + W, ty + H), blob=blob)


def _dithers(page: bytes) -> list:
    """쪽 안의 투명 채우기 무늬 반복들(_dither)."""
    out = []
    j = page.find(_DITHER_KEY)
    while j >= 0:
        k = page.rfind(b"/ds", max(0, j - 4096), j)
        m = _DITHER.match(page, k) if k >= 0 else None
        if m and m.start(4) < j < m.end(4):
            d = _dither(m)
            if d:
                out.append(d)
            j = page.find(_DITHER_KEY, m.end())
        else:
            j = page.find(_DITHER_KEY, j + 1)
    return out


# 투명도를 준 그러데이션 채우기는 다르다(사용자 신고: 투명도테스트.hwp에 그러데이션 투명도 50% 추가, 2026-12-16
# 실측 — 2010·2007·2022 같음): 한글이 직접 그러데이션을 **흰 바탕에 섞은** 그림을 만들어 장치 한 줄(1200 dpi)
# 마다 1행짜리 24비트 그림으로 보낸다(8189×1 그림 2994장). 불투명한 그림이라 PDF에서 그 아래의 글·표·그래프가
# 모두 가려진다(화면에서는 비쳐 보임). 화소 = (G × A + 255 × (255 − A)) / 255, A = 255 − 문서의 투명도 바이트
# (실측: c23e9a를 투명도 127로 → e09ecc, 세 성분 모두 반올림까지 맞음). 투명도 값은 PS에 없으므로 문서에서
# 읽고(doc_gradients — HWP 그리기 개체 레코드 · HWPX gradation alpha), 줄 묶음의 흰색을 덜어 낸 원래 색(G)의
# 그림 한 장을 불투명도 A/255로 그린다(줄이 모두 같으면 1행 그림을 늘려서). 문서에 투명 그러데이션의 투명도가
# 한 가지면 그 값, 여럿이면 색이 맞는 것(맞는 값이 하나일 때만).
VEIL_MIN = 16                   # 이만큼 이어진 1행 그림부터 본다
VEIL_TOL = 6                    # 투명도 고르기: 덜어 낸 색과 문서 그러데이션 색의 차 상한(0~255)


def _hwp_gradient(p: bytes):
    """HWP 그리기 개체 요소(HWPTAG_SHAPE_COMPONENT) → 투명도 있는 그러데이션이면 (A, [(r, g, b)…]).
    개체 요소 속성(컨트롤 ID — 맨 위 개체는 두 번, 위치·크기·회전, 변환 행렬 1 + 2×개수) 뒤 선 정보 13바이트,
    그 뒤 채우기 정보: 유형(4) = 4(그러데이션)만 — 모양(1) 각도·중심 x·y·번짐 정도·색 수(각 4), 색이 셋 이상이면
    위치(4×수), 색(RGB0 4×수), 추가 속성 길이(4)와 내용, 투명도(1). (2026-12-16, 한글 2010이 저장한 파일로 확인)"""
    k = 8 if p[0:4] == p[4:8] else 4
    if len(p) < k + 44:
        return None
    cnt = struct.unpack_from("<H", p, k + 42)[0]
    q = k + 44 + 48 + 96 * cnt + 13
    if cnt > 8 or len(p) < q + 25 or struct.unpack_from("<I", p, q)[0] != 4:
        return None
    n = struct.unpack_from("<i", p, q + 21)[0]
    q += 25
    if not 2 <= n <= 64:
        return None
    if n > 2:
        q += 4 * n
    if len(p) < q + 4 * n + 4:
        return None
    cols = [tuple(p[q + 4 * j:q + 4 * j + 3]) for j in range(n)]
    q += 4 * n
    extra = struct.unpack_from("<I", p, q)[0]
    q += 4 + extra
    if extra > 64 or len(p) <= q or not 0 < p[q] < 255:
        return None
    return 255 - p[q], cols


def doc_gradients(path: str) -> list:
    """문서(HWP·HWPX)의 투명도를 준 그러데이션 채우기들: [(불투명도 A 1~254, [(r, g, b)…])].
    읽지 못하면(암호·배포용 문서 등) 빈 목록 — 그러면 줄 묶음은 건드리지 않는다."""
    import zipfile
    out = []
    if zipfile.is_zipfile(path):                        # 내용으로 — 이름만 .hwp인 HWPX도(2010은 연다)
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if not re.match(r"(?i)contents/section\d+\.xml$", n):
                    continue
                text = z.read(n).decode("utf-8", "replace")
                for m in re.finditer(r"<(?:\w+:)?gradation\b([^>]*)>(.*?)</(?:\w+:)?gradation>", text, re.S):
                    a = re.search(r'\balpha="(\d+)"', m.group(1))
                    cols = [tuple(bytes.fromhex(v)) for v in
                            re.findall(r'<(?:\w+:)?color\b[^>]*\bvalue="#([0-9A-Fa-f]{6})"', m.group(2))]
                    if a and 0 < int(a.group(1)) < 255 and len(cols) >= 2:
                        out.append((255 - int(a.group(1)), cols))
        return out
    import olefile
    ole = olefile.OleFileIO(path)
    try:
        props = struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)[0]
        if props & 0x2:                                 # 암호
            return out
        names = sorted((e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText" and e[1].startswith("Section")),
                       key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
        for e in names:
            data = ole.openstream(e).read()
            if props & 0x1:
                data = zlib.decompress(data, -15)
            pos = 0
            while pos + 4 <= len(data):
                h = struct.unpack_from("<I", data, pos)[0]
                tag, size, pos = h & 0x3FF, h >> 20, pos + 4
                if size == 0xFFF:
                    size, pos = struct.unpack_from("<I", data, pos)[0], pos + 4
                if tag == 76:                           # HWPTAG_SHAPE_COMPONENT
                    g = _hwp_gradient(data[pos:pos + size])
                    if g:
                        out.append(g)
                pos += size
    finally:
        ole.close()
    return out


def _row_runs(page: bytes) -> list:
    """1행 그림이 위에서 아래로 빈틈없이 이어진 묶음들(VEIL_MIN장 이상, 사이에 다른 것 없음): [[unit…]…].
    줄마다 x·폭은 달라도 되지만 줄 높이(dh)·배율(dw = 배율 × iw, 정수)이 같고 x가 같은 화소 격자 위여야 한다
    (합친 그림 한 장에 줄을 그대로 옮겨 놓을 수 있게). 폭이 모두 같으면 투명 그러데이션 후보(_rows),
    폭이 달라지면 모양 있는 그림(_shapes)."""
    out, cur = [], []

    def close():
        if len(cur) >= VEIL_MIN:
            out.append(list(cur))

    for u in _units(page):
        s = u["dw"] // u["iw"]
        if u["ih"] == 1 and u["kind"] in ("rgb", "lut") and "wrap" not in u and u["dw"] == s * u["iw"]:
            if cur:
                p, q = cur[-1], cur[0]
                if (u["dh"], s) == (q["dh"], q["dw"] // q["iw"]) and u["y"] == p["y"] + p["dh"] \
                        and (u["x"] - q["x"]) % s == 0 and not page[p["end"]:u["start"]].strip():
                    cur.append(u)
                    continue
                close()
            cur = [u]
        else:
            close()
            cur = []
    close()
    return out


def _rows(runs) -> list:
    """투명 그러데이션 후보: 장치 한 줄씩(1:1 크기), x·폭이 모두 같은 줄 묶음."""
    return [r for r in runs if r[0]["dh"] == 1 and r[0]["dw"] == r[0]["iw"]
            and all((u["x"], u["iw"]) == (r[0]["x"], r[0]["iw"]) for u in r)]


def _row_rgb(page: bytes, u):
    """1행 그림 → numpy uint8 (폭×3)."""
    p = _decode(page, u)
    if p[0] == "rgb":
        return _np.frombuffer(p[1].tobytes(), _np.uint8)
    pal = _np.array(p[2] + [(0, 0, 0)] * (256 - len(p[2])), _np.uint8)
    return pal[_np.frombuffer(p[1], _np.uint8)].reshape(-1)


def _unblend(px, A: int):
    """흰 바탕에 섞인 색 → 원래 색: G = 255 × (P − (255 − A)) / A."""
    g = (px.astype(_np.int32) - (255 - A)) * 255 / A
    return _np.clip(_np.rint(g), 0, 255).astype(_np.uint8)


def _veil_opacity(page: bytes, run, cands):
    """줄 묶음의 불투명도 A — 문서의 투명 그러데이션 중에서(없거나 가릴 수 없으면 None)."""
    values = sorted({A for A, _ in cands})
    if len(values) <= 1:
        return values[0] if values else None
    H = len(run)
    sample = _np.concatenate([_row_rgb(page, run[j]) for j in sorted({0, H // 4, H // 2, 3 * H // 4, H - 1})])
    sample = _np.unique(sample.reshape(-1, 3), axis=0)
    ok = set()
    for A, cols in cands:
        un = _unblend(sample, A).astype(_np.int32)
        if all(int(_np.abs(un - _np.array(c)).max(axis=1).min()) <= VEIL_TOL for c in cols):
            ok.add(A)
    return ok.pop() if len(ok) == 1 else None


def _veil_unit(page: bytes, run, A: int) -> list:
    """줄 묶음을 바꿀 PS 조각들: 원래 색 그림 한 장을 불투명도 A/255로(줄이 모두 같으면 1행을 늘려서)."""
    if _np is None:
        raise StitchError("numpy 없음")
    u0, H = run[0], len(run)
    key = lambda u: (u["kind"], tuple(u.get("pal") or ()), page[u["data"][0]:u["data"][1]])
    first = key(u0)
    same = all(key(u) == first for u in run[1:])
    z, packed = zlib.compressobj(1), []
    for u in (run[:1] if same else run):
        packed.append(z.compress(_unblend(_row_rgb(page, u), A).tobytes()))
    packed.append(z.flush())
    a = b"%.4f" % (A / 255)
    head = (b"[/ca %s /CA %s /SetTransparency pdfmark\r\n"
            b": %d %d 24 0 %d %d %d %d F F 3 [ 0 0 0 ] F \r\nX\r\n%sdoNimage\r\n"
            % (a, a, u0["iw"], 1 if same else H, u0["iw"], H, u0["x"], u0["y"], _FLATE_SOURCE))
    return [head, *_a85_parts(b"".join(packed)), b" Z\r\n;\r\n[/ca 1 /CA 1 /SetTransparency pdfmark"]


# ─────────────────────────────────────────
# 모양 있는 그림 — 그림자 · 옅은 테두리 (2026-12-16)
# ─────────────────────────────────────────
# 그림에 그림자·옅은 테두리(개체 속성 › 그림자 / 옅은 테두리)를 주면 한글은 그 효과를 흰 바탕에 섞은 그림을
# 600 dpi 한 줄(장치 2단위)마다 1행짜리 24비트 그림으로 보내고, 줄마다 칠할 곳만큼만 보낸다 — 둥근 모서리·
# 흐린 가장자리를 따라 줄의 x·폭이 달라진다(사용자 시험: 투명도테스트.hwp — 그림자 50%·흐리게 6pt, 옅은
# 테두리 30pt). Distiller는 폭이 같은 이웃 줄끼리만 다시 붙여, PDF에서 그림 하나가 폭이 다른 가로 조각
# 수십~수백 개가 된다(2010: 그림자 36, 옅은 테두리 57 / 2022: 그림자 79, 그림 본체도 1줄씩 3, 옅은 테두리 176.
# 2007은 이 효과를 그리지 않는다). 조각 사이마다 가장자리를 부드럽게 그리는 뷰어에서 옅은 가로줄이 생긴다
# (그림자 아래 띠에서 측정됨). 줄 묶음을 그림 한 장(가장 넓은 폭, 줄마다 비는 양옆은 그 줄 끝 화소로 채움)으로
# 바꾸고, 줄들이 칠하던 모양 그대로의 잘라내기(계단 모양 경로)로 감싼다 — 보이는 곳·화소는 1차와 같다.
SHAPE_TOL = 0.5                 # 장치 단위 — 1차 PDF 조각과 줄 묶음 위치를 맞출 때의 여유(실측 오차 0.005)


def _shapes(runs) -> list:
    """모양 있는 그림 후보: 줄 묶음 중 x·폭이 줄마다 달라지는 것."""
    return [r for r in runs if len({(u["x"], u["iw"]) for u in r}) > 1]


def _subruns(run) -> list:
    """x·폭이 같은 이웃 줄끼리 — Distiller가 1차 PDF에서 그림 한 조각으로 붙이는 단위."""
    out = [[run[0]]]
    for u in run[1:]:
        if (u["x"], u["iw"]) == (out[-1][0]["x"], out[-1][0]["iw"]):
            out[-1].append(u)
        else:
            out.append([u])
    return out


def _shape_rect(run) -> tuple:
    return (min(u["x"] for u in run), run[0]["y"], max(u["x"] + u["dw"] for u in run), run[-1]["y"] + run[-1]["dh"])


def _shape_parts(images, run, M) -> list:
    """1차 PDF에서 줄 묶음의 조각들 — x·폭이 같은 줄마다 그림 한 장이 정확히 그 자리에 있어야 한다(아니면 [])."""
    tol = SHAPE_TOL * math.hypot(M[0], M[1])
    parts = []
    for s in _subruns(run):
        box = _dev_box((s[0]["x"], s[0]["y"], s[0]["x"] + s[0]["dw"], s[-1]["y"] + s[-1]["dh"]), M)
        hit = [img for img in images if all(abs(img[k] - box[k]) <= tol for k in range(4))]
        if len(hit) != 1 or hit[0] in parts:
            return []
        parts.append(hit[0])
    return parts if len(parts) >= 2 else []


def _shape_px(img, t) -> bool:
    """합친 그림의 화소 수가 조각들과 같은 해상도인가 — 다운샘플한 설정이면 조각마다의 비율로(±1%·2화소)."""
    parts, sub = t["parts"], t["sub"]
    sx = max(p[4] / iw for p, (iw, _) in zip(parts, sub))
    sy = sum(p[5] for p in parts) / sum(n for _, n in sub)
    return all(abs(got - want) <= max(2, 0.01 * want) for got, want in ((img[4], t["width"] * sx), (img[5], t["height"] * sy)))


def _shape_unit(page: bytes, run, jpeg: bool = True) -> tuple:
    """줄 묶음을 바꿀 ([PS 조각들], JPEG로 저장할 그림인가): 계단 모양 잘라내기 + 24비트 그림 한 장."""
    if _np is None:
        raise StitchError("numpy 없음")
    from PIL import Image
    s, dh = run[0]["dw"] // run[0]["iw"], run[0]["dh"]
    x0, y0, x1, y1 = _shape_rect(run)
    W, H = (x1 - x0) // s, len(run)
    z, packed, sample = zlib.compressobj(1), [], []
    line = _np.empty((W, 3), _np.uint8)
    for k, u in enumerate(run):
        px = _row_rgb(page, u).reshape(-1, 3)
        a = (u["x"] - x0) // s
        line[:a] = px[0]
        line[a:a + u["iw"]] = px
        line[a + u["iw"]:] = px[-1]
        packed.append(z.compress(line.tobytes()))
        if k % _SAMPLE_EVERY < _SAMPLE_ROWS:
            sample.append(line.copy())
    packed.append(z.flush())
    to_jpeg = jpeg and _jpeg_pays([Image.fromarray(_np.stack(sample))])
    del sample
    pts = []
    subs = _subruns(run)
    for sr in subs:                                      # 오른쪽 변을 위에서 아래로
        top, bottom = sr[0]["y"], sr[-1]["y"] + sr[-1]["dh"]
        pts += [(sr[0]["x"] + sr[0]["dw"], top), (sr[0]["x"] + sr[0]["dw"], bottom)]
    for sr in reversed(subs):                            # 왼쪽 변을 아래에서 위로
        top, bottom = sr[0]["y"], sr[-1]["y"] + sr[-1]["dh"]
        pts += [(sr[0]["x"], bottom), (sr[0]["x"], top)]
    path = [b"%d %d moveto" % pts[0]] + [b"%d %d lineto" % p for p in pts[1:]]
    clip = b": newpath\r\n" + b"\r\n".join(b" ".join(path[i:i + 6]) for i in range(0, len(path), 6)) \
        + b"\r\nclosepath clip newpath\r\n"
    head = (b": %d %d 24 0 %d %d %d %d F F 3 [ 0 0 0 ] F \r\nX\r\n%sdoNimage\r\n"
            % (W, H, x1 - x0, H * dh, x0, y0, _FLATE_SOURCE))
    blob = [clip, head, *_a85_parts(b"".join(packed)), b" Z\r\n;\r\n;"]
    if to_jpeg:
        blob = [_JPEG_ON, *blob, _JPEG_OFF]
    return blob, to_jpeg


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

    def _image(self, o) -> tuple:
        L, B, R, T = o.get_bounds()
        w, h = o.get_px_size()
        try:
            md = o.get_metadata()
            stencil = md.bits_per_pixel == 1 and md.colorspace == self._c.FPDF_COLORSPACE_UNKNOWN
        except Exception:
            stencil = False
        return (round(L, 2), round(B, 2), round(R, 2), round(T, 2), int(w), int(h), stencil)

    def images(self, i: int) -> list:
        """i쪽 그림들: (왼, 아래, 오른, 위 — PDF 기본 좌표 pt, 폭 px, 높이 px, 1비트 마스크인가).
        1비트 마스크(색 공간 없음) = imagemask — 두 색 띠, GDI+ 투명 무늬(_dithers)."""
        if i not in self.cache:
            page = self.doc[i]
            try:
                self.cache[i] = sorted(self._image(o) for o in
                                       page.get_objects(filter=[self._c.FPDF_PAGEOBJ_IMAGE], max_depth=15))
            finally:
                page.close()
        return self.cache[i]

    def maybe(self, i: int) -> bool:
        """PS에서 살필 쪽인가: 맞닿은 그림 쌍(_touching), 1비트 마스크(투명 무늬), 그러데이션 띠 경로(_band_paths).
        쪽을 한 번만 읽는다 — 시간 대부분이 쪽 읽기다(2026-12-16, 852쪽 · 경로 65만 개인 181 MB PDF: 읽기만
        11 s, 그림·경로를 따로 읽던 때 35 s). 그림 목록은 images()에 남긴다."""
        image = self._c.FPDF_PAGEOBJ_IMAGE
        page = self.doc[i]
        try:
            items, paths = [], []
            for o in page.get_objects(filter=[image, self._c.FPDF_PAGEOBJ_PATH], max_depth=15):
                if o.type == image:
                    items.append(self._image(o))
                else:
                    paths.append(o.get_bounds())
            imgs = self.cache[i] = sorted(items)
        finally:
            page.close()
        return _touching(imgs) or any(t[6] for t in imgs) or _band_paths(paths) or _ring_paths(paths) or _hair_paths(paths)

    def see_through(self, i: int) -> list:
        """i쪽 투명하게 그린 그림들의 테두리 상자 (왼, 아래, 오른, 위) — 투명 그러데이션 확인용."""
        page = self.doc[i]
        try:
            return [o.get_bounds() for o in page.get_objects(filter=[self._c.FPDF_PAGEOBJ_IMAGE], max_depth=15)
                    if self._c.FPDFPageObj_HasTransparency(o.raw)]
        finally:
            page.close()

    def paths(self, i: int) -> list:
        """i쪽 경로들의 상자 (왼, 아래, 오른, 위) — 줄로 그린 글자 확인용(캐시하지 않음)."""
        page = self.doc[i]
        try:
            return [o.get_bounds() for o in page.get_objects(filter=[self._c.FPDF_PAGEOBJ_PATH], max_depth=15)]
        finally:
            page.close()

    def fills(self, i: int) -> list:
        """i쪽 반투명하게 칠한 경로들: (왼, 아래, 오른, 위, 불투명도 0~1) — 투명도 확인용(캐시하지 않음)."""
        import ctypes
        page = self.doc[i]
        try:
            out = []
            r, g, b, a = (ctypes.c_uint() for _ in range(4))
            for o in page.get_objects(filter=[self._c.FPDF_PAGEOBJ_PATH], max_depth=15):
                if self._c.FPDFPageObj_GetFillColor(o.raw, r, g, b, a) and a.value < 255:
                    L, B, R, T = o.get_bounds()
                    out.append((L, B, R, T, a.value / 255))
            return out
        finally:
            page.close()

    def close(self):
        try:
            self.doc.close()
        except Exception:
            pass


# ─────────────────────────────────────────
# 바깥에서 쓰는 것
# ─────────────────────────────────────────

def stitch(ps_path: str, pdf_path: str, out_ps: str, heartbeat=None, progress=None, jpeg: bool = True,
           skip=(), failed=None, alpha: str = "", veils=()) -> list:
    """1차 PDF(pdf_path)에서 조각난 띠 묶음만 합친 PS를 out_ps에 쓴다.
    progress(단계, 한 것, 전체[, 그림, 그림 전체]): "scan" = 살펴본 쪽 / 쪽 수, "merge" = 고친 것 / 고칠 것
    (찢어진 그림 + 그러데이션 + 투명) — merge는 그중 찢어진 그림(조각난 도형 포함)만 따로 센 합친 것·전체도 넘긴다
    (합치다 실패한 그림은 합친 수에 넣지 않는다)
    (화면은 '합친 그림 / 찢어진 그림'을 보여 준다 — 그러데이션까지 '그림'으로 세면 로그의 '찢어진 그림 5개'와
    어긋났다, 사용자 의견 2026-12-16).
    skip: 합치지 않을 묶음의 key((쪽, PS 위치) — 앞선 시도에서 확인에 실패한 것).
    failed: 주면 합치다 오류가 난 묶음을 {key, page, reason, alpha?, glyph?}으로 담고 그 묶음만 건너뛴다(없으면 오류를 올림).
    alpha: 비어 있지 않으면 투명(_dithers, _rows)을 바꾸지 않는다 — 찾은 것은 이 이유로 failed에 담는다
    (PDF 설정이 투명을 받지 않을 때).
    veils: 문서의 투명 그러데이션 [(A, 색들)](doc_gradients) — 없으면 1행 그림 묶음(_rows)은 보지 않는다.
    반환: 합친 묶음 [{key, page(0부터), rect, strips, pieces, parts, box, width, height, jpeg, grad?, alpha?}]
    — grad=True는 그림이 아니라 그러데이션 띠 묶음(_grads)을 그림 한 장으로 바꾼 것(parts 없음)
    — alpha=True는 투명 채우기의 바둑판 무늬를 진짜 투명으로 바꾼 것(cover = 불투명도, parts 없음)
    — veil=True(alpha도 True)는 흰 바탕에 섞인 투명 그러데이션 줄 묶음을 투명한 그림 한 장으로 바꾼 것
    — stroke=True는 2022가 줄로 그린 글자 묶음(_strokes)을 채운 경로 하나로, xor=True는 2022가 투명 비트맵 세 장으로
      그린 글자 덩어리(_xors)를 색 마스크로 바꾼 것(parts 없음)
    — shape=True는 그림자·옅은 테두리처럼 줄마다 폭이 다른 1행 그림 묶음(_shapes)을 잘라내기 + 그림 한 장으로
      바꾼 것(parts = 폭이 다른 조각들, sub = 조각마다 (PS 폭, 줄 수))
    — 비었으면 out_ps는 쓰였더라도 쓸모없다."""
    beat = heartbeat or (lambda: None)
    step = progress or (lambda *a: None)
    pdf = _Pdf(pdf_path)
    try:
        M, torn = None, {}
        pages = len(pdf)
        # PS는 크다(2007의 130쪽 문서 5.2 GB — 읽기만 22 s). 1차 PDF에 맞닿은 그림 쌍·띠 경로·1비트 마스크
        # (투명 무늬)가 있는 쪽만 살피고, 한 쪽도 없으면 PS는 읽지 않는다(고칠 것이 없는 대부분의 문서).
        maybe = set()
        for i in range(pages):
            beat()
            if pdf.maybe(i):
                maybe.add(i)
        if not maybe:
            step("scan", pages, pages)
            return []
        last = max(maybe)
        for k, seg in enumerate(_segments(ps_path)):
            beat()
            if k == 0:
                M = _mysetup(seg)
                if M is None:
                    return []
                continue
            i = k - 1
            if i >= pages or i > last:
                break
            step("scan", i + 1, last + 1)
            if i not in maybe:
                continue
            for g in _grads(seg):
                if (i, g["start"]) not in skip:
                    torn.setdefault(i, []).append(dict(key=(i, g["start"]), page=i, start=g["start"], grad=True,
                                                       rect=g["rect"], strips=len(g["bands"]), pieces=0, parts=[],
                                                       box=_grad_box(g, M), width=0, height=0))
            for g in _rings(seg):
                if (i, g["start"]) not in skip:
                    torn.setdefault(i, []).append(dict(key=(i, g["start"]), page=i, start=g["start"], grad=True,
                                                       ring=True, rect=g["rect"], strips=len(g["fills"]), pieces=0,
                                                       parts=[], box=_dev_box(g["rect"], M), width=g["size"][0],
                                                       height=g["size"][1]))
            for g in _strokes(seg):
                if (i, g["start"]) not in skip:
                    torn.setdefault(i, []).append(dict(key=(i, g["start"]), page=i, start=g["start"], stroke=True,
                                                       rect=g["rect"], strips=len(g["lines"]), pieces=0, parts=[],
                                                       box=_dev_box(g["rect"], M), width=0, height=0))
            for g in _xors(seg):
                if (i, g["start"]) not in skip:
                    torn.setdefault(i, []).append(dict(key=(i, g["start"]), page=i, start=g["start"], xor=True,
                                                       rect=g["rect"], strips=3, pieces=0, parts=[],
                                                       box=_dev_box(g["rect"], M), width=0, height=0))
            for g in _groups(seg):
                rect = _rect(g, M)
                parts = _pieces(pdf.images(i), rect, M)
                if parts and (i, g[0]["start"]) not in skip:
                    torn.setdefault(i, []).append(dict(key=(i, g[0]["start"]), page=i, start=g[0]["start"],
                                                       rect=rect, strips=len(g),
                                                       pieces=len(parts), parts=parts, box=_box(parts),
                                                       width=g[0]["iw"], height=sum(u["ih"] for u in g)))
            for d in _dithers(seg):
                key = (i, d["start"])
                if key in skip:
                    continue
                if alpha:
                    if failed is not None:
                        failed.append(dict(key=key, page=i, reason=alpha, alpha=True))
                    continue
                torn.setdefault(i, []).append(dict(key=key, page=i, start=d["start"], alpha=True, cover=d["cover"],
                                                   rect=d["rect"], strips=0, pieces=0, parts=[],
                                                   box=_dev_box(d["rect"], M), width=0, height=0))
            runs = _row_runs(seg)
            for run in _shapes(runs):
                key = (i, run[0]["start"])
                parts = _shape_parts(pdf.images(i), run, M)
                if parts and key not in skip:
                    rect = _shape_rect(run)
                    torn.setdefault(i, []).append(dict(key=key, page=i, start=run[0]["start"], shape=True, rect=rect,
                                                       strips=len(run), pieces=len(parts), parts=parts,
                                                       sub=[(s[0]["iw"], len(s)) for s in _subruns(run)],
                                                       box=_box(parts), width=(rect[2] - rect[0]) // (
                                                           run[0]["dw"] // run[0]["iw"]), height=len(run)))
            for run in (_rows(runs) if veils else ()):
                u0, key = run[0], (i, run[0]["start"])
                if key in skip:
                    continue
                A = None if alpha else _veil_opacity(seg, run, veils)
                if A is None:
                    if failed is not None:
                        failed.append(dict(key=key, page=i, reason=alpha or "투명도를 문서에서 가려낼 수 없음", alpha=True))
                    continue
                rect = (u0["x"], u0["y"], u0["x"] + u0["iw"], u0["y"] + len(run))
                torn.setdefault(i, []).append(dict(key=key, page=i, start=u0["start"], alpha=True, veil=True,
                                                   opacity=A, cover=A / 255, rect=rect, strips=len(run), pieces=0,
                                                   parts=[], box=_dev_box(rect, M), width=u0["iw"], height=len(run)))
        if not torn:
            return []
        merged, done, pics = [], 0, 0
        total = sum(len(v) for v in torn.values())
        # 찢어진 그림 = 그러데이션·투명·줄 글자가 아닌 것(_groups · _shapes)
        pics_total = sum(1 for v in torn.values() for t in v
                         if not t.get("grad") and not t.get("alpha") and not t.get("stroke") and not t.get("xor"))
        step("merge", 0, total, 0, pics_total)
        with open(out_ps, "wb") as out:
            for k, seg in enumerate(_segments(ps_path)):
                beat()
                i = k - 1
                if i not in torn:
                    out.write(seg)
                    continue
                want = {t["start"]: t for t in torn[i]}
                edits = []
                for g in _rings(seg):
                    t = want.get(g["start"])
                    if t is not None and t.get("ring"):
                        try:
                            edits.append([g["start"], g["keep"], _ring_unit(g)])   # 마지막 겹은 그대로 둔다
                        except Exception as e:
                            if failed is None:
                                raise
                            failed.append(dict(key=t["key"], page=i, reason=f"{type(e).__name__}: {e}"))
                            done += 1
                            continue
                        t["jpeg"] = False
                        merged.append(t)
                        done += 1
                        beat()
                        step("merge", done, total, pics, pics_total)
                for g in _strokes(seg):
                    t = want.get(g["start"])
                    if t is not None and t.get("stroke"):
                        edits.append([g["start"], g["end"], _stroke_unit(g)])
                        t["jpeg"] = False
                        merged.append(t)
                        done += 1
                        step("merge", done, total, pics, pics_total)
                for g in _xors(seg):
                    t = want.get(g["start"])
                    if t is not None and t.get("xor"):
                        try:
                            blob = _xor_unit(seg, g)
                        except Exception as e:              # 이것만 건너뛴다 — 흰 네모인 채로(1차 그대로)
                            if failed is None:
                                raise
                            failed.append(dict(key=t["key"], page=i, reason=f"{type(e).__name__}: {e}", glyph=True))
                            done += 1
                            continue
                        edits.append([g["start"], g["end"], blob])
                        t["jpeg"] = False
                        merged.append(t)
                        done += 1
                        step("merge", done, total, pics, pics_total)
                for g in _grads(seg):
                    t = want.get(g["start"])
                    if t is not None and t.get("grad") and not t.get("ring"):
                        try:
                            edits.append([g["start"], g["keep"], _grad_unit(g)])   # 마지막 띠는 그대로 둔다
                        except Exception as e:
                            if failed is None:
                                raise
                            failed.append(dict(key=t["key"], page=i, reason=f"{type(e).__name__}: {e}"))
                            done += 1
                            continue
                        t["jpeg"] = False
                        merged.append(t)
                        done += 1
                        step("merge", done, total, pics, pics_total)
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
                        pics += 1
                        beat()
                        step("merge", done, total, pics, pics_total)
                for d in _dithers(seg):
                    t = want.get(d["start"])
                    if t is not None and t.get("alpha") and not t.get("veil"):
                        edits.append([d["start"], d["end"], [d["blob"]]])
                        t["jpeg"] = False
                        merged.append(t)
                        done += 1
                        step("merge", done, total, pics, pics_total)
                runs = _row_runs(seg)
                for run in _shapes(runs):
                    t = want.get(run[0]["start"])
                    if t is not None and t.get("shape"):
                        try:
                            blob, t["jpeg"] = _shape_unit(seg, run, jpeg)
                        except Exception as e:              # 이 그림만 건너뛴다 — 조각난 채로(1차 그대로)
                            if failed is None:
                                raise
                            failed.append(dict(key=t["key"], page=i, reason=f"{type(e).__name__}: {e}"))
                            done += 1
                            continue
                        edits.append([run[0]["start"], run[-1]["end"], blob])
                        merged.append(t)
                        done += 1
                        pics += 1
                        beat()
                        step("merge", done, total, pics, pics_total)
                for run in (_rows(runs) if veils else ()):
                    t = want.get(run[0]["start"])
                    if t is not None and t.get("veil"):
                        try:
                            blob = _veil_unit(seg, run, t["opacity"])
                        except Exception as e:              # 이것만 건너뛴다 — 가려진 채로(1차 그대로)
                            if failed is None:
                                raise
                            failed.append(dict(key=t["key"], page=i, reason=f"{type(e).__name__}: {e}", alpha=True))
                            done += 1
                            continue
                        edits.append([run[0]["start"], run[-1]["end"], blob])
                        t["jpeg"] = False
                        merged.append(t)
                        done += 1
                        beat()
                        step("merge", done, total, pics, pics_total)
                pos = 0
                view = memoryview(seg)                     # 쪽이 수백 MB일 수 있다 — 잘라 복사하지 않고 쓴다
                for s, e, blob in sorted(edits, key=lambda t: t[0]):
                    out.write(view[pos:s])
                    for b in blob:
                        out.write(b)
                    pos = e
                out.write(view[pos:])
                view.release()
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
    그림 모두), 문서 전체 문제(쪽 수가 바뀜, 합친 그림이 없는 쪽이 바뀜)면 1차 PDF를 쓴다.
    투명(alpha)은 그 자리에 무늬 비율만큼 반투명한 채우기가 있어야 하고(Distiller가 pdfmark를 무시하고
    불투명하게 칠하면 글자를 가린다), 1차에서 그 안에 있던 1비트 마스크(무늬)는 사라져도 된다."""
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
                if t.get("alpha") or t.get("shape") or t.get("stroke") or t.get("xor"):
                    continue                                # 아래에서 — 합친 그림을 다 가른 뒤
                # 1차에 있던 그림은 빼고 센다 — 작은 그림자(_shapes, 이제 한 장)가 그림 상자 3 pt 안이면 둘로 셀 수 있다
                hits = [img for img in rest_b if _near(img, t["box"]) and img not in rest_a]
                if len(hits) != 1:
                    bad[t["key"]] = "그러데이션이 한 장이 되지 않음" if t.get("grad") else "한 장으로 합쳐지지 않음"
                    continue
                if t.get("grad"):
                    rest_b.remove(hits[0])                  # 그러데이션: 띠(경로) 자리에 그림 한 장이면 됨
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
            # 모양 있는 그림(그림자·옅은 테두리): 그 자리에 1차에 없던 그림이 정확히 1장(같은 해상도), 폭이 다른
            # 조각들은 사라짐 — 조각 안쪽에 겹쳐 놓인 그림(그림자 위의 그림 본체)은 위에서 이미 갈랐다
            for t in (t for t in here if t.get("shape")):
                hits = [img for img in rest_b if _near(img, t["box"]) and img not in rest_a]
                if len(hits) != 1:
                    bad[t["key"]] = "한 장으로 합쳐지지 않음"
                    continue
                if not _shape_px(hits[0], t):
                    bad[t["key"]] = f"화소 수가 달라짐 ({t['width']}×{t['height']} → {hits[0][4]}×{hits[0][5]})"
                    continue
                if any(part not in rest_a for part in t["parts"]):
                    bad[t["key"]] = "조각을 가를 수 없음"
                    continue
                rest_b.remove(hits[0])
                for part in t["parts"]:
                    rest_a.remove(part)
            # 투명: 그 자리에 무늬 비율만큼 반투명한 채우기가 있고, 무늬(1비트 마스크)는 사라져야 한다 —
            # 1차에만 있던 마스크 중 투명 개체 안에 놓인 것은 뺀다(그 밖의 그림은 1차와 같아야 함)
            clear = [t for t in here if t.get("alpha") and not t.get("veil")]
            veil = [t for t in here if t.get("veil")]
            # 투명 그러데이션: 그 자리에 1차에 없던 그림이 정확히 1장, 투명하게 그려졌고, 1차의 줄 그림들은 사라짐
            if veil:
                see = b.see_through(i)
                for t in veil:
                    hits = [img for img in rest_b if _near(img, t["box"]) and img not in rest_a]
                    if len(hits) != 1 or not any(_near(x, t["box"]) for x in see):
                        bad[t["key"]] = "투명도가 적용되지 않음"
                        continue
                    rest_b.remove(hits[0])
                rest_a = [img for img in rest_a
                          if not (img not in rest_b and any(_inside(img, t["box"]) for t in veil))]
            if clear:
                fills = b.fills(i)
                for t in clear:
                    if not any(_near(f, t["box"]) and abs(f[4] - t["cover"]) <= ALPHA_TOL for f in fills):
                        bad[t["key"]] = "투명도가 적용되지 않음"
                rest_a = [img for img in rest_a
                          if not (img[6] and img not in rest_b and any(_inside(img, t["box"]) for t in clear))]
            # 줄로 그린 글자: 그 자리를 다 덮는 경로가 있어야(선 수만 개 → 채운 경로 하나). 그림은 바뀌지 않는다.
            strokes = [t for t in here if t.get("stroke")]
            if strokes:
                drawn = b.paths(i)
                for t in strokes:
                    if not any(_near(p, t["box"]) for p in drawn):
                        bad[t["key"]] = "글자 선이 한 경로가 되지 않음"
            # 투명 비트맵 글자: 그 자리에 1비트 마스크 아닌 그림(A — 흰 네모)이 남으면 안 된다. 그 자리의 그림
            # (1차: A 두 장 + M, 다시: 색마다 마스크 — 없을 수도)은 양쪽에서 빼고 나머지를 비교한다
            xors = [t for t in here if t.get("xor")]
            for t in xors:
                if any(_near(img, t["box"]) and not img[6] for img in rest_b):
                    bad[t["key"]] = "글자 바탕 그림이 남음"
            if xors:
                rest_a = [img for img in rest_a if not any(_near(img, t["box"]) for t in xors)]
                rest_b = [img for img in rest_b if not any(_near(img, t["box"]) for t in xors)]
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
