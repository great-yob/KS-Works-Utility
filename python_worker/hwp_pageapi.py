"""한글(HWP Automation)에게 '이 위치가 몇 쪽인가'를 직접 물어봅니다.

쪽 번호를 파일에서 추정하는 `hwp_pagemap`은 표가 여러 쪽에 걸치면 어긋납니다(한글은 표가
어느 행에서 쪽을 넘겼는지 저장하지 않음). 한글이 설치돼 있으면 한글에게 물어보는 쪽이
정확하므로, 여기서 그 경로를 제공하고 실패하면 조용히 추정으로 되돌아갑니다.

핵심은 `hwp.SetPos(0, 문단번호, 글자위치)` + `hwp.KeyIndicator()[3]` 입니다. KeyIndicator가
돌려주는 쪽은 **문서에 인쇄되는 번호**라 '새 번호로 시작'까지 반영돼 있습니다.

실측(2026-09, `D:\\작업방`): 회의자료(본문이 통째로 표) 그림 8장이 5·31·135~140으로 한글
'문서 정보 → 그림 정보'와 완전히 일치했고, 171MB 교재도 열기 포함 2.1초였다. 별도
프로세스에서 Dispatch하면 독립 인스턴스가 떠서, 사용자가 열어 둔 한글 세션은 건드리지
않는다(실측 확인).

주의:
  * `Open()`은 한글 보안 모듈이 등록돼 있지 않으면 **승인 대화상자를 띄우고 멈춥니다.**
    그래서 앱이 동봉한 FilePathCheckerModule.dll을 사용자 폴더에 두고 레지스트리에
    등록한 뒤(`ensure_security_module`) 호출합니다.
  * 그래도 멈출 수 있으므로(다른 버전·정책) 별도 스레드에서 제한 시간을 두고 실행합니다.
  * 한글 2010은 Dispatch 도중 창을 한 번 띄우고, 그 직후 Visible=False로 숨겨도 `Open()` 뒤에
    다시 띄웠다. 창이 보이는 동안 한글은 커서를 옮길 때마다 그 쪽을 다시 그려서, 그림이 많은
    문서에서는 이것이 시간의 거의 전부였다(43MB 회의자료: 컨트롤 106개 훑기 18.6초 → 숨기면
    0.3초). 그래서 Dispatch 동안 새 창을 완전히 투명하게 만들고(`CloakNewHangul`, `_cloak`),
    Open 뒤에 다시 뜨면 숨기며(`_hide_when_shown`), 쪽을 묻는 동안에도 주기적으로 확인한다
    (`_keep_hidden`). 가드로 감춘 뒤에는 Open 후에도 다시 뜨지 않았다(실측).
"""

import os
import shutil
import sys
import threading

# 한글이 응답하지 않을 때 포기하고 추정으로 돌아가기까지의 시간(초).
# 실측(6개 문서, 8~269개 앵커)에서 가장 느린 경우가 2.5초라 넉넉한 값이다.
AUTOMATION_TIMEOUT = 30

# 빠른 경로로 훑을 컨트롤 — 그림·그리기 개체만. 표(tbl)까지 넣으면 큰 표가 많은 교재에서
# 커서 이동이 급격히 느려진다(실측: 269개 앵커에 45초 초과 → gso만 훑으면 3초).
# 표 셀 배경처럼 표에 매달린 앵커는 아래 SetPos 폴백이 처리한다.
ANCHORED_CTRL_IDS = ("gso ", "gso")

SECURITY_MODULE_NAME = "FilePathCheckerModule"
SECURITY_MODULE_DLL = "FilePathCheckerModule.dll"
SECURITY_REGISTRY_KEY = r"Software\HNC\HwpAutomation\Modules"


# ─────────────────────────────────────────
# 한글 창 감추기
# ─────────────────────────────────────────

def _user32():
    import ctypes
    import ctypes.wintypes as wt
    user32 = ctypes.windll.user32
    user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowLongW.restype = ctypes.c_long
    user32.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.COLORREF, ctypes.c_ubyte, wt.DWORD]
    user32.GetLayeredWindowAttributes.argtypes = [wt.HWND, ctypes.POINTER(wt.COLORREF),
                                                  ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(wt.DWORD)]
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.ShowWindowAsync.argtypes = [wt.HWND, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    return user32


def _windows_of(pid: int, visible_only: bool = False) -> list:
    """그 프로세스의 최상위 창 핸들. 실패하면 빈 목록."""
    import ctypes
    import ctypes.wintypes as wt
    found = []
    try:
        user32 = _user32()
        proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

        def visit(hwnd, _):
            owner = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and (not visible_only or user32.IsWindowVisible(hwnd)):
                found.append(hwnd)
            return True

        user32.EnumWindows(proc(visit), 0)
    except Exception:
        return []
    return found


def _cloak(pid: int):
    """내가 띄운 한글의 창을 모두 완전히 투명(알파 0)하게 하고 작업 표시줄에서 뺀다.

    한글이 창을 스스로 띄우는 순간(Dispatch 도중, Open 직후)을 막을 방법이 없어, 떠도 화면에
    아무것도 그려지지 않게 한다(실측: 그 창을 맨 위로 올려도 화면 캡처가 그대로, 알파는 창이
    뜬 뒤에도 0). 이 인스턴스는 아무에게도 보일 일이 없으므로 모든 최상위 창에 적용한다.
    이미 투명한 창은 건너뛰므로 여러 번 불러도 된다.

    창 둘레의 그림자(시스템이 만드는 'SysShadow' 창)는 스스로 투명도를 관리해 알파 0이 먹지
    않고 창 클래스의 그림자 속성도 다른 프로세스에서는 못 바꾸므로(접근 거부), 보이면 감추기를
    요청한다."""
    import ctypes
    import ctypes.wintypes as wt
    GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, LWA_ALPHA = -20, 0x80000, 0x80, 0x40000, 2
    try:
        user32 = _user32()
        cls = ctypes.create_unicode_buffer(32)
        for hwnd in _windows_of(pid):
            user32.GetClassNameW(hwnd, cls, 32)
            if cls.value == "SysShadow":
                if user32.IsWindowVisible(hwnd):
                    user32.ShowWindowAsync(hwnd, 0)     # SW_HIDE — 한글 UI 스레드가 바빠도 기다리지 않음
                continue
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if style & WS_EX_LAYERED and style & WS_EX_TOOLWINDOW:
                key, alpha, flags = wt.COLORREF(), ctypes.c_ubyte(255), wt.DWORD(0)
                if (user32.GetLayeredWindowAttributes(hwnd, ctypes.byref(key), ctypes.byref(alpha),
                                                      ctypes.byref(flags))
                        and flags.value & LWA_ALPHA and alpha.value == 0):
                    continue
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (style | WS_EX_LAYERED | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
            user32.SetLayeredWindowAttributes(hwnd, 0, 0, LWA_ALPHA)
    except Exception:
        pass


class CloakNewHangul:
    """with 블록 동안 새로 뜨는 자동화 한글의 창을 찾아 보이기 전에 투명하게 만든다.

    한글 2010은 Dispatch가 돌아오기 약 0.2초 전에 창을 띄운다(실측: 0.77초에 보임 → 0.97초에
    반환, 반환 직후 Visible=False로 숨김). 반환된 뒤에는 늦으므로 Dispatch를 이 블록으로 감싼다.
    실측: 본 창은 만들어진 뒤(0.33초) 보이기 전(0.45초)에 투명해져 화면에 나타나지 않는다. 창
    둘레 그림자(SysShadow)만은 한글 UI 스레드가 바빠 감추기 요청을 늦게 처리해 0.1초쯤 남는다.
    블록 전부터 있던 한글과 사용자가 직접 연 한글은 건드리지 않는다(_automation_hangul_pids)."""

    def __init__(self):
        self.before = _hangul_pids()
        self._stop = threading.Event()
        self._thread = None

    def _run(self):
        # 새 한글 프로세스를 찾을 때까지는 프로세스 목록(몇 ms 걸림)을 보고, 찾은 뒤에는 그 창만
        # 1ms마다 본다 — 창이 만들어지고 보이기까지의 짧은 틈에 맞추려면 빨라야 한다.
        pids = set()
        while not self._stop.is_set():
            if not pids:
                pids = _automation_hangul_pids(self.before)
                if not pids:
                    self._stop.wait(0.003)
                    continue
            for pid in pids:
                _cloak(pid)
            self._stop.wait(0.001)

    def __enter__(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(1.0)
        for pid in _automation_hangul_pids(self.before):
            _cloak(pid)
        return False


def _keep_hidden(hwp, pid):
    """이 인스턴스의 창이 다시 떠 있으면 투명하게 한 뒤 숨긴다(창 목록만 보므로 1ms 남짓).

    투명해도 '보이는' 창이면 한글이 계속 그리므로 숨겨야 빨라진다."""
    if not pid or not _windows_of(pid, visible_only=True):
        return
    _cloak(pid)                           # 다시 뜨면서 생긴 그림자 창부터 감춘다
    try:
        hwp.XHwpWindows.Item(0).Visible = False
    except Exception:
        pass


def _hide_when_shown(hwp, pid, wait: float = 0.5):
    """Open 뒤: 한글이 창을 다시 띄우면 Visible=False로 숨긴다.

    가드 없이 띄우던 때는 Open 후 약 0.1초에 창이 다시 떴다. 가드로 감춘 뒤에는 다시 뜨지 않아
    (실측) 오지 않을 창을 오래 기다리면 그만큼 느려진다(5초 대기 = 링크 걸기 4.6 → 8.9초).
    그래서 짧게만 기다리고, 늦게 뜨는 창은 쪽을 묻는 동안 `_keep_hidden`이 잡는다.
    PID를 모르면 기다리지 않고 한 번만 숨긴다."""
    import time
    if not pid:
        try:
            hwp.XHwpWindows.Item(0).Visible = False
        except Exception:
            pass
        return
    deadline = time.time() + wait
    while time.time() < deadline and not _windows_of(pid, visible_only=True):
        time.sleep(0.02)
    _keep_hidden(hwp, pid)


def _anchor_key(hwp, anchor):
    """개체 앵커(GetAnchorPos 결과)의 (문단, 글자). 본문(목록 0)이 아니면 None.

    앵커 값을 직접 읽어 커서를 옮기지 않는다 — 커서를 옮기면 한글이 그 쪽을 다시 그린다.
    읽지 못하면 예전처럼 커서를 옮겨 GetPos로 읽는다."""
    try:
        listid, para, pos = anchor.Item("List"), anchor.Item("Para"), anchor.Item("Pos")
    except Exception:
        hwp.SetPosBySet(anchor)
        listid, para, pos = hwp.GetPos()
    if int(listid) != 0:
        return None
    return int(para), int(pos)


# ─────────────────────────────────────────
# 보안 모듈 준비
# ─────────────────────────────────────────

def _bundled_dll_path():
    """앱이 동봉한 보안 모듈 DLL을 찾습니다. 개발/설치 두 배치를 모두 봅니다."""
    here = os.path.dirname(os.path.abspath(__file__))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    candidates = [
        # 설치본: resources\hwp_worker\hwp_worker.exe 옆의 resources\hwp_automation\
        os.path.join(os.path.dirname(exe_dir), "hwp_automation", SECURITY_MODULE_DLL),
        # 개발: 저장소 루트의 resources\hwp_automation\
        os.path.join(os.path.dirname(here), "resources", "hwp_automation", SECURITY_MODULE_DLL),
        os.path.join(here, SECURITY_MODULE_DLL),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _install_dir():
    """레지스트리에 등록할 안정적인 위치(앱을 지워도 경로가 깨지지 않도록 사용자 폴더)."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "KS-Works-Utility")


def ensure_security_module() -> bool:
    """보안 모듈 DLL을 사용자 폴더에 두고 레지스트리에 등록합니다.

    이게 없으면 한글이 문서를 열 때 '보안 승인' 대화상자를 띄우고 멈춥니다.
    이미 등록돼 있으면(다른 도구가 등록해 둔 경우 포함) 그대로 둡니다."""
    try:
        import winreg
    except Exception:
        return False

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SECURITY_REGISTRY_KEY) as key:
            registered, _ = winreg.QueryValueEx(key, SECURITY_MODULE_NAME)
            if registered and os.path.isfile(registered):
                return True
    except Exception:
        pass

    source = _bundled_dll_path()
    if not source:
        return False
    target = os.path.join(_install_dir(), SECURITY_MODULE_DLL)
    try:
        os.makedirs(_install_dir(), exist_ok=True)
        if not os.path.isfile(target):
            shutil.copy2(source, target)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, SECURITY_REGISTRY_KEY) as key:
            winreg.SetValueEx(key, SECURITY_MODULE_NAME, 0, winreg.REG_SZ, target)
        return True
    except Exception:
        return False


# ─────────────────────────────────────────
# 쪽 번호 조회
# ─────────────────────────────────────────

def _processes() -> dict:
    """실행 중인 프로세스 {PID: (실행 파일 이름 소문자, 부모 PID)}. 실패하면 빈 사전."""
    import ctypes
    import ctypes.wintypes as wintypes

    class ENTRY(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260)]

    procs = {}
    try:
        kernel32 = ctypes.windll.kernel32
        snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)      # TH32CS_SNAPPROCESS
        if snapshot == -1:
            return procs
        try:
            entry = ENTRY()
            entry.dwSize = ctypes.sizeof(ENTRY)
            ok = kernel32.Process32First(snapshot, ctypes.byref(entry))
            while ok:
                procs[int(entry.th32ProcessID)] = (entry.szExeFile.decode("mbcs", "ignore").lower(),
                                                   int(entry.th32ParentProcessID))
                ok = kernel32.Process32Next(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
    except Exception:
        pass
    return procs


def _hangul_pids(parent: int = 0) -> set:
    """실행 중인 한글(Hwp.exe) 프로세스 ID 목록(parent를 주면 그 프로세스가 띄운 것만). 실패하면 빈 집합."""
    return {pid for pid, (name, ppid) in _processes().items()
            if name == "hwp.exe" and (not parent or ppid == parent)}


def _automation_hangul_pids(exclude: set) -> set:
    """exclude에 없는 한글 중 자동화로 뜬 것만: COM이 띄운 것(부모 svchost — 명령줄
    '-Automation -Embedding') 또는 이 프로세스가 직접 띄운 것. 사용자가 그 순간 직접 연
    한글(부모 explorer·KS-Office 등)은 넣지 않는다."""
    procs = _processes()
    me = os.getpid()
    return {pid for pid, (name, ppid) in procs.items()
            if name == "hwp.exe" and pid not in exclude
            and (ppid == me or procs.get(ppid, ("", 0))[0] == "svchost.exe")}


def _kill(pid: int):
    """제한 시간을 넘겨 버려둔 한글 인스턴스를 정리합니다(그대로 두면 다음 실행이 느려진다)."""
    import ctypes
    try:
        handle = ctypes.windll.kernel32.OpenProcess(0x0001, False, pid)   # PROCESS_TERMINATE
        if handle:
            ctypes.windll.kernel32.TerminateProcess(handle, 0)
            ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        pass


def _ask_hangul(path: str, anchors: list, result: dict):
    """한글을 띄워 각 (문단번호, 글자위치)의 (인쇄 쪽 번호, 실제 쪽 번호)를 받아옵니다.

    인쇄 번호는 KeyIndicator()[3]('새 번호로 시작'이 반영된, 종이에 찍히는 번호), 실제 쪽은
    XHwpDocumentInfo.CurrentPage(0부터, 문서의 몇 번째 쪽인지 — 한글 2010에서도 동작 확인).
    실제 쪽을 못 읽으면 그 자리는 None(호출자가 인쇄 번호로 대신한다)."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    hwp = None
    try:
        before_pids = _hangul_pids()
        with CloakNewHangul():                    # 2010은 Dispatch 도중에 창을 한 번 띄운다
            hwp = win32com.client.Dispatch("HWPFrame.HwpObject")
            try:
                hwp.XHwpWindows.Item(0).Visible = False
            except Exception:
                pass
        # 방금 뜬 인스턴스의 PID를 적어 둔다. 시간 초과로 이 스레드를 버릴 때
        # 그 프로세스만 정리하기 위한 것이다(사용자가 쓰던 한글은 건드리지 않는다).
        new_pids = _hangul_pids() - before_pids
        if len(new_pids) == 1:
            result["pid"] = new_pids.pop()
        try:
            hwp.RegisterModule("FilePathCheckDLL", SECURITY_MODULE_NAME)
        except Exception:
            pass                                   # 등록 실패해도 열리는 환경이 있다
        try:
            hwp.XHwpWindows.Item(0).Visible = False
        except Exception:
            pass
        if result.get("pid"):
            _cloak(result["pid"])                 # Open이 창을 다시 띄워도 화면엔 안 보이게
        if not hwp.Open(path, "", "forceopen:true"):
            return
        _hide_when_shown(hwp, result.get("pid"))  # 그리기를 멈춰야 커서 이동이 빠르다

        # 커서를 옮기는 방법이 둘인데 속도가 크게 다르다. 개체(컨트롤)의 앵커로 옮기는
        # SetPosBySet은 즉시 끝나지만, 좌표를 직접 주는 SetPos는 큰 문서에서 한 번에
        # 100ms씩 걸린다(144MB 교재: 269회 = 29초). 그래서 컨트롤을 훑어 필요한 앵커를
        # 먼저 채우고, 거기서 못 찾은 것(표 셀 배경 등)만 SetPos로 마저 묻는다.
        try:
            info = hwp.XHwpDocuments.Active_XHwpDocument.XHwpDocumentInfo
        except Exception:
            info = None

        def here():
            physical = None
            if info is not None:
                try:
                    physical = int(info.CurrentPage) + 1
                except Exception:
                    physical = None
            return int(hwp.KeyIndicator()[3]), physical

        import time
        pid = result.get("pid")
        checked = [time.time()]

        def stay_hidden():                         # 늦게 다시 뜬 창도 0.25초 안에 숨긴다
            if time.time() - checked[0] > 0.25:
                checked[0] = time.time()
                _keep_hidden(hwp, pid)

        needed = set(anchors)
        found = {}
        ctrl = hwp.HeadCtrl
        while ctrl is not None and len(found) < len(needed):
            stay_hidden()
            try:
                if ctrl.CtrlID in ANCHORED_CTRL_IDS:
                    anchor = ctrl.GetAnchorPos(0)
                    key = _anchor_key(hwp, anchor)
                    if key is not None and key in needed and key not in found:
                        hwp.SetPosBySet(anchor)                # 필요한 앵커로만 커서를 옮긴다
                        found[key] = here()
            except Exception:
                pass
            ctrl = ctrl.Next

        pages = []
        for anchor in anchors:
            if anchor not in found:
                stay_hidden()
                hwp.SetPos(0, anchor[0], anchor[1])
                found[anchor] = here()
            pages.append(found[anchor])
        result["pages"] = pages
        result["total"] = int(hwp.PageCount)
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
    finally:
        if hwp is not None:
            try:
                hwp.Clear(1)
                hwp.Quit()          # 내가 띄운 인스턴스만 닫힌다(사용자 세션과 분리됨)
            except Exception:
                pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def resolve_pages(path: str, anchors: list):
    """[(문단번호, 글자위치)] → [(인쇄 쪽 번호, 실제 쪽 번호|None)]. 한글이 없거나 실패하면 None.

    한글이 대화상자 때문에 멈출 수 있으므로 별도 스레드에서 제한 시간을 두고 기다립니다.
    시간을 넘기면 그 스레드는 버리고(데몬) 호출자는 추정 로직으로 돌아갑니다."""
    if not anchors:
        return None
    ensure_security_module()
    result: dict = {}
    # 한글은 상대 경로를 열지 못한다(작업 폴더가 워커와 다르다).
    target = os.path.abspath(path)
    worker = threading.Thread(target=_ask_hangul, args=(target, anchors, result), daemon=True)
    worker.start()
    worker.join(AUTOMATION_TIMEOUT)
    pages = result.get("pages")
    if not pages or len(pages) != len(anchors):
        if worker.is_alive() and result.get("pid"):
            _kill(result["pid"])          # 버려둔 인스턴스가 남으면 다음 실행이 느려진다
        return None
    return pages
