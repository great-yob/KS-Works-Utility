# 링크 걸기 (`hwp_link.py`, `--link`)

API/NDJSON (`link`, `linkDone`, `(변환+링크)` naming): see [hwp-image.md](hwp-image.md) API. Page names come from [hwp-pages.md](hwp-pages.md) (`anchor_pages`, physical pages).

## Linked pictures (`hwp_link.py`, `--link`)

The 삽입그림 정리기 추가 기능 "링크 걸기" (log tag 링크) — staff manage big documents as `문서 + 링크 이미지 폴더` side by side (한글 개체 속성 → 그림 → "문서에 포함" unchecked). Applied last, to the output document, after conversion/size-adjust/rotation; picture bytes are written out unchanged (no re-encode). Measured on 한글 2010:

- **HWP**: a linked picture is a DocInfo `BIN_DATA` record whose attribute low 4 bits are 0 (LINK), followed by the absolute path and the relative path (`링크 이미지\7p-01.jpg`, relative to the document's folder) as WCHAR strings (UINT16 length + UTF-16); there is no `BinData` stream. Every reference (Tag85 @71, fills, bullets) is the record *index*, so the record is rewritten in place and the streams are removed (`DestroyElement`, then the same fresh-docfile `CopyTo` as `_compact`). 2010 falls back to the relative path when the absolute one is gone — moving document + folder together keeps working (verified).
- **HWPX**: the `content.hpf` manifest item gets `href="<absolute path>" isEmbeded="0"` and the `BinData/` entry is dropped from the zip. A relative href is **not** resolved by 2010 (verified), so HWPX links break if document + folder are moved; the user accepted this (they always keep both where they were made).
- **Names** = **physical** page (the Nth page of the document, not the printed number — user's choice) + order within that page by anchor: `7p-01.jpg`. A picture placed several times gets one file, named after its first page. Pictures on no page use their usage note (`채우기-01`, `글머리-01`, `본문 밖-01`) in natural storage order. Pages come from a page map of the *output* (`reuse_exact_pages` copies the exact pages 한글 gave for the source via `anchor_pages`; the body is unchanged, so anchors match).
- **Folder**: `링크 이미지`, or `링크 이미지 (2)`, `(3)`… if one already exists — never overwritten. On any failure the new folder is deleted and the document is left as it was (`linkDone.error`).
- **Not linked** (stay embedded): pictures referenced from nowhere (`is_unused`), and formats 2010 cannot open as links / OLE objects (`kept`, reported as a warn line).
- With `--link`, a previous output of the same name (`(변환+링크) …`) is deleted before converting; otherwise a run that writes nothing (an HWP without `BinData`) would link the stale file. If it can't be deleted (open in 한글), linking is skipped with an error.
- Verified: 연구보고서 10쪽 (PNG·EMF·JPEG 27개) and 사업계획서 80쪽 (with fills) — every page pixel-identical to the original in 2010, including the output produced through the UI by the frozen exe; HWPX 1-page document identical; hiding the folder leaves empty dashed boxes with the layout unchanged. 사업계획서 6.19 → 1.29 MB.
