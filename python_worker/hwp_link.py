"""연결 그림 만들기 — 문서에 포함된 그림을 '링크 이미지' 폴더의 파일로 꺼내고 연결 그림으로 바꾼다.

삽입그림 정리기의 추가 기능(--link). 정리(변환·사이즈 조정·회전)가 끝난 결과 문서에 후처리로
적용한다. 그림 파일은 다시 인코딩하지 않고 문서 안의 데이터를 그대로 꺼낸다.

한글이 저장하는 연결 그림(실측 2026-12, 한글 2010으로 직접 만들어 저장한 문서와 실제 작업 문서):
  * HWP  — DocInfo BIN_DATA 레코드의 속성 하위 4비트가 0(연결)이고, 그 뒤에 절대 경로와
           상대 경로(문서 폴더 기준, 예: `링크 이미지\\7p-01.jpg`)가 WCHAR 문자열(길이 UINT16 +
           UTF-16)로 이어진다. BinData 스트림은 없다. 본문 그림(Tag85 @71)·그림 채우기는
           레코드 순번(그림 번호)을 가리키므로 레코드를 제자리에서 바꾸면 참조는 그대로다.
           한글 2010은 절대 경로가 없으면 상대 경로로 찾는다(문서+폴더를 함께 옮겨도 그대로).
  * HWPX — content.hpf의 manifest 항목이 `href="<절대 경로>" isEmbeded="0"`. 상대 경로는 저장하지
           않으며, 넣어 줘도 한글 2010은 찾지 못했다 — 문서와 폴더가 만든 자리에 있어야 한다.
검증: 연구보고서 10쪽(PNG·EMF·JPEG 27개)과 사업계획서 80쪽(그림 채우기 포함)을 바꿔 한글 2010으로
모든 쪽을 그림으로 떠 원본과 픽셀 단위로 같았다. 폴더를 치우면 그 자리가 빈 점선 상자가 된다.

파일 이름은 '실제 쪽'(문서의 몇 번째 쪽 — 인쇄 번호가 아님) + 그 쪽 안의 순서: `7p-01.png`.
  * 같은 그림이 여러 쪽에 쓰였으면 파일은 하나, 이름은 처음 나오는 쪽.
  * 쪽을 매길 수 없는 그림(배경 채우기·그림 글머리표 등)은 쓰임새 이름: `채우기-01.png`.
  * 문서가 쓰지 않는 그림(편집 중 지운 잔여물)과 OLE 개체·한글 2010이 연결로 못 여는 형식은
    문서에 그대로 둔다.
폴더 이름은 `링크 이미지`, 이미 있으면 `링크 이미지 (2)`, `(3)` …

문서를 고치다 실패하면 꺼낸 폴더를 지우고 예외를 그대로 올린다(문서는 손대기 전 그대로)."""

from __future__ import annotations

import os
import re
import shutil
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path
from xml.sax.saxutils import escape

FOLDER = "링크 이미지"

# 내용 형식 → 꺼낸 파일 확장자. 한글 2010이 연결 그림으로 여는 형식만(그 밖은 문서에 둔다).
LINKABLE = {"jpg": "jpg", "png": "png", "gif": "gif", "bmp": "bmp", "tif": "tif",
            "wmf": "wmf", "emf": "emf"}

TAG_BIN_DATA = 18
BIN_TYPE_MASK = 0x000F
BIN_LINK = 0
BIN_EMBED = 1                  # 2 = 스토리지(OLE 개체) — 연결로 바꿀 수 없다

# OLE 스토리지 열기 모드
STGM_READWRITE = 0x00000002
STGM_SHARE_EXCLUSIVE = 0x00000010
STGM_CREATE = 0x00001000


class Picture:
    """연결로 바꿀 그림 1장."""

    def __init__(self, key, label: str, data: bytes, fmt: str, pages, anchors, note):
        self.key = key                     # HWP: 레코드 순번(그림 번호) / HWPX: manifest 항목 id
        self.label = label                 # 로그에 쓸 원래 이름(BIN0003.png, image3.png)
        self.data = data
        self.fmt = fmt
        self.pages = pages or []           # [(인쇄 번호, 실제 쪽)] — 실제 쪽 순서
        self.anchors = anchors or []
        self.note = note
        self.name = ""                     # 꺼낸 파일 이름(7p-01.png)


def pick_folder(doc_dir: str) -> str:
    """'링크 이미지', 이미 있으면 '링크 이미지 (2)' … — 앞서 만든 폴더를 덮어쓰지 않는다."""
    name, n = FOLDER, 1
    while os.path.exists(os.path.join(doc_dir, name)):
        n += 1
        name = f"{FOLDER} ({n})"
    return name


def reuse_exact_pages(page_map, anchor_pages: dict) -> bool:
    """정리 전에 한글에게 받은 쪽((문단,글자) → (인쇄, 실제 쪽))을 결과 파일의 쪽 지도에 옮긴다.

    정리는 본문 글자·문단을 바꾸지 않아 그림이 매달린 좌표가 원본과 같다. 그래서 한글을 다시
    띄우지 않고 그 답을 그대로 쓴다(회전 그림 사본처럼 결과 파일에서 새로 생긴 그림 번호도
    같은 좌표에 매달려 있어 함께 정확해진다)."""
    if not anchor_pages or not getattr(page_map, "anchors", None):
        return False
    hit = False
    for key, anchors in page_map.anchors.items():
        got = {anchor_pages[a] for a in anchors if a in anchor_pages}
        if got:
            page_map.pages[key] = sorted(got, key=lambda e: (e[1], e[0]))[:20]
            hit = True
    if hit:
        page_map.approx_from = None
        page_map.exact = True
    return hit


def assign_names(pictures: list):
    """실제 쪽 → 그 쪽 안의 문서 순서로 정렬하고 '7p-01.png' 식의 이름을 붙인다."""
    def natural(key):
        # 쪽이 없는 그림은 저장 순서대로 — image2가 image10보다 앞에 오게 숫자를 수로 비교
        return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", str(key)) if t]

    def order(pic):
        if pic.pages:
            return (0, pic.pages[0][1], min(pic.anchors) if pic.anchors else (1 << 30, 0), natural(pic.key))
        return (1, 0, (0, 0), natural(pic.key))

    pictures.sort(key=order)
    groups: dict = {}
    for pic in pictures:
        group = f"{pic.pages[0][1]}p" if pic.pages else (pic.note or "기타")
        groups.setdefault(group, []).append(pic)
    for group, members in groups.items():
        width = max(2, len(str(len(members))))
        for i, pic in enumerate(members, 1):
            pic.name = f"{group}-{i:0{width}d}.{LINKABLE[pic.fmt]}"


def _payload(raw: bytes, detect) -> tuple:
    """스트림/항목 바이트 → (그림 바이트, 내용 형식). HWP BinData는 대개 raw deflate로 압축돼 있다."""
    for candidate in (_inflate(raw), raw):
        if candidate is not None:
            fmt = detect(candidate)
            if fmt != "unknown":
                return candidate, fmt
    return raw, "unknown"


def _inflate(data: bytes):
    try:
        return zlib.decompress(data, -15)
    except zlib.error:
        return None


def _write_files(doc_dir: str, pictures: list) -> tuple:
    """폴더를 만들고 그림을 꺼내 쓴다 → (폴더 이름, 폴더 절대 경로)."""
    folder = pick_folder(doc_dir)
    folder_path = os.path.join(doc_dir, folder)
    os.makedirs(folder_path)
    try:
        for pic in pictures:
            with open(os.path.join(folder_path, pic.name), "wb") as f:
                f.write(pic.data)
    except Exception:
        shutil.rmtree(folder_path, ignore_errors=True)
        raise
    return folder, folder_path


def _result(folder, folder_path, pictures, kept, unused) -> dict:
    return {"folder": folder, "folderPath": folder_path, "pictures": pictures,
            "kept": kept, "unused": unused}


# ─────────────────────────────────────────
# HWP (OLE)
# ─────────────────────────────────────────

def _records(data: bytes) -> list:
    """DocInfo → [[tag, level, payload], ...] (다시 쓸 수 있게 전부)."""
    out, pos, n = [], 0, len(data)
    while pos + 4 <= n:
        header = struct.unpack_from("<I", data, pos)[0]
        tag, level, size = header & 0x3FF, (header >> 10) & 0x3FF, (header >> 20) & 0xFFF
        head = 4
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, pos + 4)[0]
            head = 8
        if pos + head + size > n:
            raise ValueError("DocInfo 레코드가 잘려 있습니다")
        out.append([tag, level, data[pos + head: pos + head + size]])
        pos += head + size
    if pos != n:
        raise ValueError("DocInfo 끝에 해석할 수 없는 바이트가 있습니다")
    return out


def _pack_records(records: list) -> bytes:
    blob = bytearray()
    for tag, level, payload in records:
        if len(payload) >= 0xFFF:
            blob += struct.pack("<II", tag | (level << 10) | (0xFFF << 20), len(payload))
        else:
            blob += struct.pack("<I", tag | (level << 10) | (len(payload) << 20))
        blob += payload
    return bytes(blob)


def _wstr(text: str) -> bytes:
    return struct.pack("<H", len(text)) + text.encode("utf-16-le")


def _link_record(abs_path: str, rel_path: str) -> bytes:
    """연결 그림 BIN_DATA: 속성 0(연결) + 절대 경로 + 상대 경로 — 한글 2010이 저장하는 모양 그대로."""
    return struct.pack("<H", BIN_LINK) + _wstr(abs_path) + _wstr(rel_path)


def _unpack_docinfo(raw: bytes) -> tuple:
    """(풀린 DocInfo, 압축 방식). 정리기와 같은 순서로 시도한다(raw deflate → zlib → 없음)."""
    try:
        return zlib.decompress(raw, -15), "raw"
    except zlib.error:
        pass
    try:
        return zlib.decompress(raw), "zlib"
    except zlib.error:
        return raw, "none"


def _pack_docinfo(data: bytes, comp: str) -> bytes:
    if comp == "raw":
        c = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
        return c.compress(data) + c.flush()
    if comp == "zlib":
        return zlib.compress(data)
    return data


def link_hwp(doc_path: str, page_map, detect) -> dict:
    """HWP 문서의 포함 그림을 연결로 바꾼다(문서를 제자리에서 고침). 결과 요약 dict.

    바꿀 그림이 없으면 폴더를 만들지 않고 folder=None."""
    import olefile

    doc_path = os.path.abspath(doc_path)
    doc_dir = os.path.dirname(doc_path)
    ole = olefile.OleFileIO(doc_path)
    try:
        docinfo, comp = _unpack_docinfo(ole.openstream("DocInfo").read())
        records = _records(docinfo)
        streams = {entry[1].upper(): entry for entry in ole.listdir()
                   if len(entry) == 2 and entry[0] == "BinData"}
        pictures, kept, unused, targets = [], [], 0, {}
        index = 0
        for record in records:
            if record[0] != TAG_BIN_DATA:
                continue
            index += 1
            payload = record[2]
            if len(payload) < 6 or (struct.unpack_from("<H", payload, 0)[0] & BIN_TYPE_MASK) != BIN_EMBED:
                continue                                    # 이미 연결 · OLE 개체
            bin_id = struct.unpack_from("<H", payload, 2)[0]
            ext_len = struct.unpack_from("<H", payload, 4)[0]
            ext = payload[6: 6 + 2 * ext_len].decode("utf-16-le", "replace")
            entry = streams.get(f"BIN{bin_id:04X}.{ext}".upper())
            if entry is None:
                continue
            if page_map is not None and page_map.is_unused(index):
                unused += 1
                continue
            data, fmt = _payload(ole.openstream(entry).read(), detect)
            if fmt not in LINKABLE:
                kept.append((entry[1], fmt))
                continue
            pic = Picture(index, entry[1], data, fmt,
                          page_map.pages.get(index) if page_map else None,
                          page_map.anchors.get(index) if page_map else None,
                          page_map.notes.get(index) if page_map else None)
            pictures.append(pic)
            targets[index] = (record, entry[1])
    finally:
        ole.close()

    if not pictures:
        return _result(None, None, [], kept, unused)

    assign_names(pictures)
    folder, folder_path = _write_files(doc_dir, pictures)
    try:
        for pic in pictures:
            record, _stream = targets[pic.key]
            record[2] = _link_record(os.path.join(folder_path, pic.name), f"{folder}\\{pic.name}")
        new_docinfo = _pack_docinfo(_pack_records(records), comp)
        _rewrite_ole(doc_path, new_docinfo, [targets[p.key][1] for p in pictures])
    except Exception:
        shutil.rmtree(folder_path, ignore_errors=True)
        raise
    return _result(folder, folder_path, pictures, kept, unused)


def _rewrite_ole(doc_path: str, docinfo: bytes, remove_streams: list):
    """DocInfo를 바꿔 쓰고 연결로 바꾼 BinData 스트림을 지운 뒤, 빈 섹터를 뺀 새 파일로 바꾼다.

    StgOpenStorage는 비ASCII·긴 경로에서 실패할 수 있어 임시 사본에서 작업한다(정리기와 같음).
    OLE 파일은 지운 스트림의 섹터를 돌려주지 않으므로 새 복합 파일에 CopyTo해서 크기를 줄인다."""
    import pythoncom

    fd, work = tempfile.mkstemp(suffix=".hwp")
    os.close(fd)
    fd, packed = tempfile.mkstemp(suffix=".hwp")
    os.close(fd)
    try:
        shutil.copy2(doc_path, work)
        storage = pythoncom.StgOpenStorage(work, None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE)
        stream = storage.OpenStream("DocInfo", None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE, 0)
        stream.SetSize(len(docinfo))
        stream.Seek(0, 0)
        stream.Write(docinfo)
        del stream
        bindata = storage.OpenStorage("BinData", None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE, None, 0)
        for name in remove_streams:
            bindata.DestroyElement(name)
        bindata.Commit(0)
        del bindata
        storage.Commit(0)
        dest = pythoncom.StgCreateDocfile(packed, STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE, 0)
        storage.CopyTo(None, None, dest)
        dest.SetClass(storage.Stat(0)[8])
        dest.Commit(0)
        del dest
        del storage
        shutil.copyfile(packed, doc_path)
    finally:
        for path in (work, packed):
            try:
                os.remove(path)
            except OSError:
                pass


# ─────────────────────────────────────────
# HWPX (ZIP)
# ─────────────────────────────────────────

_ITEM = re.compile(r"<(?:\w+:)?item\b[^>]*?/>")


def _attr(tag: str, name: str):
    m = re.search(r'\b' + name + r'="([^"]*)"', tag)
    return m.group(1) if m else None


def link_hwpx(doc_path: str, page_map, detect) -> dict:
    """HWPX 문서의 포함 그림을 연결로 바꾼다(문서를 제자리에서 고침). 결과 요약 dict."""
    doc_path = os.path.abspath(doc_path)
    doc_dir = os.path.dirname(doc_path)
    with zipfile.ZipFile(doc_path, "r") as zf:
        names = {n.lower(): n for n in zf.namelist()}
        hpf = next(n for n in zf.namelist() if n.lower().endswith(".hpf"))
        manifest = zf.read(hpf).decode("utf-8")
        pictures, kept, unused, entries = [], [], 0, {}
        for tag in _ITEM.findall(manifest):
            item_id, href = _attr(tag, "id"), _attr(tag, "href")
            if not item_id or not href or _attr(tag, "isEmbeded") == "0":
                continue
            entry = names.get(href.lower())
            if entry is None or not entry.lower().startswith("bindata/"):
                continue
            keys = (Path(entry).name.lower(), Path(entry).stem.lower())   # 쪽 지도의 키(hwp_pagemap)
            if page_map is not None and page_map.is_unused(*keys):
                unused += 1
                continue
            data, fmt = _payload(zf.read(entry), detect)
            if fmt not in LINKABLE:
                kept.append((Path(entry).name, fmt))
                continue
            key = next((k for k in keys if page_map is not None and k in page_map.pages), keys[0])
            pic = Picture(item_id, Path(entry).name, data, fmt,
                          page_map.lookup(*keys) if page_map else None,
                          page_map.anchors.get(key) if page_map else None,
                          page_map.note(*keys) if page_map else None)
            pictures.append(pic)
            entries[item_id] = entry

    if not pictures:
        return _result(None, None, [], kept, unused)

    assign_names(pictures)
    folder, folder_path = _write_files(doc_dir, pictures)
    try:
        href_of = {pic.key: os.path.join(folder_path, pic.name) for pic in pictures}

        def relink(m):
            tag = m.group(0)
            item_id = _attr(tag, "id")
            if item_id not in href_of:
                return tag
            path = escape(href_of[item_id], {'"': "&quot;"})
            tag = re.sub(r'\bhref="[^"]*"', lambda _m: f'href="{path}"', tag)
            if _attr(tag, "isEmbeded") is not None:
                tag = re.sub(r'\bisEmbeded="[^"]*"', 'isEmbeded="0"', tag)
            else:
                tag = tag[:-2].rstrip() + ' isEmbeded="0"/>'
            return tag

        new_manifest = _ITEM.sub(relink, manifest)
        drop = {entries[pic.key] for pic in pictures}
        fd, tmp = tempfile.mkstemp(suffix=".hwpx")
        os.close(fd)
        try:
            with zipfile.ZipFile(doc_path, "r") as zin, zipfile.ZipFile(tmp, "w") as zout:
                for info in zin.infolist():
                    if info.filename in drop:
                        continue
                    data = new_manifest.encode("utf-8") if info.filename == hpf else zin.read(info.filename)
                    zout.writestr(info, data)        # mimetype 등 원래 압축 방식 그대로
            shutil.copyfile(tmp, doc_path)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    except Exception:
        shutil.rmtree(folder_path, ignore_errors=True)
        raise
    return _result(folder, folder_path, pictures, kept, unused)
