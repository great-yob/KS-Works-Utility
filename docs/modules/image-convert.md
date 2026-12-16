# 이미지 변환 (`/api/image/*` inline in `server.ts` + `src/pages/ImageConverter.tsx` + `python_worker/worker.py`)

Output: JPGs in a `converted_jpg` subfolder next to the sources. Metafile rendering details: [metafile.md](metafile.md).

## API
- `POST /api/image/scan` — recursively walks dropped file/folder **paths** and returns matching image files; the `options` flags toggle whether jpg/bmp/emf are *included* (png/tif/svg/wmf/webp etc. are always in).
- `POST /api/image/convert-batch` — spawns the Python image worker and **streams NDJSON** progress lines back (`Content-Type: application/x-ndjson`).

## Worker
- **`worker.py`** (이미지 변환기): Pillow for normal formats, **Windows GDI/GDI+ via `ctypes`** to rasterize `.wmf`/`.emf` — this is why the app is Windows-only. Accepts `--input-json` (batch; the app's only caller) or `--input` (one file; its upload route was removed 2026-12 — drop the flag at the next worker rebuild), `--output`, `--dpi`, `--uppercase`.
