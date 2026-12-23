"""목차 검토 — the page each paragraph is DRAWN on, from 한글.

Why not `hwp_pageapi.resolve_pages` (SetPos to an anchor): a floating object's caption
is drawn where the object lands, not on its anchor paragraph's page — 6 captions of
대학 A 내지 were 1–2 pages off that way (2026-12-18). 한글's text scan visits the text
itself:

    InitScan(0xff, 0x77, 0,0,0,0)        all text, whole document
    GetText() → (state, text)            until state 0 (none) / 1 (end)
    MovePos(201, 0, 0)                   moveScanPos: caret to the scanned piece
                                         (dynamic dispatch needs all three arguments)
    GetPos() → (list, para, pos)         list 0 = body; cells, text boxes, captions have own lists
    KeyIndicator()[3]                    printed page number ('새 번호로 시작' applied)
    XHwpDocumentInfo.CurrentPage + 1     physical page

Measured 2026-12-19 on 대학 A 내지 (한글 2010): 11,470 pieces, 9.5 s with a page per piece;
the scan text leaves out auto numbers and footnote marks ('그림 ' + '. 연구 추진 체계').

Pieces are mapped back to the units read from the file by text (`map_units`): top-level
paragraphs by aligning list 0 with the file's top-level paragraphs, nested lists by
aligning their text signatures. A unit that cannot be mapped gets no page — the caller
reports it as unconfirmed, never guesses.

The window is cloaked and hidden exactly like hwp_pageapi (docs/modules/hangul-com.md):
a separate instance, never the user's 한글; the instance we start is killed by PID if
it does not answer in time.
"""

import difflib
import os
import threading
import time

import toc_text as T


def _session(path: str, result: dict, on_piece=None, on_pid=None):
    import pythoncom
    import win32com.client.dynamic
    import hwp_pageapi as A

    pythoncom.CoInitialize()
    hwp = None
    try:
        before = A._hangul_pids()
        with A.CloakNewHangul():
            hwp = win32com.client.dynamic.Dispatch("HWPFrame.HwpObject")
            try:
                hwp.XHwpWindows.Item(0).Visible = False
            except Exception:
                pass
        new = A._hangul_pids() - before
        if len(new) == 1:
            result["pid"] = new.pop()
            if on_pid:
                on_pid(result["pid"])
        try:
            hwp.RegisterModule("FilePathCheckDLL", A.SECURITY_MODULE_NAME)
        except Exception:
            pass
        try:
            hwp.XHwpWindows.Item(0).Visible = False
        except Exception:
            pass
        pid = result.get("pid")
        if pid:
            A._cloak(pid)
        try:
            result["version"] = str(hwp.Version)
        except Exception:
            result["version"] = ""
        if not hwp.Open(path, "", "forceopen:true"):
            result["error"] = "한글이 문서를 열지 못했습니다"
            return
        A._hide_when_shown(hwp, pid)
        info = hwp.XHwpDocuments.Active_XHwpDocument.XHwpDocumentInfo
        result["total"] = int(hwp.PageCount)
        pieces = []
        seen = set()
        checked = time.time()
        hwp.InitScan(0xff, 0x77, 0, 0, 0, 0)
        try:
            while True:
                state, text = hwp.GetText()
                if state in (0, 1):
                    break
                if state >= 100:
                    result["error"] = f"한글 글자 읽기 실패 (상태 {state})"
                    return
                if not text or not text.strip():
                    continue
                hwp.MovePos(201, 0, 0)
                lst, para, pos = (int(v) for v in hwp.GetPos())
                page = None
                if (lst, para) not in seen:          # the page where the paragraph starts
                    seen.add((lst, para))
                    page = (int(hwp.KeyIndicator()[3]), int(info.CurrentPage) + 1)
                pieces.append((lst, para, pos, text, page))
                if on_piece and len(pieces) % 200 == 0:
                    on_piece(int(info.CurrentPage) + 1, result["total"])     # page reached / pages
                if time.time() - checked > 0.25:     # a window that came back is hidden again
                    checked = time.time()
                    A._keep_hidden(hwp, pid)
        finally:
            try:
                hwp.ReleaseScan()
            except Exception:
                pass
        result["pieces"] = pieces
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
    finally:
        if hwp is not None:
            try:
                hwp.Clear(1)
                hwp.Quit()
            except Exception:
                pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def scan(path: str, timeout: float, on_piece=None, on_pid=None) -> dict:
    """Run the scan in a thread with a time limit. Returns {'pieces': [...], 'total',
    'version'} or {'error': ...}. An instance that does not finish in time is killed."""
    import hwp_pageapi as A
    A.ensure_security_module()
    result: dict = {}
    th = threading.Thread(target=_session, args=(os.path.abspath(path), result, on_piece, on_pid), daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        if result.get("pid"):
            A._kill(result["pid"])
        return {"error": f"한글이 {int(timeout)}초 안에 끝내지 못했습니다"}
    if "pieces" not in result and "error" not in result:
        result["error"] = "한글에서 결과를 받지 못했습니다"
    return result


def hangul_available() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"HWPFrame.HwpObject\CLSID"):
            return True
    except Exception:
        return False


def map_units(units, pieces) -> tuple:
    """{unit index: (printed page, physical page)} for the units the scan saw, plus counts.

    The scan text has no auto numbers or footnote marks, so units are compared by
    `scan_key` (their text before auto numbers were filled in)."""
    paras = {}
    order = []
    for lst, para, pos, text, page in pieces:
        k = (lst, para)
        if k not in paras:
            paras[k] = [[], page]
            order.append(k)
        paras[k][0].append(text)
        if paras[k][1] is None and page is not None:
            paras[k][1] = page
    hkey = {k: T.key("".join(v[0])) for k, v in paras.items()}
    pages = {}
    # top level: align the file's top-level paragraphs with list 0
    ours = [u for u in units if u.top is not None and u.scan_key]
    theirs = sorted((k for k in order if k[0] == 0 and hkey[k]), key=lambda k: k[1])
    sm = difflib.SequenceMatcher(None, [u.scan_key for u in ours], [hkey[k] for k in theirs], autojunk=False)
    for a, b, n in sm.get_matching_blocks():
        for j in range(n):
            pages[ours[a + j].i] = paras[theirs[b + j]][1]
    top_ok = len([u for u in ours if u.i in pages])
    # nested lists: signature = the non-empty paragraphs' text in order
    our_lists = {}
    for u in units:
        if u.top is None and u.lst is not None and u.kind in ("body", "note"):
            our_lists.setdefault((u.sec, u.lst), []).append(u)
    our_sig = []
    for lk, us in our_lists.items():
        sig = tuple(u.scan_key for u in us if u.scan_key)
        if sig:
            our_sig.append((sig, [u for u in us if u.scan_key]))
    their_lists = {}
    for k in order:
        if k[0] != 0 and hkey[k]:
            their_lists.setdefault(k[0], []).append(k)
    their_sig = []
    for lid, ks in their_lists.items():
        ks.sort(key=lambda k: k[1])
        their_sig.append((tuple(hkey[k] for k in ks), ks))
    # 1) a signature that occurs as often on both sides: k-th ↔ k-th. The scan does not
    #    visit lists in record order (a caption below its table comes after the cells,
    #    its record before them), but equal texts keep their relative order.
    by_o, by_t = {}, {}
    for idx, (s, _) in enumerate(our_sig):
        by_o.setdefault(s, []).append(idx)
    for idx, (s, _) in enumerate(their_sig):
        by_t.setdefault(s, []).append(idx)
    done_o, done_t = set(), set()
    for s, ios in by_o.items():
        its = by_t.get(s, [])
        if len(ios) == len(its):
            for io, it in zip(ios, its):
                done_o.add(io)
                done_t.add(it)
                for u, k in zip(our_sig[io][1], their_sig[it][1]):
                    pages[u.i] = paras[k][1]
    # 2) the rest in document order, by alignment; inside a pair only equal paragraphs
    rest_o = [i for i in range(len(our_sig)) if i not in done_o]
    rest_t = [i for i in range(len(their_sig)) if i not in done_t]
    sm = difflib.SequenceMatcher(None, [our_sig[i][0] for i in rest_o], [their_sig[i][0] for i in rest_t], autojunk=False)
    for a, b, n in sm.get_matching_blocks():
        for j in range(n):
            for u, k in zip(our_sig[rest_o[a + j]][1], their_sig[rest_t[b + j]][1]):
                pages[u.i] = paras[k][1]
    stats = {"top": top_ok, "top_total": len(ours), "nested": sum(1 for u in units if u.top is None and u.i in pages),
             "pieces": len(pieces)}
    return pages, stats
