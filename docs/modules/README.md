# docs/modules — per-module knowledge for Claude Code sessions

Split out of the former single CLAUDE.md (2026-12-14, v1.4.5) so a session loads only the module it works on. CLAUDE.md keeps the cross-cutting architecture and conventions and links here. Each doc keeps the measured, hard-won facts ("do not rediscover"): what was measured on which 한글/Acrobat, what was tried and rejected, and why.

| Doc | Covers |
|---|---|
| [hwp-image.md](hwp-image.md) | 삽입그림 정리: API/NDJSON, `hwp_worker.py`, transparent PNG → 글 뒤로, blank-box fix, name ≠ content, size-adjust, output compaction, documents without pictures |
| [hwp-rotation.md](hwp-rotation.md) | rotated pictures straightened (`hwp_rotation.py`), OLE/HWPX picture geometry |
| [hwp-link.md](hwp-link.md) | 링크 걸기 (`hwp_link.py`) |
| [hwp-cellfill.md](hwp-cellfill.md) | 셀 배경그림 꺼내기 (`hwp_cellfill.py`), HWPX imgClip rescale for vectors |
| [hwp-pages.md](hwp-pages.md) | picture → page: layout-cache estimate (`hwp_pagemap.py`) + exact pages from 한글 (`hwp_pageapi.py`) |
| [hwp-format.md](hwp-format.md) | HWP 5.0 record basics; picture number ≠ stream number (`bin_item_streams`) |
| [metafile.md](metafile.md) | WMF/EMF rendering via GDI+, WMF crop fix (`worker.py`) |
| [hangul-com.md](hangul-com.md) | driving 한글 over COM: hidden window/cloaking, orphans, isolation, security module, newest-version launch + typelib override |
| [hwp-merge.md](hwp-merge.md) | 한글 합본 (`hwp_merge.py`) |
| [cover.md](cover.md) | 표지 제작 (`hwp_cover.py`), 원고 1쪽 → 앞면 |
| [hwp-pdf.md](hwp-pdf.md) | PDF 변환 (`hwp_topdf.py`): print-to-file + Distiller, versions, DEVMODE font mode, cancel, paper size, progress |
| [toc-check.md](toc-check.md) | 목차 검토 (`toc_check.py` + `toc_*.py`): owner's rules, verdict model, units → blocks → TOCs found by checking → alignment → verdicts, text whitelist, 한글 page scan, PDF labels, combined mode, how it was measured |
| [ps-stitch.md](ps-stitch.md) | torn pictures (every version, incl. shadow/soft-edge pictures sent row by row) merged, gradient band seams removed and transparency (checkerboards, gradients that hid what is under them) made real transparency in the PostScript (`ps_stitch.py`) |
| [pdf-compress.md](pdf-compress.md) | PDF 압축 Ghostscript loop |
| [image-convert.md](image-convert.md) | 이미지 변환 endpoints and worker |
| [build-workers.md](build-workers.md) | rebuilding Ghostscript / image_worker / hwp_worker, hidden imports |
| [auto-update.md](auto-update.md) | electron-updater, update modal, publishing config |
| [widget.md](widget.md) | 미니 위젯 (dock mode): two windows, click-through dock, manual drag, panel placement/zoom, keep-alive pages, busy dots, settings, measured Electron pitfalls |
| [theme.md](theme.md) | light/dark theme: colour roles (`ink`, `panel`, `line`…), light remap of slate/accent shades, settings.json persistence, the toggle, native window border/shadow measurement |

Writing rules: English for technical text, Korean for UI strings/log text and names staff use; date measurements (`measured 2026-12-14 on 한글 2010`); put a fact in the one doc that owns it and link from others instead of copying.
