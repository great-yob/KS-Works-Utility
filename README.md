<div align="center">

<img src="src/assets/logo.png" alt="KS-Works Utility" width="300" />

# KS-Works Utility Portal

**사내 업무용 Windows 데스크톱 유틸리티 포털**
필요한 도구를 하나의 앱에 모아, GitHub 배포 + 자동 업데이트로 무인 유지관리합니다.

![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)
![Electron](https://img.shields.io/badge/Electron-47848F?logo=electron&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Latest Release](https://img.shields.io/github/v/release/great-yob/KS-Works-Utility)

</div>

---

## 📦 설치

> **[⬇️ 최신 설치본 다운로드 (KS-Works-Utility-Setup.exe)](https://github.com/great-yob/KS-Works-Utility/releases/latest/download/KS-Works-Utility-Setup.exe)**

- 관리자 권한 불필요 — 사용자 폴더에 설치되며, 이후 **자동 업데이트**됩니다(실행 시 + 6시간마다).
- 모든 처리는 **로컬에서만** 수행됩니다 — 어떤 파일도 외부로 전송되지 않습니다.

<details>
<summary>⚠️ 최초 설치 시 SmartScreen / 백신 경고가 뜬다면</summary>

코드 서명 인증서가 없는 사내 자체 앱이라 처음 1회 경고가 날 수 있습니다(자동 업데이트는 영향 없음).
- **SmartScreen**: "추가 정보" → "실행"
- **사내 중앙관리 백신**: IT에 예외(허용) 등록 요청이 가장 확실합니다.
</details>

---

## ✨ 유틸리티

| | 기능 |
|---|---|
| 📝 **삽입그림 정리** | **HWP/HWPX 문서 안의 모든 그림을 JPG로 정리** — WMF/EMF 차트로 인한 레이아웃 깨짐·용량 문제 해결, 잉여 픽셀 자동 다운사이즈(사이즈 조정), 회전된 그림 바로 세우기, 추가 기능 **링크 걸기**(그림을 `링크 이미지` 폴더로 꺼내 연결)·**셀 배경그림 꺼내기**, 원본 옆에 `(변환) 이름.hwp(x)` 저장 |
| 📚 **한글 합본** | **여러 HWP/HWPX 문서를 한 문서로** — 각 문서의 용지·머리말·쪽 모양 유지, 순서 편집, 합본만(홀수 시작 스위치) 또는 간지 넣기(파일명 간지, 홀수 쪽 시작), 문서별 쪽 범위·쪽 수 검증, 첫 문서 폴더에 `(합본) 폴더명.hwp(x)` 저장 (한글 설치 필요) |
| 📏 **표지 제작** | 페이지수·용지·두께·양면/단면으로 **책등 폭을 계산해 무선제본 표지 `- 표지.hwp`** 생성 — 빈 표지는 클립보드에 올려 작업 폴더에 Ctrl+V(한글 불필요), 원고를 첨부하면 **원고 1쪽을 앞면에 그대로 넣은 1p 표지**를 원고 옆에 생성(한글 필요). 책등이 제본 한계(60mm)를 넘으면 분권 안내 |
| 🖨️ **PDF 변환** | HWP/HWPX를 **Adobe PDF 프린터로 인쇄해 PDF로** — 문서를 열 한글 버전(2010·2007·2022) 선택, 트루타입 글꼴 자동/윤곽선, 한글 2010에서 조각나 찍히는 큰 그림을 한 장으로 자동 합침, 원본 옆에 `이름.pdf` 저장 (한글·Acrobat 설치 필요) |
| 🔎 **목차 검토** | 인쇄 전 책자의 **목차·표목차·그림목차를 본문 제목·캡션과 대조** — 제목 글자·띄어쓰기·쪽번호·누락·순서, 간지 목록, 머리말·꼬리말의 장 제목까지. 같은 판의 HWP와 PDF를 함께 첨부하면 **의심 지점만** 정오표(위치·오류·정정·사유)로 보여 줌. 원본은 읽기만 함 |
| 📄 **PDF 압축** | Ghostscript로 **목표 용량**(2/5/10MB/직접 입력)에 맞춰 반복 재인코딩 — 목표 이하 최고 화질로 수렴, 원본 옆에 `압축_이름.pdf` 저장 |
| 🖼️ **이미지 변환** | PNG·TIF·SVG·WEBP·GIF·WMF/EMF 등을 **JPG로 일괄 변환** — 폴더 드롭 시 하위 폴더까지 재귀 스캔, DPI 선택 |

WMF/EMF는 Windows GDI/GDI+로 한글과 동일하게 렌더링합니다 (Windows 전용인 이유). UI·로그는 한국어입니다.

---

## 🛠️ 개발

```powershell
npm install
npm run dev              # 개발 서버 (http://localhost:3000)
npm run lint             # 타입 체크 (tsc --noEmit)
npm run dev:electron     # 빌드 후 Electron 실행
npm run release          # 버전 올린 뒤 GitHub Releases 자동 게시 (GH_TOKEN 필요)
```

**구조**: Express 서버(`server.ts`) + Electron 셸(`electron-main.ts`) + Python 워커(`python_worker/`, PyInstaller exe·NDJSON 스트리밍). 포털은 레지스트리 기반이라 유틸 추가는 페이지 1개 + 레지스트리 1줄입니다.

- 새 유틸리티 추가: [docs/유틸리티_추가_가이드.md](docs/유틸리티_추가_가이드.md)
- 배포/자동 업데이트: [docs/자동업데이트_배포_가이드.md](docs/자동업데이트_배포_가이드.md)
- 코드베이스 개요: [CLAUDE.md](CLAUDE.md) · 모듈별 상세: [docs/modules/](docs/modules/README.md)

`Electron` · `React 19` · `Vite` · `TypeScript` · `Tailwind v4` · `Express` · `Ghostscript` · `Python (Pillow/GDI+)`

---

<div align="center">

© kim daekyung

</div>
