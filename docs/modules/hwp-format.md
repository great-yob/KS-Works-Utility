# HWP 5.0 binary format — shared facts

Facts used by every OLE-editing helper (hwp_worker, hwp_rotation, hwp_pagemap, hwp_link, hwp_cellfill, hwp_cover). Record layouts of pictures in detail: [hwp-rotation.md](hwp-rotation.md) ("OLE layout").

## Basics
- `HWPTAG_BEGIN = 16`: `HWPTAG_BIN_DATA` = 18 (DocInfo), `PARA_LINE_SEG` = 69, `CTRL_HEADER`/`gso` shape component = 76, `SHAPE_COMPONENT_LINE` = 78 (size-20 records — not pictures), `SHAPE_COMPONENT_PICTURE` = **85** (size ~90–91, parent Tag 76).
- Tag 85 layout: border (0–12), 4 corner INT32 pairs @12 (= the full original image rect), crop rect INT32 L/T/R/B @44 (in the picture's native frame: raster = px×75, WMF = window extent×75), margins UINT16×4 @60, **BinItem id UINT16 @71**, effects @78, original-size frame @82. The crop is never stored as an absolute mm value; WMF charts often carry a `(0,0,15000,15000)` no-crop sentinel.
- 한글 draws a picture by mapping the JPG pixels onto the off44 frame, scaled to curSz — so a smaller JPG with the same frame shows the same picture (that is how size-adjust works; never rewrite off44/off12/curSz, see [hwp-image.md](hwp-image.md) Size-adjust).
- Stream names are `BinData/BINxxxx.<ext>` with the record's `binId` in **4-digit hex** (`BIN0300` = binId 0x300).
- Read-only analysis goes through `olefile`; writes go through pythoncom `StgOpenStorage` on a temp copy. Real test files: `D:\작업방\` (`잘린wmf.hwp` = single cropped chart, `5. ...복지멤버십...hwp` = 68 bins).

## Picture number ≠ stream number (`hwp_pagemap.bin_item_streams`)

⚠ Every OLE reference to a picture — PICTURE Tag85 offset 71, BORDER_FILL image fill, bullets, shape fills — stores the **BinItem ID = 1-based position of the `BIN_DATA` record in DocInfo**. The stream name `BINxxxx` comes from the `binId` field *inside* that record. They are usually equal, but not always — 53 of 1,660 HWP files scanned in `D:\작업방` (~3%) have at least one that differs (2 of them also contain rotated pictures — the two below):
- a **linked picture** (문서에 포함 안 함; record type 0) has a record but no `binId`/stream, so every later picture number is one higher than its stream (과학전시 심사자료집 내지: record #622 is linked → 150 pictures shifted, picture 0x301 shows `BIN0300`);
- the records can be **out of order** (결산보고서: record 1 → `BIN0007`, record 2 → `BIN0001`, …).

Up to v1.2.3 the worker assumed they were equal. Rotation straightened the record but rotated the *neighbour's* pixels (8 pictures sideways on 5 pages), and a rotated copy was built from the wrong picture (blank box). Size-adjust read the wrong picture's geometry, and log pages and unused detection were attached to the wrong image. Now `bin_item_streams(docinfo)` (record index → binId, linked records omitted) is the single translation: `PageMap.stream_items` maps stream → picture numbers for lookups (keys stay picture numbers), `read_ole_picture_info` keys by stream, and `RotationPlan` keys are stream numbers with `bin_items` used only when matching/rewriting Tag85. A rotated copy gets a new picture number (`new_ids`, = record count + 1) *and* a separately chosen unused stream number (`copy_streams`). If the table can't be read, rotation and OLE size-adjust do nothing. Verified: the picture frame (Tag85 @82 ÷ 75) matches the stream's pixel size for 805/808 rasters via the table vs 678 with the old assumption; documents without a shift produce byte-identical output to the previous build.
