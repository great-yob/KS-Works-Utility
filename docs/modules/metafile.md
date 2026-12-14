# WMF/EMF rendering (`python_worker/worker.py`)

Shared by 이미지 변환 (`worker.py` itself) and 삽입그림 정리 (`hwp_worker.py` imports `worker` for all metafile rendering). A `worker.py` change means rebuilding **both** exes ([build-workers.md](build-workers.md)).

## Metafile rendering fidelity — render like 한글 does, via GDI+ (`worker._render_hemf_gdiplus`)

Office-generated WMFs are usually "EMF-embedded WMFs" (`WMFC` ESCAPE comments carrying the original EMF; `SetWinMetaFileBits` recovers it). Three GDI-playback defects surfaced in sequence, all fixed by rendering the recovered EMF with **GDI+** (`GdipCreateMetafileFromEmf` + `GdipDrawImageRectI`), which is how 한글 renders metafiles:
- **Gray backgrounds**: the embedded EMF often stores rasters as **16bpp RGB555**; GDI expands 5-bit channels by `<<3` only, so white (31) → (248,248,248). GDI+ expands by bit-replication → true 255.
- **Broken/lumpy text**: don't "fix" the gray by playing the raw WMF body records instead — its text/curves are 16-bit-quantized polygons that render lumpy when upscaled; the EMF has smooth vector glyph paths (and GDI+ renders them antialiased).
- **Dotted drop-shadows**: PowerPoint chart EMFs are **EMF+ duals** (same image twice: GDI+-only EMF+ COMMENT records + plain-GDI fallback records). Soft shadows/transparency exist only in the EMF+ half; the GDI fallback approximates them with dithering. GDI `PlayEnhMetaFile` uses the fallback; GDI+ plays the EMF+ records.

If GDI+ fails, the GDI path remains as fallback with a **lossless 16bpp LUT** (`_emf_16bpp_correction`: scan EMF bits for 16bpp DIBs in EMR 76/77/80/81; multiply by 255/248, G by 255/252 for 565 — exact since 248 = 31×8). Direct `.emf` files also go GDI+-first (`render_emf_gdi`). `render_wmf_window_px` (size-adjust re-render) is also GDI+-first with an aspect-ratio guard — only the hidden-margin/placeable cases fall through to raw window-extent playback. The gdiplus ctypes bindings declare full argtypes so a future 64-bit Python rebuild won't truncate handles.

## WMF crop fix — render the declared window extent (`render_wmf_gdi_fullframe`)

한글 applies "그림 자르기" relative to the WMF's **declared full canvas** (`META_SETWINDOWEXT`, margins included), but a tight-bounds render drops those margins, so the crop slices into the real chart after conversion. `render_wmf_gdi_fullframe()` renders the full window when (and only when) there is genuinely hidden whitespace: placeable WMFs delegate to the normal render; window-AR ≈ tight-AR returns the tight render; and a `_nonwhite_bbox` sanity check falls back if content gets squeezed into a corner (mapping failure). No HWP binary mutation, no per-file hardcoding, no Tag 78/85 crop parsing needed.
