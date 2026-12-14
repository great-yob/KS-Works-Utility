# PDF 압축 (`/api/compress` inline in `server.ts` + `src/pages/PdfCompressor.tsx`)

Ghostscript from `resources/ghostscript/` (`node download_gs.mjs`, see [build-workers.md](build-workers.md)). Output: `압축_<name>.pdf` beside the original.

## API
- `POST /api/compress` — multer disk upload; runs the Ghostscript size-targeting loop (see below).

## Compression algorithm (`/api/compress`)

Not a single pass: it picks a starting DPI/JPEG-quality config from the target/original size ratio, runs Ghostscript (`-sDEVICE=pdfwrite`, forced DCT/JPEG re-encode), measures the output, and repeats (≤10 attempts). It keeps the **largest result under the target** (= best quality) and deletes every other attempt file. Before anything fits it scales DPI/quality down multiplicatively; once both an under-target and an over-target setting are known it **bisects between them** and stops when they are within 3 DPI/3 quality, or when a result lands within 10% of the target. The chosen attempt is marked ✓ in the log, with a `[선택]` line when it wasn't the last one. (The old loop scaled up and down blindly and always shipped the *last* attempt, so a better earlier result was thrown away; it also leaked every attempt PDF in the temp dir.) Nothing under the target → the smallest result plus `[한계]`. Note a PDF can jump in size at one DPI step (Ghostscript stops downsampling once the target DPI exceeds an image's own resolution: 212→213 DPI went 1.49→2.05 MB), which is why bisecting from the known-good side matters.
