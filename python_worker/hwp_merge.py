# -*- coding: utf-8 -*-
"""한글 합본기 — 여러 HWP/HWPX 문서를 한 문서로 합칩니다.

다른 직원이 만든 KS-Merge(tkinter + pyhwpx)를 옮겨 오면서 동작을 실측하고 다시 짰습니다.
병합 자체는 한글의 '끼워 넣기'(InsertFile)를 그대로 씁니다. 글꼴·스타일·테두리·그림 번호를
한글이 알아서 다시 매겨 주므로, 파일 구조를 직접 합치는 것보다 훨씬 안전합니다.

실측(2026-12, 한글 2010, 실제 회의자료 1쪽짜리 5개 등) — 원본에서 바꾼 이유:
  * 기준 문서는 **첫 파일**(의 사본)로 연다. 빈 문서에서 시작하면 맨 앞에 빈 A4가 한 쪽 남는다.
  * 쪽 모양을 유지하는 끼워 넣기(KeepSection=1)는 그 자체로 새 구역·새 쪽에서 시작한다.
    그 앞에 쪽 나누기를 또 넣으면 파일마다 빈 쪽이 생긴다(원본 기본값: 5쪽 → 10쪽). 그래서
    쪽 나누기는 '홀수 쪽에서 시작'에 필요한 빈 쪽을 만들 때만 쓴다.
  * 서식 유지 4종(구역·글자·문단·스타일)은 모두 켠 상태로 고정한다. 원본 레이아웃이 그대로
    남는 조합은 이것뿐이다(5개 → 정확히 5쪽, 쪽 크기도 각자 유지).
  * InsertFile은 실패를 예외가 아니라 False로 알린다(없는 파일 → False). 반환값을 반드시 본다.
  * 손상 파일(끝이 잘린 HWP)·이름만 .hwp인 파일(PDF)을 끼워 넣으면 InsertFile이 끝없이
    멈춘다(30~40초 넘게, 메시지 상자 자동 응답을 어떻게 줘도 안 풀림). 반대로 Open은 같은
    파일을 1.8초 만에 '성공'으로 열어 버리므로 한글로 열어 보는 것은 검증이 되지 못한다.
    그래서 한글에 넘기기 전에 직접 검사하고(`inspect_file`), 한글 호출마다 제한 시간을 두고
    넘기면 우리가 띄운 한글만 종료한다(`Watchdog`).
  * pyhwpx의 `Hwp()`는 기본값으로 사용자가 열어 둔 한글에 붙는다(사용자 창을 숨기고, 열린
    문서에 끼워 넣고, 그 한글을 종료). 여기서는 늘 독립 인스턴스를 띄운다(dynamic Dispatch —
    win32com 캐시를 쓰지 않아 원본의 '첫 실행 실패 → 예열/재시도' 꼼수도 필요 없다).
  * 끼워 넣기가 실패하면 그 파일 몫으로 넣은 간지·빈 쪽까지 되돌린다(넣기 전 위치부터 문서
    끝까지 선택 삭제 → 쪽·구역 수가 원래대로 돌아옴을 확인).
  * 간지 제목의 세로 위치는 문단 위 간격(PrevSpacing)으로 잡는다. 이 값은 넣은 값의 **절반**
    만큼 띄우고, **홀수 값을 넣으면 위치가 엉뚱하게 튄다**(32000 → 정상, 32689 → 쪽 맨 아래).
    그래서 항상 '원하는 간격 × 2'(짝수)를 넣는다.
  * **문단 모양 누수**: 끼워 넣은 문서의 마지막 문단은 캐럿이 있던 문단의 남은 꼬리와 합쳐지며
    그 문단의 모양을 물려받는다. 본문 전체가 표 하나뿐인 1문단 문서는 이것만으로 표가
    통째로 밀린다(간지 뒤에 넣으면 간지 제목의 가운데 정렬·위 간격이 붙음). 그래서 끼워 넣을
    문서마다 **끝에 빈 문단을 하나 덧붙인 사본**을 만들어 넣고, 넣은 뒤 그 빈 문단을 지운다
    (`_prepare_copy` / `insert_unit`). 원본 단독 렌더와 픽셀 단위로 같아짐을 확인.
  * **머리말·꼬리말·쪽 번호 누수**: 이 셋은 구역이 바뀌어도 이어진다. 머리말이 있는 문서 뒤에
    머리말이 없는 문서를 넣으면 앞 문서의 머리말이 그대로 찍힌다. 그래서 앞에서 이어지는
    종류를 그 문서가 따로 정의하지 않을 때만 **빈 머리말·꼬리말(빠진 적용 쪽만)과 '쪽 번호
    없음'** 을 사본 첫 문단(구역·단 정의 바로 뒤)에 넣어 끊는다. 문서가 이미 가진 종류를 또
    넣으면 그 문서의 것을 덮어 버리므로 절대 겹쳐 넣지 않는다.
    단, 표가 본문 폭보다 넓은 1문단 문서(실제 소집통보문)는 같은 문단에 컨트롤 글자가 하나만
    들어가도 줄이 바뀌어 표가 다음 쪽으로 밀린다(1쪽 → 2쪽, 위치·종류 무관). 그래서 끊개를
    넣은 뒤 쪽 수가 바뀌면 다시 열어 **그 표의 첫 칸 안**에 넣는다 — 머리말·꼬리말은 칸
    안에서도 끊기고 쪽이 밀리지 않는다(실측). 쪽 번호 위치는 칸 안에 들어가지 않아 그 쪽의
    쪽 번호만 감춘다. 그래도 쪽 수가 바뀌면 원래 문서로 넣고 이어질 수 있다고 경고한다.
  * **간지는 그 문서의 첫 구역 안**에 만든다(사본 첫 문단을 구역 정의 바로 뒤에서 갈라 제목
    문단으로 쓰고, 원래 첫 문단은 '쪽 나눔 앞'으로 다음 쪽에서 시작 — `add_divider`). 따로 간지
    문서를 끼워 넣으면 간지마다 구역이 하나씩 생긴다. 같은 구역이라 용지·여백이 그 문서 첫 쪽
    그대로다. 실측: 5개 문서 모두 구역 수 그대로, 쪽 +2(간지+뒷면), 본문 쪽은 원본과 픽셀 동일.
  * 간지와 홀수 맞춤 빈 쪽은 '쪽 감추기'로 머리말·꼬리말·쪽 번호 등을 모두 감춘다.
  * **번호 이어받기**: 구역 정의의 쪽·그림·표·수식 시작 번호와 각주·미주 번호 매기기는 보통
    '앞 구역에 이어'(0)다. 단독일 땐 첫 구역이라 1부터지만 합본에선 앞 문서 번호를 잇는다 —
    실측(연구과제 14개): 캡션 <Figure 2>가 <Figure 158>이 되어 줄이 바뀌고 10쪽 → 11쪽, 원본
    1쪽이 '- 10 -'으로 찍힘. 사본 첫 구역의 0을 1로 바꿔(`restart_numbering`) 단독과 같게 센다
    → 14개 모두 쪽 수 일치. 간지 모드에선 간지·뒷면도 쪽 번호를 먹으므로 본문 첫머리에 '새
    번호로 시작'(원본 첫 쪽 번호)을 넣고, 넓은 표 문서는 표 첫 칸 안에 넣는다.
  * **한글 2010의 다시 배치**(합본 탓이 아님): 새 버전 한글이 저장한 문서를 2010으로 열면 파일에
    저장된 줄 배치를 그대로 보여 준다. 끼워 넣으면 2010이 줄을 새로 배치하는데, 줄 간격이
    100% 미만인 문단은 2010 계산으로 줄이 좁아지거나 겹친다. 원본에서 그 문단에 글자 하나만
    넣었다 지워도 합본과 픽셀 단위로 같아진다(실측) — 고칠 수 있는 쪽은 2010이다.

명령:
  hwp_worker.exe --merge-scan <job.json>   {"paths": [...]}           → mergeScan 이벤트
  hwp_worker.exe --merge      <job.json>   {"files", "output", "format", "divider", "oddStart", "workDir"}
출력은 다른 워커와 같은 NDJSON(한 줄에 JSON 하나)입니다.
"""

import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import zipfile

try:
    import win32api                     # 실행 파일 버전 읽기(pywin32)
except ImportError:                     # pragma: no cover
    win32api = None

from hwp_pageapi import (SECURITY_MODULE_NAME, CloakNewHangul, _cloak, _hangul_pids, _keep_hidden,
                         _kill, ensure_security_module)

HWP_EXTS = (".hwp", ".hwpx")
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"
HWP_SIGNATURE = b"HWP Document File"
HWP_FLAG_PASSWORD = 0x02          # FileHeader 속성(오프셋 36) bit 1: 암호
HWP_FLAG_DISTRIBUTION = 0x04      # bit 2: 배포용 문서(본문이 ViewText에 암호화돼 있음)

# 이전 작업의 결과물은 목록에 보여 주되 기본으로 체크하지 않는다. 원본 KS-Merge는 합본을
# 원본 폴더에 저장하고 폴더 안 문서를 모두 체크했기 때문에, 두 번째 실행에서 지난 합본이
# 통째로 다시 들어갔다.
MERGE_PREFIX = "(합본)"
CONVERT_PREFIX = ("(변환) ", "(변환+링크)", "변환_")   # 삽입그림 정리기의 결과(링크 걸기 결과, v1.3.1까지의 변환_ 이름 포함)

# 한글 메시지 상자 자동 응답: 확인만 있는 창은 '확인', 확인/취소는 '취소', 예/아니오(/취소)는
# '아니오'/'취소', 종료/재시도/무시는 '종료', 재시도/취소는 '취소'. 계속 진행보다 멈추고
# 실패를 돌려받는 쪽을 고른다 — 실패는 반환값으로 잡아 로그에 남긴다. 손상 파일 끼워 넣기의
# 멈춤은 이것으로 풀리지 않는다(메시지 상자가 아닌 창으로 보임) — Watchdog이 맡는다.
MESSAGE_BOX_MODE = 0x224121

# 한글 호출 제한 시간(초). 171MB 교재를 여는 데 2.1초였으니(hwp_pageapi 실측) 넉넉하다.
START_TIMEOUT = 60
OPEN_TIMEOUT = 30
SAVE_TIMEOUT = 60
DIVIDER_TIMEOUT = 30
QUIT_TIMEOUT = 15
SECONDS_PER_MB = 0.5

DIVIDER_FONT_HEIGHT = 2800        # 간지 제목 28pt (HWPUNIT, 1pt = 100)
DIVIDER_TOP_RATIO = 0.4           # 본문 영역 높이의 40% 지점 — 시각적 중심이 살짝 위
PAGE_DEF_KEYS = ("PaperWidth", "PaperHeight", "Landscape", "TopMargin", "BottomMargin",
                 "LeftMargin", "RightMargin", "HeaderLen", "FooterLen", "GutterLen", "GutterType")

# 머리말·꼬리말의 적용 쪽(HHeaderFooter.Type / 컨트롤 속성 Type): 0 양쪽, 1 짝수 쪽, 2 홀수 쪽
BOTH_PARITIES = frozenset(("odd", "even"))
TYPE_PARITIES = {0: BOTH_PARITIES, 1: frozenset(("even",)), 2: frozenset(("odd",))}
PARITIES_TYPE = {v: k for k, v in TYPE_PARITIES.items()}
PAGE_HIDING_ALL = 0x3F            # 쪽 감추기: 머리말·꼬리말·바탕쪽·테두리·배경·쪽 번호
PAGE_HIDING_PAGE_NUMBER = 0x20    # 쪽 감추기: 쪽 번호만

# 구역 정의의 시작 번호(0 = 앞 구역에 이어). 문서 단독일 때는 첫 구역이라 1부터 세지만, 합본에선
# 앞 문서의 번호를 이어받는다 — 실측: 그림 번호 <Figure 2>가 <Figure 158>이 되어 캡션 줄이 바뀌고
# 문서가 10쪽 → 11쪽으로 밀림. 쪽 번호도 원본의 1쪽이 합본에선 10쪽으로 찍힌다.
SECTION_START_KEYS = ("PageNumber", "FigureNumber", "TableNumber", "EquationNumber")
NOTE_SHAPE_KEYS = ("FootnoteShape", "EndnoteShape")   # 각주·미주 모양의 Restart: 0 = 앞 구역에 이어

_out_lock = threading.Lock()


def emit(event: str, **fields):
    """NDJSON 한 줄. 감시 스레드와 한글 스레드가 함께 쓰므로 잠금을 건다."""
    line = json.dumps({"event": event, **fields}, ensure_ascii=False).encode("utf-8") + b"\n"
    with _out_lock:
        sys.stdout.buffer.write(line)
        sys.stdout.buffer.flush()


def natural_key(name: str):
    """'2. 통보문' < '10. 결의서' 처럼 숫자는 수로 비교합니다."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def hangul_installed() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"HWPFrame.HwpObject\CLSID"):
            return True
    except OSError:
        return False


# ── 어느 한글로 합칠까 ──
# COM 등록(HWPFrame.HwpObject)은 마지막에 등록한 한글 하나만 가리킨다. 2010과 2022가 함께 깔린 PC는
# 2010이 등록돼 있어 Dispatch하면 늘 2010이 뜬다. 그런데 새 버전에서 만든 문서를 2010이 다시 배치하면
# 줄 간격 100% 미만 문단의 줄이 좁아지거나 겹친다(실측: 연구과제 4번 3쪽, 11번 2쪽 — 원본을 2010에서
# 글자 하나만 고쳐도 똑같이 됨). 그래서 더 높은 버전이 깔려 있으면 그 Hwp.exe를 '-Automation'으로
# 직접 띄우고, 실행 중 개체 테이블(ROT)에 새로 생긴 '!HwpObject.<버전>.<번호>'에 붙는다.
HANGUL_CLSID = "{2291CF00-64A1-4877-A9B4-68CFE89612D6}"
HANGUL_NAMES = {8: "2010", 9: "NEO", 10: "2018", 11: "2020", 12: "2022", 13: "2024"}
ROT_PREFIX = "!HwpObject"


def _exe_major(path: str) -> int:
    """실행 파일의 주 버전(2010 = 8, 2022 = 12). 읽지 못하면 0."""
    if not path or win32api is None:
        return 0
    try:
        return int(win32api.GetFileVersionInfo(path, "\\")["FileVersionMS"]) >> 16
    except Exception:
        return 0


def _registered_hangul_exe() -> str:
    """COM에 등록된 한글 실행 파일(LocalServer32)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{HANGUL_CLSID}\LocalServer32") as key:
            command = winreg.QueryValue(key, None)
    except OSError:
        return ""
    found = re.match(r'\s*"?([^"]+?\.exe)', command or "", re.I)
    return found.group(1) if found else ""


def _installed_hangul_exes() -> set:
    """Hnc 폴더 아래 설치된 Hwp.exe들 (2010: Hwp80\\Hwp.exe, 2018+: Office 20xx\\HOffice1xx\\Bin\\Hwp.exe).

    한글 2007(Haansoft)은 Program Files가 아니라 시스템 드라이브 바로 아래 C:\\HNC\\Hwp70\\Hwp.exe에
    설치된다(제작 PC 실측 — 제거 정보에 설치 위치가 비어 있어 MSI 구성 요소 경로로 찾았음)."""
    import glob
    found = set()
    roots = [os.path.join(r, "Hnc") for r in
             {os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles")} if r]
    roots.append(os.path.join((os.environ.get("SystemDrive") or "C:") + "\\", "HNC"))
    for root in roots:
        for pattern in ("*\\Hwp.exe", "*\\Bin\\Hwp.exe", "*\\*\\Bin\\Hwp.exe"):
            found.update(os.path.normcase(p) for p in glob.glob(os.path.join(root, pattern)))
    return found


def newest_hangul():
    """(주 버전, 직접 띄울 실행 파일). COM 등록본이 가장 높은 버전이면 실행 파일은 빈 문자열."""
    registered = _registered_hangul_exe()
    major = _exe_major(registered)
    best = max(((_exe_major(p), p) for p in _installed_hangul_exes()), default=(0, ""))
    return best if best[0] > major else (major, "")


def hangul_name(major: int) -> str:
    return HANGUL_NAMES.get(major, f"{major}.0" if major else "")


def _rot_entries(pythoncom) -> dict:
    out = {}
    try:
        table = pythoncom.GetRunningObjectTable()
        ctx = pythoncom.CreateBindCtx(0)
        for moniker in table.EnumRunning():
            try:
                out[moniker.GetDisplayName(ctx, None)] = moniker
            except Exception:
                pass
    except Exception:
        pass
    return out


# 직접 띄운 상위 버전은 자기 개체의 형식 정보를 '레지스트리에 등록된' 형식 라이브러리에서 읽는다.
# 등록은 2010의 HwpObject.tlb / HwpAutomation.tlb를 가리키고, 2022는 형식이 더 많아 번호가 밀린다
# (실측: HInsertFile 개체가 자기를 HConvertToHangul이라 소개 → 'filename을 설정할 수 없음').
# 그래서 띄우기 직전에 두 라이브러리를 HKCU(사용자 영역 — HKCR보다 우선)에 그 버전의 것으로 잠깐
# 등록하고, 붙어서 형식 정보를 한 번 받은 뒤 곧바로 원래대로 되돌린다. 한글은 처음 읽은 라이브러리를
# 계속 쓰므로 되돌린 뒤에도 맞게 동작한다(실측). 기존 HKCU 값이 있으면 그 값으로 되돌린다.
HANGUL_TYPELIBS = (("{7D2B6F3C-1D95-4E0C-BF5A-5EE564186FBC}", "HwpObject.tlb"),
                   ("{CB0895B7-BAC9-4E39-A78F-0830205FFF57}", "HwpAutomation.tlb"))


class _TypeLibOverride:
    """with 블록 동안만 한글 형식 라이브러리를 bin_dir의 것으로 HKCU에 등록."""

    def __init__(self, bin_dir: str):
        self.bin_dir = bin_dir
        self.undo = []          # (만든 키 목록 — 깊은 것부터, win32 키, 이전 값 또는 None)

    def __enter__(self):
        import pythoncom
        import winreg
        for guid, name in HANGUL_TYPELIBS:
            path = os.path.join(self.bin_dir, name)
            if not os.path.isfile(path):
                continue
            try:
                attr = pythoncom.LoadTypeLib(path).GetLibAttr()
                version = f"{attr[3]:x}.{attr[4]:x}"
            except Exception:
                continue
            parts = ["Software\\Classes\\TypeLib", guid, version, "0", "win32"]
            created = []
            for depth in range(2, len(parts) + 1):
                key = "\\".join(parts[:depth])
                try:
                    winreg.OpenKey(winreg.HKEY_CURRENT_USER, key).Close()
                except OSError:
                    created.append(key)
            win32 = "\\".join(parts)
            previous = None
            if win32 not in created:
                try:
                    previous = winreg.QueryValue(winreg.HKEY_CURRENT_USER, win32)
                except OSError:
                    previous = None
            try:
                winreg.CreateKey(winreg.HKEY_CURRENT_USER, win32).Close()
                winreg.SetValue(winreg.HKEY_CURRENT_USER, win32, winreg.REG_SZ, path)
            except OSError:
                self._restore_one(created[::-1], win32, previous)
                continue
            self.undo.append((created[::-1], win32, previous))
        return self

    @staticmethod
    def _restore_one(created, win32, previous):
        import winreg
        if previous is not None:
            try:
                winreg.SetValue(winreg.HKEY_CURRENT_USER, win32, winreg.REG_SZ, previous)
            except OSError:
                pass
        for key in created:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
            except OSError:
                pass

    def __exit__(self, *exc):
        while self.undo:
            self._restore_one(*self.undo.pop())
        return False


def _typeinfo_name(dispatch) -> str:
    try:
        return dispatch._oleobj_.GetTypeInfo().GetDocumentation(-1)[0]
    except Exception:
        return ""


def com_server_pid(unk):
    """COM 프록시 뒤에 있는 서버 프로세스의 PID(아래 16비트). 읽지 못하면 None.

    인터페이스를 표준 OBJREF로 마샬링하면 IPID의 Data2(OBJREF 오프셋 52)가 서버 PID다 — PID가
    0xFFFF를 넘으면 0xFFFF로 잘린다. 실측(한글 2010): 숨긴 자동화 한글과 사용자가 연 한글의 ROT
    항목이 각각 제 PID를 정확히 돌려줌. 마샬링 데이터는 바로 풀어(CoReleaseMarshalData) 참조가 남지 않게 한다."""
    import pythoncom
    try:
        stream = pythoncom.CreateStreamOnHGlobal()
        pythoncom.CoMarshalInterface(stream, pythoncom.IID_IUnknown, unk, 0, 0)  # MSHCTX_LOCAL, NORMAL
        stream.Seek(0, 0)
        data = stream.Read(64)
        stream.Seek(0, 0)
        pythoncom.CoReleaseMarshalData(stream)
    except Exception:
        return None
    if len(data) < 54 or struct.unpack_from("<II", data, 0) != (0x574F454D, 1):   # 'MEOW', OBJREF_STANDARD
        return None
    return struct.unpack_from("<H", data, 52)[0]


def is_server(unk, pid: int):
    """unk가 pid 프로세스의 개체인가: True / False / None(알 수 없음 — OBJREF를 못 읽었거나, PID가
    16비트를 넘어 잘린 값과 구별되지 않음)."""
    got = com_server_pid(unk)
    if got is None:
        return None
    if pid <= 0xFFFF:
        return got == pid
    return None if got in (0xFFFF, pid & 0xFFFF) else False


def created_pid(raw, created: set):
    """방금 Dispatch로 띄운 한글의 PID. 그사이 사용자가 연 한글도 새로 생겼을 수 있으므로 PID 차이가
    하나뿐일 때만 그것을 믿고, 여럿이면 COM 서버 PID로 고른다. 모르면 None(끝낼 때 Quit만 함)."""
    if len(created) == 1:
        return next(iter(created))
    got = com_server_pid(raw._oleobj_)
    matches = [p for p in created if p == got or (p > 0xFFFF and got in (0xFFFF, p & 0xFFFF))]
    return matches[0] if len(matches) == 1 else None


def _attach_newer(exe: str, timeout: float):
    """exe를 '-Automation'으로 띄워 ROT에 새로 생긴 항목에 붙는다 → (자동화 객체, Popen). 실패하면 예외.

    사용자가 그사이 연 한글도 ROT에 '!HwpObject.80.n'으로 올라온다(실측 — 번호는 PID가 아니라 차례).
    그래서 새 항목마다 서버 PID를 확인해 우리가 띄운 프로세스의 것에만 붙는다 — 사용자의 한글에 붙으면
    그 문서를 닫고(Clear) 끝내 버린다. PID를 확인할 수 없을 때만 예전처럼 처음 나타난 항목에 붙는다."""
    import pythoncom
    import win32com.client.dynamic

    known = set(_rot_entries(pythoncom))
    with _TypeLibOverride(os.path.dirname(exe)):
        proc = subprocess.Popen([exe, "-Automation"])
        try:
            deadline = time.time() + timeout
            table = pythoncom.GetRunningObjectTable()
            others = set()                      # 다른 프로세스의 항목(사용자가 연 한글)
            obj = None
            while obj is None:
                if proc.poll() is not None:
                    raise RuntimeError("한글이 바로 종료됨")
                if time.time() > deadline:
                    raise TimeoutError("한글 자동화 개체가 나타나지 않음")
                fresh = {name: mk for name, mk in _rot_entries(pythoncom).items()
                         if name.startswith(ROT_PREFIX) and name not in known and name not in others}
                unknown = None
                for name in sorted(fresh):
                    try:
                        candidate = table.GetObject(fresh[name])
                    except Exception:
                        continue
                    mine = is_server(candidate, proc.pid)
                    if mine:
                        obj = candidate
                        break
                    if mine is False:
                        others.add(name)
                    elif unknown is None:
                        unknown = candidate
                if obj is None and unknown is not None:
                    obj = unknown
                if obj is None:
                    time.sleep(0.3)
            raw = win32com.client.dynamic.Dispatch(obj.QueryInterface(pythoncom.IID_IDispatch))
            # 등록을 되돌리기 전에 형식 정보를 받아 두고(한글이 라이브러리를 읽음) 맞는지 확인한다.
            for name in ("HInsertFile", "HParaShape"):
                got = _typeinfo_name(getattr(raw.HParameterSet, name))
                if got != name:
                    raise RuntimeError(f"형식 정보 불일치: {name} → {got}")
        except BaseException:
            _kill(proc.pid)
            raise
    return raw, proc


def start_hangul(timeout: float):
    """독립 한글 인스턴스를 띄워 (자동화 객체, PID 또는 None, 주 버전)을 돌려준다.

    더 높은 버전이 깔려 있으면 그것을 직접 띄워 ROT로 붙고, 안 되면 그 프로세스를 끝내고
    COM 등록본(Dispatch)으로 물러선다. 사용자가 열어 둔 한글은 ROT에 이미 있으므로 띄우기 전
    목록과 비교해 새로 생긴 항목에만 붙는다."""
    import win32com.client.dynamic

    major, exe = newest_hangul()
    if exe:
        try:
            raw, proc = _attach_newer(exe, timeout)
            return raw, proc.pid, major
        except Exception:
            major = _exe_major(_registered_hangul_exe())
    before = _hangul_pids()
    raw = win32com.client.dynamic.Dispatch("HWPFrame.HwpObject")
    return raw, created_pid(raw, _hangul_pids() - before), major


def _megabytes(path: str) -> float:
    try:
        return os.path.getsize(path) / (1024 * 1024)
    except OSError:
        return 0.0


# ─────────────────────────────────────────
# 파일 검사 (한글 없이)
# ─────────────────────────────────────────

def inspect_file(path: str) -> dict:
    """한글에 넘기기 전에 문서를 직접 검사합니다.

    status: ok | encrypted | broken | notHwp | empty | unreadable
    ok가 아닌 파일은 한글이 멈추거나(손상·암호 입력 창) 열지 못하므로 합치지 않습니다."""
    name = os.path.basename(path)
    info = {
        "path": path,
        "name": name,
        "title": os.path.splitext(name)[0],
        "folder": os.path.dirname(path),
        "size": 0,
        "format": os.path.splitext(name)[1].lower().lstrip("."),
        "status": "ok",
        "message": "",
        "distribution": False,
        "previous": "merge" if name.startswith(MERGE_PREFIX)
        else "convert" if name.startswith(CONVERT_PREFIX) else None,
    }

    def bad(status, message):
        info["status"], info["message"] = status, message
        return info

    try:
        info["size"] = os.path.getsize(path)
        if info["size"] == 0:
            return bad("empty", "빈 파일입니다")
        with open(path, "rb") as fp:
            magic = fp.read(8)
    except PermissionError:
        return bad("unreadable", "다른 프로그램이 잠가 두어 읽을 수 없습니다")
    except OSError as e:
        return bad("unreadable", f"읽을 수 없습니다 ({e.strerror or e})")

    if magic == OLE_MAGIC:
        info["format"] = "hwp"
        return _inspect_ole(path, info, bad)
    if magic.startswith(ZIP_MAGIC):
        info["format"] = "hwpx"
        return _inspect_hwpx(path, info, bad)
    return bad("notHwp", "한글 문서가 아닙니다 (이름만 hwp)")


def _inspect_ole(path, info, bad):
    import olefile
    try:
        with olefile.OleFileIO(path) as ole:
            if not ole.exists("FileHeader"):
                return bad("notHwp", "한글 문서가 아닙니다")
            header = ole.openstream("FileHeader").read()
            if not header.startswith(HWP_SIGNATURE):
                return bad("broken", "문서 머리글이 손상됐습니다")
            flags = struct.unpack_from("<I", header, 36)[0] if len(header) >= 40 else 0
            if flags & HWP_FLAG_PASSWORD:
                return bad("encrypted", "암호가 걸린 문서입니다 — 한글에서 암호를 해제한 뒤 넣으세요")
            info["distribution"] = bool(flags & HWP_FLAG_DISTRIBUTION)
            if not ole.exists("DocInfo") or not (
                    ole.exists("BodyText/Section0") or ole.exists("ViewText/Section0")):
                return bad("broken", "본문이 없습니다 (손상)")
            # 끝이 잘린 파일은 머리글만 멀쩡하고 뒤쪽 스트림이 모자란다. 선언된 길이만큼
            # 실제로 읽히는지 모두 확인한다(100MB 문서도 1초 안팎).
            for entry in ole.listdir(streams=True, storages=False):
                if len(ole.openstream(entry).read()) != ole.get_size(entry):
                    return bad("broken", "파일 끝이 잘려 있습니다 (손상)")
    except Exception as e:
        return bad("broken", f"손상된 파일입니다 ({type(e).__name__})")
    return info


def _inspect_hwpx(path, info, bad):
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if not any(n.startswith("Contents/section") for n in names):
                return bad("notHwp", "한글 문서가 아닙니다 (zip 파일)")
            manifest = zf.read("META-INF/manifest.xml") if "META-INF/manifest.xml" in names else b""
            if b"encryption-data" in manifest:
                return bad("encrypted", "암호가 걸린 문서입니다 — 한글에서 암호를 해제한 뒤 넣으세요")
            broken_member = zf.testzip()
            if broken_member:
                return bad("broken", f"압축이 손상됐습니다 ({broken_member})")
    except Exception as e:
        return bad("broken", f"손상된 파일입니다 ({type(e).__name__})")
    return info


def _is_hidden(path: str) -> bool:
    try:
        return bool(os.stat(path).st_file_attributes & 0x2)      # FILE_ATTRIBUTE_HIDDEN
    except (OSError, AttributeError):
        return False


def scan(paths: list) -> list:
    """드롭된 경로들을 합칠 문서 목록으로 펼칩니다.

    폴더는 **바로 아래 문서만** 읽습니다(하위 폴더에는 보통 옛 원고·초안이 있다 — 실제 작업
    폴더의 '원고/'가 그렇다). 폴더 안 문서와, 함께 드롭된 낱개 파일 묶음은 각각 이름의
    숫자 순으로 정렬합니다. 숨김 파일은 건너뜁니다."""
    out, seen, loose = [], set(), []

    def add(p):
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            out.append(inspect_file(os.path.abspath(p)))

    def flush_loose():
        for p in sorted(loose, key=lambda q: natural_key(os.path.basename(q))):
            add(p)
        loose.clear()

    for raw in paths:
        p = os.path.abspath(str(raw))
        if os.path.isdir(p):
            flush_loose()
            try:
                names = os.listdir(p)
            except OSError:
                continue
            found = [os.path.join(p, n) for n in names if n.lower().endswith(HWP_EXTS)]
            found = [q for q in found if os.path.isfile(q) and not _is_hidden(q)]
            for q in sorted(found, key=lambda q: natural_key(os.path.basename(q))):
                add(q)
        elif os.path.isfile(p) and p.lower().endswith(HWP_EXTS):
            loose.append(p)
    flush_loose()
    return out


# ─────────────────────────────────────────
# 한글 자동화
# ─────────────────────────────────────────

class Watchdog:
    """한글 호출마다 마감 시각을 걸어 두고, 넘기면 메인 스레드가 한글을 종료합니다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._deadline = None
        self._step = None
        self.pid = None
        self.abandoned = False

    def begin(self, seconds: float, **step):
        with self._lock:
            self._deadline = time.monotonic() + seconds
            self._step = dict(step, seconds=int(round(seconds)))

    def end(self):
        with self._lock:
            self._deadline = None
            self._step = None

    def current(self):
        """지금 마감이 걸린 단계(없으면 None)."""
        with self._lock:
            return self._step

    def expired(self):
        with self._lock:
            if self._deadline is not None and time.monotonic() > self._deadline:
                return self._step
        return None


class Hangul:
    """한글 자동화 객체의 얇은 포장. 반환값을 bool로 정리해 돌려줍니다."""

    def __init__(self, hwp, pid=None):
        self.hwp = hwp
        self.pid = pid                  # 우리가 띄운 한글(모르면 None — 창 숨기기는 건너뜀)

    def keep_hidden(self):
        """한글 창이 다시 떠 있으면 투명하게 한 뒤 숨긴다(창 목록만 보므로 1ms 남짓).

        실측(2010): 시작하며 한 번 뜬 창을 숨기면 그 뒤 열기·비우기·끼워 넣기로는 다시 뜨지
        않았고, 2022(직접 실행)는 아예 뜨지 않았다. 합본은 창이 보여도 빨라지지 않았으므로
        (14개 보고서 38.3초 → 39.2초) 기다리지 않고 볼 때만 확인한다."""
        _keep_hidden(self.hwp, self.pid)

    def run(self, action: str):
        self.hwp.HAction.Run(action)

    def pages(self) -> int:
        return int(self.hwp.PageCount)

    def clear(self):
        self.hwp.Clear(1)                       # 1 = 저장하지 않고 버림

    def open(self, path: str) -> bool:
        ok = bool(self.hwp.Open(path, "", "forceopen:true"))
        self.keep_hidden()
        return ok

    def save_as(self, path: str, fmt: str) -> bool:
        return bool(self.hwp.SaveAs(path, fmt, ""))

    def insert_file(self, path: str) -> bool:
        pset = self.hwp.HParameterSet.HInsertFile
        self.hwp.HAction.GetDefault("InsertFile", pset.HSet)
        pset.FileName = path
        pset.KeepSection = 1
        pset.KeepCharshape = 1
        pset.KeepParashape = 1
        pset.KeepStyle = 1
        return bool(self.hwp.HAction.Execute("InsertFile", pset.HSet))

    def page_def(self) -> dict:
        """캐럿이 있는 구역의 용지 설정(HWPUNIT)."""
        pset = self.hwp.HParameterSet.HSecDef
        self.hwp.HAction.GetDefault("PageSetup", pset.HSet)
        return {k: int(getattr(pset.PageDef, k)) for k in PAGE_DEF_KEYS}

    def end_mark(self):
        """문서 끝 위치. 끼워 넣기가 실패하면 여기까지 되돌린다."""
        self.run("MoveDocEnd")
        return tuple(self.hwp.GetPos())

    def numbers(self, mark, start: int, end: int) -> dict:
        """합본의 start·end번째 쪽에 찍히는 한글 쪽번호 {startNumber, endNumber}. 못 읽으면 빈 dict.

        문서마다 쪽번호가 새로 시작하므로 '합본의 몇 번째 쪽'만으로는 한글에서 찾기 어렵다(로그의 쪽 칩).
        mark = 이 문서를 넣기 직전의 문서 끝(None = 첫 문서). 캐럿은 읽기 전 자리로 되돌린다."""
        try:
            info = self.hwp.XHwpDocuments.Active_XHwpDocument.XHwpDocumentInfo
            back = tuple(self.hwp.GetPos())
            try:
                self.hwp.SetPos(*(mark or (0, 0, 0)))
                for _ in range(4):                      # 빈 쪽·간지를 지나 이 문서의 첫 쪽까지
                    if int(info.CurrentPage) + 1 >= start:
                        break
                    self.run("MovePageDown")
                if int(info.CurrentPage) + 1 != start:
                    return {}
                first = int(self.hwp.KeyIndicator()[3])
                self.run("MoveDocEnd")
                if int(info.CurrentPage) + 1 != end:
                    return {}
                return {"startNumber": first, "endNumber": int(self.hwp.KeyIndicator()[3])}
            finally:
                self.hwp.SetPos(*back)
        except Exception:
            return {}

    def rollback(self, mark):
        self.hwp.SetPos(*mark)
        self.run("MoveSelDocEnd")
        self.run("Delete")
        self.run("Cancel")
        self.run("MoveDocEnd")

    def hide_page_furniture(self, fields: int = PAGE_HIDING_ALL) -> bool:
        """캐럿이 있는 쪽의 머리말·꼬리말·바탕쪽·테두리·배경·쪽 번호를 감춘다(쪽 감추기)."""
        pset = self.hwp.HParameterSet.HPageHiding
        self.hwp.HAction.GetDefault("PageHiding", pset.HSet)
        pset.Fields = fields
        return bool(self.hwp.HAction.Execute("PageHiding", pset.HSet))

    def blank_page(self):
        """양면 인쇄용 빈 쪽. 앞 문서 구역에 속하므로 머리말·꼬리말·쪽 번호 등을 감춘다."""
        self.run("MoveDocEnd")
        self.run("BreakPage")
        self.hide_page_furniture()
        self.run("MoveDocEnd")

    def page_furniture(self) -> dict:
        """열린 문서가 스스로 정의한 머리말·꼬리말(적용 쪽)과 쪽 번호, 그리고 첫 문단에서
        구역·단 정의(secd/cold) 바로 뒤 글자 위치(`at`) — 끊개를 넣을 자리."""
        out = {"head": frozenset(), "foot": frozenset(), "pgnp": False, "at": 0}
        ctrl = self.hwp.HeadCtrl
        while ctrl is not None:
            cid = str(ctrl.CtrlID).strip()
            if cid in ("head", "foot"):
                try:
                    kind = int(ctrl.Properties.Item("Type"))
                except Exception:
                    kind = 0
                out[cid] = out[cid] | TYPE_PARITIES.get(kind, BOTH_PARITIES)
            elif cid == "pgnp":
                out["pgnp"] = True
            elif cid in ("secd", "cold"):
                try:
                    anchor = ctrl.GetAnchorPos(0)
                    where = (int(anchor.Item("List")), int(anchor.Item("Para")), int(anchor.Item("Pos")))
                except Exception:
                    where = None
                if where == (0, 0, out["at"]):
                    out["at"] += 8              # 확장 컨트롤은 본문에서 8글자를 차지한다
            ctrl = ctrl.Next
        return out

    def add_stoppers(self, need: dict, at: int = 0, cell=None) -> bool:
        """앞 문서에서 이어지는 머리말·꼬리말·쪽 번호를 끊는 빈 컨트롤을 넣는다.

        보통은 첫 문단의 구역·단 정의 바로 뒤(`at`)에 넣는다 — 맨 앞(0)에 넣으면 문서가 깨진다.
        `cell`(첫 표 첫 칸의 목록 번호)이 주어지면 그 칸 안에 넣는다. 쪽 번호 위치 컨트롤은
        칸 안에 들어가지 않으므로 대신 그 쪽의 쪽 번호만 감춘다."""
        where = (cell, 0, 0) if cell is not None else (0, 0, at)
        for kind in ("head", "foot"):
            kind_type = need.get(kind)
            if kind_type is None:
                continue
            self.hwp.SetPos(*where)
            pset = self.hwp.HParameterSet.HHeaderFooter
            self.hwp.HAction.GetDefault("HeaderFooter", pset.HSet)
            pset.HSet.SetItem("HeaderFooterCtrlType", 1 if kind == "foot" else 0)
            pset.HSet.SetItem("Type", kind_type)
            if not self.hwp.HAction.Execute("HeaderFooter", pset.HSet):
                return False
            self.run("CloseEx")                 # 머리말 편집 상태에서 본문으로
        if need.get("pgnp"):
            self.hwp.SetPos(*where)
            if cell is not None:
                return self.hide_page_furniture(PAGE_HIDING_PAGE_NUMBER)
            pset = self.hwp.HParameterSet.HPageNumPos
            self.hwp.HAction.GetDefault("PageNumPos", pset.HSet)
            pset.DrawPos = 0                    # 쪽 번호 없음
            if not self.hwp.HAction.Execute("PageNumPos", pset.HSet):
                return False
        return True

    def first_cell(self, para: int = 0):
        """본문 para번째 문단에 놓인 (첫) 표의 첫 칸 목록 번호. 그 문단에 표가 없으면 None."""
        ctrl = self.hwp.HeadCtrl
        while ctrl is not None:
            if str(ctrl.CtrlID).strip() == "tbl":
                anchor = ctrl.GetAnchorPos(0)
                if (int(anchor.Item("List")), int(anchor.Item("Para"))) != (0, para):
                    return None
                self.hwp.SetPosBySet(anchor)
                self.hwp.FindCtrl()
                self.run("ShapeObjTableSelCell")
                self.run("Cancel")
                cell = int(self.hwp.GetPos()[0])
                return cell or None
            ctrl = ctrl.Next
        return None

    def first_printed_page(self) -> int:
        """문서 첫 쪽에 찍히는 쪽 번호(새 번호로 시작 반영)."""
        self.run("MoveDocBegin")
        try:
            return int(self.hwp.KeyIndicator()[3]) or 1
        except Exception:
            return 1

    def restart_numbering(self) -> bool:
        """첫 구역의 '앞 구역에 이어' 번호(쪽·그림·표·수식, 각주·미주)를 그 구역부터 새로 센다.

        문서 단독일 때와 같은 번호가 되므로 단독 레이아웃은 그대로다. 합본에서 앞 문서의 번호를
        이어받지 않게 한다. 바꾼 뒤 다시 읽어 확인한다."""
        ctrl = self.hwp.HeadCtrl
        while ctrl is not None and str(ctrl.CtrlID).strip() != "secd":
            ctrl = ctrl.Next
        if ctrl is None:
            return False
        pset = ctrl.Properties
        want = {}
        for key in SECTION_START_KEYS:
            if pset.ItemExist(key) and int(pset.Item(key)) == 0:
                pset.SetItem(key, 1)
                want[key] = 1
        for key in NOTE_SHAPE_KEYS:
            note = pset.Item(key) if pset.ItemExist(key) else None
            if note is not None and note.ItemExist("Restart") and int(note.Item("Restart")) == 0:
                note.SetItem("Restart", 1)
                pset.SetItem(key, note)
                want[key] = 1
        if not want:
            return True
        ctrl.Properties = pset
        check = ctrl.Properties
        for key in want:
            got = check.Item(key)
            if key in NOTE_SHAPE_KEYS:
                got = got.Item("Restart")
            if int(got) != 1:
                return False
        return True

    def _new_page_number(self, where: tuple, number: int) -> bool:
        """캐럿 자리에 '새 번호로 시작'(쪽 번호)을 넣는다."""
        self.hwp.SetPos(*where)
        pset = self.hwp.HParameterSet.HAutoNum
        self.hwp.HAction.GetDefault("NewNumber", pset.HSet)
        pset.NumType = 0                        # 0 = 쪽 번호
        pset.NewNumber = number
        return bool(self.hwp.HAction.Execute("NewNumber", pset.HSet))

    def add_tail_paragraph(self):
        """끼워 넣은 뒤 지울 빈 문단을 문서 끝에 덧붙인다(문단 모양 누수 막이)."""
        self.run("MoveDocEnd")
        self.run("BreakPara")

    def _top_controls(self, para: int):
        """본문(목록 0)의 para번째 문단에 붙은 컨트롤 (컨트롤, 글자 위치) — 문서 순서."""
        out = []
        ctrl = self.hwp.HeadCtrl
        while ctrl is not None:
            try:
                anchor = ctrl.GetAnchorPos(0)
                where = (int(anchor.Item("List")), int(anchor.Item("Para")), int(anchor.Item("Pos")))
            except Exception:
                where = None
            if where and where[:2] == (0, para):
                out.append((ctrl, where[2]))
            ctrl = ctrl.Next
        return out

    def _paragraph_shape(self, **values):
        pset = self.hwp.HParameterSet.HParaShape
        self.hwp.HAction.GetDefault("ParagraphShape", pset.HSet)
        for key, value in values.items():
            setattr(pset, key, value)
        self.hwp.HAction.Execute("ParagraphShape", pset.HSet)

    def add_divider(self, title: str, page_def: dict, at: int, blank_back: bool,
                    first_page: int = 1) -> int:
        """열린 문서의 첫머리, **그 문서의 첫 구역 안에** 간지 쪽을 만든다. 늘어난 쪽 수를 돌려준다.

        첫 문단을 구역·단 정의(secd/cold) 바로 뒤에서 문단 나누기로 가른다. 앞쪽(정의만 남은
        빈 문단)이 간지 제목 문단이 되고, 뒤쪽은 원래 첫 문단 그대로 '쪽 나눔 앞'만 켜서 다음
        쪽에서 시작한다 — 같은 구역이라 용지·여백·바탕쪽이 그 문서 첫 쪽 그대로이고 새 구역이
        생기지 않는다.

        실측: 첫 문단에 '글자처럼 취급'이 아닌 개체(표지의 떠 있는 표 등)가 있으면 캐럿이 그
        앞에 서지 못해(16 → 24로 밀림) 개체가 간지 쪽에 남는다 — 잠깐 글자처럼 취급으로 바꿔
        가른 뒤 원래 속성을 되돌린다(원본과 픽셀 단위로 같음). 머리말·꼬리말·쪽 번호 위치처럼
        글자처럼 취급이 없는 컨트롤 앞에도 캐럿이 서지 못한다 — 그런 것은 간지 문단에 남는데,
        머리말 등은 놓인 쪽부터 적용되므로 본문 쪽에도 그대로 나온다(간지 쪽은 감추기로 가림).
        쪽 나누기(BreakPage)로 가르면 원래 첫 문단이 빈 줄일 때 그 줄이 사라져 본문이 줄
        높이만큼 올라간다(1pt 빈 줄 → 0.5mm) — 그래서 문단 나누기 + 쪽 나눔 앞.
        """
        before = self.pages()
        self.run("MoveDocBegin")
        reachable = int(self.hwp.GetPos()[2])
        floating = {}                           # 원래 위치 → 원래 속성 (가른 뒤 되돌린다)
        for ctrl, pos in self._top_controls(0):
            if at <= pos < reachable and str(ctrl.CtrlID).strip() not in ("secd", "cold"):
                try:
                    inline_now = ctrl.Properties.Item("TreatAsChar")
                except Exception:
                    inline_now = None
                if inline_now is None or int(inline_now):
                    continue                    # 글자처럼 취급이 없는 컨트롤(머리말 등)
                original = ctrl.Properties
                inline = ctrl.Properties
                inline.SetItem("TreatAsChar", 1)
                ctrl.Properties = inline
                floating[pos] = original

        def restore(para: int, shift: int) -> None:
            for ctrl, pos in self._top_controls(para):
                original = floating.get(pos + shift)
                if original is not None:
                    ctrl.Properties = original

        self.hwp.SetPos(0, 0, at)
        where = tuple(int(v) for v in self.hwp.GetPos())
        split = where[2]
        if where[:2] != (0, 0) or (floating and split > min(floating)):
            restore(0, 0)
            raise RuntimeError("간지를 넣을 자리에 캐럿을 둘 수 없습니다")
        self.run("BreakPara")
        restore(1, split)                       # 가른 자리 뒤의 글자는 새 문단에서 split만큼 앞당겨짐
        self.hwp.SetPos(0, 1, 0)
        self._paragraph_shape(PagebreakBefore=1)

        # 제목 문단: 본문 첫 문단의 스타일(개요 번호 등)·여백을 물려받지 않게 바탕글로 돌린 뒤.
        self.hwp.SetPos(0, 0, split)
        style = self.hwp.HParameterSet.HStyle
        self.hwp.HAction.GetDefault("Style", style.HSet)
        style.Apply = 0
        self.hwp.HAction.Execute("Style", style.HSet)
        landscape = page_def.get("Landscape", 0)
        height = page_def["PaperWidth"] if landscape else page_def["PaperHeight"]
        body = (height - page_def["TopMargin"] - page_def["BottomMargin"]
                - page_def["HeaderLen"] - page_def["FooterLen"])
        offset = max(0, int(body * DIVIDER_TOP_RATIO) - DIVIDER_FONT_HEIGHT)
        self._paragraph_shape(AlignType=3, LeftMargin=0, RightMargin=0, Indentation=0,
                              NextSpacing=0, PagebreakBefore=0,
                              PrevSpacing=offset * 2)   # 넣은 값의 절반만큼 띄움 — 늘 짝수로
        char = self.hwp.HParameterSet.HCharShape
        self.hwp.HAction.GetDefault("CharShape", char.HSet)
        char.Height = DIVIDER_FONT_HEIGHT
        char.Bold = 1
        self.hwp.HAction.Execute("CharShape", char.HSet)
        text = self.hwp.HParameterSet.HInsertText
        self.hwp.HAction.GetDefault("InsertText", text.HSet)
        text.Text = title
        self.hwp.HAction.Execute("InsertText", text.HSet)
        self.hide_page_furniture()

        if blank_back:                          # 간지 뒷면: 빈 문단 하나가 한 쪽을 차지
            self.run("BreakPara")
            self._paragraph_shape(PrevSpacing=0, PagebreakBefore=1)
            self.hide_page_furniture()

        # 간지·뒷면도 이 구역의 쪽이라 쪽 번호를 하나씩 먹는다 — 본문 첫머리에서 원본 첫 쪽
        # 번호로 새로 시작한다. 본문 폭보다 넓은 표가 첫 문단이면 컨트롤 글자 하나에 표가 다음
        # 쪽으로 밀리므로(소집통보문), 그때는 되돌리고 그 표의 첫 칸 안에 넣는다(실측: 밀리지 않고
        # 본문 쪽 번호가 1로 찍힘).
        content = 2 if blank_back else 1
        pages = self.pages()
        if not self._new_page_number((0, content, 0), first_page) or self.pages() != pages:
            self.run("Undo")
            if self.pages() != pages:
                raise RuntimeError("간지 뒤 쪽 번호를 맞추지 못했습니다")
            cell = self.first_cell(content)
            if cell is None or not self._new_page_number((cell, 0, 0), first_page) \
                    or self.pages() != pages:
                raise RuntimeError("간지 뒤 쪽 번호를 맞추지 못했습니다")
        return self.pages() - before


def _stoppers_needed(active: dict, own: dict) -> dict:
    """앞에서 이어지는 머리말·꼬리말·쪽 번호 중 이 문서가 스스로 덮지 않는 것.

    빠진 적용 쪽만 끊는다 — 문서가 이미 가진 종류를 또 넣으면 그 문서의 것을 덮어 버린다."""
    need = {}
    for kind in ("head", "foot"):
        missing = frozenset(active[kind] - own[kind])
        if missing:
            need[kind] = PARITIES_TYPE[missing]
    if active["pgnp"] and not own["pgnp"]:
        need["pgnp"] = True
    return need


def _after(active: dict, own: dict, stopped: bool, in_cell: bool) -> dict:
    """이 문서를 넣은 뒤 다음 문서로 이어지는 머리말·꼬리말·쪽 번호.

    칸 안에 넣은 끊개는 머리말·꼬리말은 끊지만 쪽 번호는 그 쪽에서만 감추므로 이어진다."""
    if not stopped:
        return {"head": own["head"] | active["head"], "foot": own["foot"] | active["foot"],
                "pgnp": own["pgnp"] or active["pgnp"]}
    return {"head": own["head"], "foot": own["foot"],
            "pgnp": own["pgnp"] or (in_cell and active["pgnp"])}


# ─────────────────────────────────────────
# 삽입그림 정리 (합치기 전에 문서마다)
# ─────────────────────────────────────────
# 합본 뒤 한 번에 정리하지 않고 원본마다 먼저 정리한다: 문서 하나가 실패해도 그 문서만 원본으로
# 넣으면 되고, 합본기의 쪽 수 확인이 정리된 문서로 이뤄지며, 정리기는 따로 만들어진 실제 문서로
# 검증돼 있다(합본은 한글이 그림 번호를 다시 매긴, 구역이 수십 개인 새 형태의 문서다).
# 정리는 같은 exe를 하위 프로세스로 돌린다 — 제한 시간을 두고 격리하며(한 문서가 멈추거나
# 죽어도 합치기는 계속), 쪽 번호를 한글에게 묻는 단계는 건너뛴다(합본 로그에는 필요 없음).
CLEAN_MODES = {"selective": ("selective", False), "all": ("all", True)}
CLEAN_TIMEOUT = 180            # 문서 하나 기본(초)
CLEAN_SECONDS_PER_MB = 10      # + MB당
NO_IMAGES = "문서에 그림이 없어"


def _worker_command() -> list:
    """이 워커 자신을 실행하는 명령(빌드된 exe 또는 개발 중 파이썬 스크립트)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "hwp_worker.py")]


def _kill_tree(pid: int):
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        _kill(pid)


def _issue(text: str, data: dict = None) -> dict:
    """확인할 그림 한 줄: {text, page?, physicalPage?, …} — 쪽 필드는 정리 워커의 것 그대로(_page_fields)."""
    keep = ("page", "physicalPage", "pages", "physicalPages", "pageApprox")
    return {"text": text, **{k: data[k] for k in keep if data and k in data}}


def clean_file(path: str, output: str, mode: str, size_adjust: bool, timeout: float) -> dict:
    """문서 하나의 삽입그림을 정리해 output에 쓴다. 결과 요약을 돌려준다.

    ok=True면 output을 합본에 쓴다. issues는 사용자가 확인해야 할 그림(실패·회전 유지)."""
    result = {"ok": False, "converted": 0, "failed": 0, "rotated": 0, "sized": 0, "wrapped": 0,
              "noImages": False, "issues": [], "message": ""}
    cmd = _worker_command() + ["--input", path, "--output", output, "--mode", mode]
    if size_adjust:
        cmd.append("--size-adjust")
    env = dict(os.environ, KSW_NO_EXACT_PAGES="1", PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        result["message"] = f"정리 도구를 실행하지 못함: {e}"
        return result
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        try:
            proc.communicate(timeout=10)
        except Exception:
            pass
        result["message"] = f"{int(timeout)}초 안에 끝나지 않음"
        return result

    done, errors = False, []
    for line in out.decode("utf-8", "replace").splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        event = data.get("event")
        if event == "progress":
            if data.get("success"):
                result["converted"] += 1
            else:
                result["failed"] += 1
                result["issues"].append(_issue(f"{data.get('name', '')}: {data.get('message') or '변환 실패'}", data))
        elif event == "rotate" and not data.get("success"):
            result["issues"].append(_issue(f"{data.get('name', '')}: {data.get('message', '회전 그대로 둠')}", data))
        elif event == "rotateDone":
            result["rotated"] = int(data.get("fixed") or 0)
        elif event == "sizeDone":
            result["sized"] = int(data.get("adjusted") or 0)
        elif event == "wrap":
            result["wrapped"] += 1
        elif event == "done":
            done = True
        elif event == "error":
            message = str(data.get("error") or "")
            if message.startswith(NO_IMAGES):
                result["noImages"] = True
            else:
                errors.append(message.splitlines()[0])
    if result["noImages"]:
        return result
    if done and os.path.isfile(output) and os.path.getsize(output) > 0:
        result["ok"] = True
        result["issues"].extend(_issue(e) for e in errors)          # 회전 기록 실패 등 — 결과는 쓰되 알린다
    else:
        result["message"] = errors[0] if errors else "정리 결과 파일이 만들어지지 않음"
    return result


def clean_all(files: list, work_dir: str, clean: str, step_total: int) -> dict:
    """합칠 문서마다 삽입그림을 정리한다 → {문서 번호: 정리본 경로}. 실패한 문서는 빠진다(원본 사용)."""
    mode, size_adjust = CLEAN_MODES[clean]
    sources = {}
    count = len(files)
    for i, path in enumerate(files):
        name = os.path.basename(path)
        emit("step", done=i, total=step_total, label=f"그림 정리 {i + 1}/{count}")
        if inspect_file(path)["status"] != "ok":
            continue                            # 합치기 단계에서 사유와 함께 제외된다
        ext = os.path.splitext(path)[1].lower() or ".hwp"
        output = os.path.join(work_dir, f"clean_{i:03d}{ext}")
        timeout = CLEAN_TIMEOUT + _megabytes(path) * CLEAN_SECONDS_PER_MB
        got = clean_file(path, output, mode, size_adjust, timeout)
        if got["ok"] and got["converted"] + got["rotated"] + got["wrapped"] > 0:
            sources[i] = output
        emit("clean", index=i, name=name, **got)
    return sources


def _merge_session(job: dict, watch: Watchdog, result: dict):
    """한글 스레드. 모든 COM 호출은 이 스레드 안에서만 한다."""
    import pythoncom
    import win32com.client.dynamic

    files = [os.path.abspath(p) for p in job.get("files") or []]
    output = os.path.abspath(job["output"])
    fmt = "HWPX" if str(job.get("format", "hwp")).lower() == "hwpx" else "HWP"
    use_divider = bool(job.get("divider"))
    odd_start = bool(job.get("oddStart"))
    work_dir = job.get("workDir") or os.path.dirname(output)
    os.makedirs(work_dir, exist_ok=True)
    count = len(files)
    sources = job.get("_sources") or {}        # 문서 번호 → 삽입그림을 정리한 사본
    base = int(job.get("_stepBase") or 0)      # 앞서 끝난 정리 단계 수(진행률 이어서)

    progress = {"done": base, "total": base + count * 2 + 1}

    def step(label):
        progress["done"] += 1
        emit("step", done=progress["done"], total=progress["total"], label=label)

    def file_timeout(path):
        return OPEN_TIMEOUT + _megabytes(path) * SECONDS_PER_MB

    pythoncom.CoInitialize()
    hangul = None
    try:
        emit("step", done=base, total=progress["total"], label="한글 실행 중")
        watch.begin(START_TIMEOUT, step="start")
        # 한글 2010은 Dispatch 도중에 창을 스스로 띄운다 — 만들어지는 즉시 투명하게 해 두고
        # (완전 투명 + 작업 표시줄 제외), 돌아오자마자 숨긴다.
        with CloakNewHangul():
            raw, pid, major = start_hangul(START_TIMEOUT - 5)
            try:
                raw.XHwpWindows.Item(0).Visible = False
            except Exception:
                pass
        if pid:
            _cloak(pid)
            watch.pid = pid
            emit("hwpPid", pid=pid)
        if major:
            emit("engine", major=major, name=hangul_name(major))
        try:
            raw.RegisterModule("FilePathCheckDLL", SECURITY_MODULE_NAME)
        except Exception:
            pass
        try:
            raw.XHwpWindows.Item(0).Visible = False
        except Exception:
            pass
        try:
            raw.SetMessageBoxMode(MESSAGE_BOX_MODE)
        except Exception:
            pass
        watch.end()
        hangul = Hangul(raw, pid)
        hangul.keep_hidden()

        # ── 1. 문서 확인 + 끼워 넣을 사본 준비 ──
        # 직접 검사한 뒤 한글로 열어 쪽 수·첫 쪽 용지를 읽고, 그 자리에서 사본을 만든다:
        # 간지(그 문서의 첫 구역 안) + 앞에서 이어지는 머리말 등을 끊는 빈 컨트롤 + 끝 빈 문단
        # (넣은 뒤 지움). 고친 뒤 쪽 수가 기대와 다르면 다시 열어 다음 방법으로 물러선다.
        want_extra = (2 if odd_start else 1) if use_divider else 0
        infos, prepared, used = {}, {}, {}
        active = {"head": frozenset(), "foot": frozenset(), "pgnp": False}
        for i, path in enumerate(files):
            name = os.path.basename(path)
            where = {"index": i, "path": path, "name": name}
            checked = inspect_file(path)
            if checked["status"] != "ok":
                emit("check", ok=False, message=checked["message"], **where)
                step(f"문서 확인 {i + 1}/{count}")
                continue
            watch.begin(file_timeout(path), step="open", **where)
            opened = hangul.open(path)
            if not opened:
                hangul.clear()
                watch.end()
                emit("check", ok=False, message="한글이 이 문서를 열지 못했습니다", **where)
                step(f"문서 확인 {i + 1}/{count}")
                continue
            hangul.run("MoveDocBegin")
            pages = hangul.pages()
            page_def = hangul.page_def()
            own = hangul.page_furniture()
            first_page = hangul.first_printed_page()
            # 그림을 정리한 사본은 원본과 쪽 수가 같을 때만 쓴다(정리 때문에 쪽이 밀리면 원본으로).
            src = path
            cleaned = sources.get(i)
            if cleaned:
                hangul.clear()
                got = hangul.pages() if hangul.open(cleaned) else 0
                if got == pages:
                    src = cleaned
                else:
                    emit("warn", message=f"그림 정리 후 쪽 수가 달라져({pages}→{got or '?'}쪽) 정리 전 원본을 넣음",
                         **where)
                    hangul.clear()
                    opened = hangul.open(path)
                hangul.run("MoveDocBegin")
            used[i] = src
            watch.end()
            need = _stoppers_needed(active, own)

            def attempt(kind):
                """사본 고치기 한 가지. 성공하면 늘어난 쪽 수, 아니면 None."""
                extra = 0
                # 번호 새로 세기가 안 되면 간지·끊개도 믿을 수 없다 — 마지막(원본 그대로)만 계속.
                if not hangul.restart_numbering() and kind != "plain":
                    return None
                if kind == "divider":
                    extra = hangul.add_divider(checked["title"], page_def, own["at"], odd_start,
                                               first_page)
                    if extra != want_extra or (need and not hangul.add_stoppers(need, at=own["at"])):
                        return None
                elif kind == "para":
                    if not hangul.add_stoppers(need, at=own["at"]):
                        return None
                elif kind == "cell":
                    # 첫 문단이 본문 폭보다 넓은 표 하나뿐이면, 컨트롤 글자 하나에 줄이 바뀌어
                    # 표가 다음 쪽으로 밀린다. 그 표의 첫 칸 안에 넣어 본다.
                    cell = hangul.first_cell()
                    if cell is None or not hangul.add_stoppers(need, cell=cell):
                        return None
                return extra if hangul.pages() == pages + extra else None

            # 간지 쪽은 쪽 감추기로 가려지고 끊개도 그 쪽(간지 문단)에 들어가므로 넓은 표 문제가
            # 생기지 않는다. 간지가 안 되면 간지 없이 원래 순서(첫 문단 → 표 첫 칸 → 원본)로.
            kinds = (["divider"] if use_divider else []) + (["para", "cell"] if need else []) + ["plain"]
            chosen, extra = "plain", 0
            for k, kind in enumerate(kinds):
                watch.begin(file_timeout(path) + (DIVIDER_TIMEOUT if kind == "divider" else 0),
                            step="divider" if kind == "divider" else "prepare", **where)
                got = None
                if k:                           # 앞의 시도가 문서를 고쳐 놓았다 — 원본부터 다시
                    hangul.clear()
                    opened = hangul.open(src)
                if opened:
                    try:
                        got = attempt(kind)
                    except Exception:
                        got = None
                    if got is not None:
                        chosen, extra = kind, got
                watch.end()
                if not opened or got is not None:
                    break
            stopped = bool(need) and chosen != "plain"
            in_cell = chosen == "cell"
            infos[i] = {"pages": pages, "title": checked["title"], "extra": extra}
            emit("check", ok=True, pages=pages, cleaned=src != path, **where)
            if need and not stopped:
                emit("warn", message="앞 문서의 머리말·쪽 번호가 이어질 수 있음 — 합본에서 확인", **where)
            elif in_cell and need.get("pgnp") and pages > 1:
                emit("warn", message="앞 문서의 쪽 번호가 2쪽부터 이어질 수 있음 — 합본에서 확인", **where)
            active = _after(active, own, stopped, in_cell)

            if opened:
                copy = os.path.join(work_dir, f"prep_{i:03d}.hwp")
                watch.begin(SAVE_TIMEOUT + _megabytes(path) * SECONDS_PER_MB, step="prepare", **where)
                try:
                    hangul.add_tail_paragraph()
                    if hangul.save_as(copy, "HWP") and os.path.isfile(copy):
                        prepared[i] = copy
                except Exception:
                    pass
                watch.end()
            if i not in prepared:
                infos[i]["extra"] = 0           # 원본을 그대로 넣는다 — 간지도 없다
            if use_divider and not infos[i]["extra"]:
                emit("warn", message="간지를 만들지 못해 간지 없이 넣음", **where)
            hangul.clear()
            step(f"문서 확인 {i + 1}/{count}")

        valid = [i for i in range(count) if i in infos]
        progress["total"] = base + count + len(valid) + 1

        def insert_unit(src, tail, seconds, **where):
            """문서 끝에 끼워 넣는다. 사본이면 덧붙여 둔 끝 빈 문단을 지운다."""
            watch.begin(seconds, **where)
            try:
                ok = hangul.insert_file(src)
                message = "한글이 끼워 넣지 못했습니다"
                hangul.run("MoveDocEnd")
                if ok and tail:
                    hangul.run("DeleteBack")
            except Exception as e:
                ok, message = False, f"끼워 넣기 오류: {e}"
            watch.end()
            return ok, message

        def open_base(src, tail, seconds, **where):
            """기준 문서로 연다(빈 문서에서 시작하면 앞에 빈 쪽이 남는다)."""
            watch.begin(seconds, **where)
            ok = hangul.open(src)
            if ok and tail:
                hangul.run("MoveDocEnd")
                hangul.run("DeleteBack")
            watch.end()
            if not ok:
                hangul.clear()
            return ok

        # ── 2. 합치기 ──
        # 간지는 이미 각 사본의 첫머리(그 문서의 구역 안)에 들어 있다. 여기서는 사본을 차례로
        # 끼워 넣고, 홀수 쪽 시작이면 그 앞에 빈 쪽만 맞춘다.
        tally = {"merged": 0, "failed": 0, "mismatches": 0}
        opened = False
        for n, i in enumerate(valid, 1):
            path = files[i]
            name = os.path.basename(path)
            expected = infos[i]["pages"]
            extra = infos[i]["extra"]
            src, tail = prepared.get(i, used.get(i, path)), i in prepared
            placed = []                         # (종류, 쪽) — 이 파일이 성공해야 내보낸다
            mark = None                         # 넣기 직전의 문서 끝(첫 문서는 없음)
            timeout = file_timeout(path)
            where = {"step": "insert", "index": i, "path": path, "name": name}

            def report(ok, start=0, end=0, message=""):
                if ok:
                    got = end - start + 1
                    tally["merged"] += 1
                    tally["mismatches"] += got != expected
                    for kind, page in placed:
                        emit(kind, index=i, name=name, title=infos[i]["title"], page=page)
                    emit("file", index=i, path=path, name=name, ok=True, start=start, end=end,
                         **hangul.numbers(mark, start, end), pages=got, expected=expected, mismatch=got != expected)
                else:
                    tally["failed"] += 1
                    emit("file", index=i, path=path, name=name, ok=False, message=message)
                step(f"합치기 {n}/{len(valid)}")

            if not opened:
                # 첫 파일(의 사본)이 기준 문서 — 앞에서 이어질 것이 없다.
                if not open_base(src, tail, timeout, **where):
                    report(False, message="한글이 이 문서를 열지 못했습니다")
                    continue
                opened = True
                before = 0
            else:
                mark = hangul.end_mark()
                if odd_start and hangul.pages() % 2 == 1:
                    hangul.blank_page()
                    placed.append(("blank", hangul.pages()))
                before = hangul.pages()
                ok, message = insert_unit(src, tail, timeout, **where)
                if not ok:
                    hangul.rollback(mark)
                    report(False, message=message)
                    continue
            if extra:
                placed.append(("divider", before + 1))
                if extra > 1:
                    placed.append(("blank", before + 2))
            report(True, before + extra + 1, hangul.pages())

        if not tally["merged"]:
            emit("error", error="합칠 수 있는 문서가 하나도 없습니다")
            result["code"] = 1
            return

        # ── 3. 저장 ──
        total_mb = sum(_megabytes(files[i]) for i in valid)
        watch.begin(SAVE_TIMEOUT + total_mb * SECONDS_PER_MB, step="save")
        saved = hangul.save_as(output, fmt)
        watch.end()
        size = os.path.getsize(output) if os.path.isfile(output) else 0
        if not saved or size == 0:
            emit("error", error=f"합본을 저장하지 못했습니다: {output}")
            result["code"] = 1
            return
        pages = hangul.pages()
        step("저장 완료")
        emit("saved", outputPath=output, size=size, pages=pages)
        emit("done", pages=pages, **tally)
        result["code"] = 0
    except Exception as e:
        if not watch.abandoned:
            emit("error", error=f"합치는 중 오류가 발생했습니다: {e}")
        result["code"] = 1
    finally:
        if hangul is not None and not watch.abandoned:
            watch.begin(QUIT_TIMEOUT, step="quit")
            try:
                hangul.clear()
                hangul.hwp.Quit()
            except Exception:
                pass
            watch.end()
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def run_merge(job: dict) -> int:
    """한글 스레드를 띄우고, 제한 시간을 넘기면 우리가 띄운 한글만 종료합니다.

    종료 코드: 0 성공 / 1 실패 / 3 한글 응답 없음(hang 이벤트에 어느 파일인지 담김)."""
    if not hangul_installed():
        emit("error", error="이 PC에 한글이 설치돼 있지 않아 합칠 수 없습니다")
        return 1
    ensure_security_module()
    clean = str(job.get("clean") or "")
    files = [os.path.abspath(p) for p in job.get("files") or []]
    if clean in CLEAN_MODES and files:
        # 합치기 단계 수(문서 확인 + 끼워 넣기 + 저장)까지 더한 전체에서 진행률을 이어 간다.
        work_dir = job.get("workDir") or os.path.dirname(os.path.abspath(job["output"]))
        os.makedirs(work_dir, exist_ok=True)
        job["_sources"] = clean_all(files, work_dir, clean, len(files) * 3 + 1)
        job["_stepBase"] = len(files)
    watch = Watchdog()
    result = {}
    worker = threading.Thread(target=_merge_session, args=(job, watch, result), daemon=True)
    worker.start()
    while worker.is_alive():
        worker.join(0.25)
        step = watch.expired()
        if not step:
            continue
        watch.abandoned = True
        if watch.pid:
            _kill(watch.pid)
        if step.get("step") == "quit":          # 저장까지 끝난 뒤 종료만 늦은 경우
            return result.get("code", 0)
        emit("hang", **step)
        return 3
    # 직접 띄운 상위 버전(2022 등)은 Quit 해도 프로세스가 끝나지 않는다(실측) → 우리가 띄운 것만 정리:
    # 보고한 PID와, 이 워커가 직접 띄운 Hwp.exe(부모가 이 프로세스).
    if watch.pid:
        for _ in range(40):
            if watch.pid not in _hangul_pids():
                break
            # 2022는 Quit 뒤에도 남아 있다가 창을 띄우기도 한다(실측 1.7초) — 끝낼 때까지 투명하게.
            _cloak(watch.pid)
            time.sleep(0.05)
        else:
            _kill(watch.pid)
    for pid in _hangul_pids(parent=os.getpid()):
        _kill(pid)
    return result.get("code", 1)


def main(mode: str, job_path: str) -> int:
    try:
        with open(job_path, encoding="utf-8") as fp:
            job = json.load(fp)
    except Exception as e:
        emit("error", error=f"작업 정보를 읽지 못했습니다: {e}")
        return 1
    if mode == "--merge-scan":
        emit("mergeScan", files=scan(job.get("paths") or []), hangul=hangul_installed())
        return 0
    if mode == "--merge":
        return run_merge(job)
    emit("error", error=f"알 수 없는 명령입니다: {mode}")
    return 1
