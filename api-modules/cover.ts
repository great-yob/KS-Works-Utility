import type { Express } from "express";
import type { ApiModule } from "./types";
import { electronClipboard, getResourcePath, makeWorkDir, removeWorkDir, runHwpWorkerJob } from "./shared";
import path from "path";
import fs from "fs";
import os from "os";

/**
 * 표지 제작의 백엔드 API 모듈(KS-AutoCover 이식). 표지 파일은 HWP 워커(hwp_cover.py)가 원본
 * (resources/cover/templates/*.hwp)에서 책등 폭만 바꿔 만든다 — 한글은 띄우지 않는다.
 *
 * 엔드포인트:
 *   GET  /api/cover/info     — 용지표(papers.json) + 편집 용지별 기본 폭·높이(원본에서 읽음)
 *   POST /api/cover/probe    — 첨부한 원고: 열 수 있는 한글 문서인지, 용지 크기, 맞는 편집 용지
 *   POST /api/cover/make     — 표지 파일 만들기
 *        target "clipboard": 작업 폴더(%TEMP%)에 "- 표지.hwp"를 만들어 잘라내기로 클립보드에 올림
 *        target "beside":    besidePath(첨부한 파일)와 같은 폴더에 만듦(같은 이름이면 (1)…)
 *                            manuscript: true면 besidePath(원고 한글 파일)의 1쪽을 앞면 글상자에
 *                            넣는다(한글 자동화 — hwp_cover.make_with_manuscript)
 *   GET  /api/cover/watch    — 클립보드에 올린 표지: 붙여넣었나(파일이 옮겨져 사라짐) / 클립보드가 바뀌었나
 *   POST /api/cover/discard  — 클립보드에 올린 표지 버리기(입력이 바뀌었을 때)
 *
 * 붙여넣기 감지는 KS-AutoCover와 같다: 파일이 '잘라내기'로 올라가 있어 탐색기에서 Ctrl+V 하면
 * 작업 폴더에서 옮겨 간다 → 파일이 없어지면 붙여넣은 것이고, 남은 빈 작업 폴더만 지운다.
 * 앱을 닫아도 클립보드의 표지는 남겨 둔다(닫은 뒤에도 Ctrl+V가 되도록) — 남은 작업 폴더는 다음
 * 실행 때 정리한다(비었거나 하루 넘은 것).
 */

const OUTPUT_NAME = "- 표지.hwp";
const COVER_CLIP_FORMAT = "KS-Works-Utility Cover"; // hwp_cover.COVER_CLIP_FORMAT과 같아야 함
const WORK_ROOT = path.join(os.tmpdir(), "KS-Works-Utility-cover");
const STALE_MS = 24 * 60 * 60 * 1000;
const MANUSCRIPT_EXT = new Set([".hwp", ".hwpx"]);
// 원고 넣기는 한글을 띄워 단계마다 워커가 시간 제한을 둔다(보통 2~10초). 이 값은 그 위의 안전망.
const MANUSCRIPT_TIMEOUT_MS = 15 * 60 * 1000;
const PAPER_TOLERANCE_MM = 1; // hwp_cover.PAPER_TOLERANCE와 같음
const DEFAULT_MAX_SPINE_MM = 60; // 제본 기계 한계(papers.json maxSpineMm이 없을 때)
const BIND_OVER_TEXT = "제본 영역을 초과하므로 분권 하세요";

function maxSpine(papers: Papers): number {
  const v = Number(papers.maxSpineMm);
  return Number.isInteger(v) && v > 0 ? v : DEFAULT_MAX_SPINE_MM;
}

type Paper = { name: string; note?: string; grams: { gram: number; thickness: number }[] };
type SizeEntry = { label: string; template: string };
type Papers = {
  papers: Paper[];
  sizes: SizeEntry[];
  default?: { paper?: string; gram?: number; duplex?: boolean; template?: string };
  /** 제본 기계가 묶을 수 있는 최대 책등 폭(mm). 없으면 DEFAULT_MAX_SPINE_MM. */
  maxSpineMm?: number;
};

/** 클립보드에 올려 둔 표지(붙여넣기를 기다리는 중). */
let current: { path: string; dir: string } | null = null;

let layoutCache: Promise<any[]> | null = null;

function templatePath(name: string): string {
  return getResourcePath("cover", "templates", name);
}

function loadPapers(): Papers {
  const data = JSON.parse(fs.readFileSync(getResourcePath("cover", "papers.json"), "utf-8"));
  if (!Array.isArray(data?.papers) || !Array.isArray(data?.sizes) || !data.papers.length || !data.sizes.length) {
    throw new Error("papers.json에 papers와 sizes가 필요합니다");
  }
  return data as Papers;
}

/** 편집 용지마다 원본에서 읽은 기본 폭(책등 제외)·높이. 원본은 바뀌지 않으므로 한 번만 읽는다. */
function loadLayouts(sizes: SizeEntry[]): Promise<any[]> {
  if (!layoutCache) {
    layoutCache = runHwpWorkerJob("--cover-info", { templates: sizes.map((s) => templatePath(s.template)) }, 60000)
      .then((events) => {
        const info = events.find((e) => e.event === "coverInfo");
        if (!info) throw new Error(events.find((e) => e.event === "error")?.error || "표지 원본을 읽지 못했습니다");
        return info.layouts as any[];
      })
      .catch((e) => {
        layoutCache = null; // 다음 요청 때 다시 시도
        throw e;
      });
  }
  return layoutCache;
}

/** 원고 용지(mm)에 맞는 편집 용지 — 원본 이름 "가로-세로.hwp"로 비교(±1mm). */
function matchTemplate(sizes: SizeEntry[], paperMm: unknown): SizeEntry | null {
  if (!Array.isArray(paperMm) || paperMm.length !== 2) return null;
  const [w, h] = paperMm.map(Number);
  for (const s of sizes) {
    const m = /(\d+)-(\d+)/.exec(s.template);
    if (m && Math.abs(Number(m[1]) - w) <= PAPER_TOLERANCE_MM && Math.abs(Number(m[2]) - h) <= PAPER_TOLERANCE_MM) {
      return s;
    }
  }
  return null;
}

function sameFile(a: string, b: string): boolean {
  return path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase();
}

/** 클립보드에 아직 이 표지가 있나. 알 수 없으면(개발 모드) null. */
function onClipboard(filePath: string): boolean | null {
  const clip = electronClipboard();
  if (!clip) return null;
  try {
    const buf = clip.readBuffer(COVER_CLIP_FORMAT);
    return buf.length > 0 && sameFile(buf.toString("utf16le").replace(/\0+$/, ""), filePath);
  } catch {
    return null;
  }
}

/** 클립보드에 올려 둔 표지를 버린다: 클립보드에 그대로 있으면 비우고, 작업 폴더를 지운다. */
function discardCurrent() {
  if (!current) return;
  if (onClipboard(current.path)) {
    try {
      electronClipboard()?.clear();
    } catch {
      // 무시
    }
  }
  removeCoverDir(current.dir);
  current = null;
}

function removeCoverDir(dir: string) {
  if (path.dirname(dir) === WORK_ROOT) fs.rm(dir, { recursive: true, force: true }, () => {});
}

/** 시작할 때: 비었거나(앱을 닫은 뒤 붙여넣음) 하루 넘은 작업 폴더를 지운다. */
function sweepWorkRoot() {
  try {
    const now = Date.now();
    for (const name of fs.readdirSync(WORK_ROOT)) {
      const dir = path.join(WORK_ROOT, name);
      try {
        const stat = fs.statSync(dir);
        if (!stat.isDirectory()) continue;
        if (fs.readdirSync(dir).length === 0 || now - stat.mtimeMs > STALE_MS) removeCoverDir(dir);
      } catch {
        // 무시
      }
    }
  } catch {
    // 폴더가 없으면 할 일 없음
  }
}

function newWorkDir(): string {
  fs.mkdirSync(WORK_ROOT, { recursive: true });
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}-`;
  return fs.mkdtempSync(path.join(WORK_ROOT, stamp));
}

/** folder에 "- 표지.hwp", 있으면 "- 표지 (1).hwp" … (덮어쓰지 않음) */
function uniqueCoverPath(folder: string): string {
  const ext = path.extname(OUTPUT_NAME);
  const stem = path.basename(OUTPUT_NAME, ext);
  let candidate = path.join(folder, OUTPUT_NAME);
  for (let n = 1; fs.existsSync(candidate); n++) {
    candidate = path.join(folder, `${stem} (${n})${ext}`);
  }
  return candidate;
}

export const coverModule: ApiModule = {
  id: "cover-maker",

  register(app: Express) {
    sweepWorkRoot();

    app.get("/api/cover/info", async (_req, res) => {
      try {
        const papers = loadPapers();
        const layouts = await loadLayouts(papers.sizes);
        const sizes = papers.sizes.map((s) => {
          const lay = layouts.find((l) => l.template === s.template);
          return lay?.ok
            ? { label: s.label, template: s.template, baseMm: lay.baseMm, heightMm: lay.heightMm, ok: true }
            : { label: s.label, template: s.template, ok: false, error: lay?.error || "표지 원본을 읽지 못했습니다" };
        });
        res.json({ success: true, papers: papers.papers, sizes, default: papers.default || {}, maxSpineMm: maxSpine(papers) });
      } catch (e: any) {
        console.error("cover info error:", e);
        res.status(500).json({ error: "표지 정보를 읽지 못했습니다: " + (e?.message || e) });
      }
    });

    /**
     * POST /api/cover/probe
     * Body: { path } → { success, status, message, format, name, paperMm, template, label }
     * status가 "ok"가 아니면 넣을 수 없는 원고(암호·배포용·손상 등 — message가 까닭).
     * template = 원고 용지에 맞는 편집 용지(없으면 null).
     */
    app.post("/api/cover/probe", async (req, res) => {
      const file = String(req.body?.path || "");
      if (!MANUSCRIPT_EXT.has(path.extname(file).toLowerCase())) {
        return res.status(400).json({ error: "원고는 한글 파일(.hwp, .hwpx)만 넣을 수 있습니다." });
      }
      try {
        if (!fs.statSync(file).isFile()) throw new Error();
      } catch {
        return res.status(400).json({ error: "첨부한 파일을 찾을 수 없습니다." });
      }
      try {
        const papers = loadPapers();
        const events = await runHwpWorkerJob("--cover-probe", { path: file }, 30000);
        const probe = events.find((e) => e.event === "coverProbe");
        if (!probe) {
          const error = events.find((e) => e.event === "error")?.error || "원고를 확인하지 못했습니다";
          return res.status(500).json({ error });
        }
        const size = matchTemplate(papers.sizes, probe.paperMm);
        res.json({
          success: true,
          status: probe.status,
          message: probe.message,
          format: probe.format,
          name: probe.name,
          paperMm: probe.paperMm,
          template: size?.template ?? null,
          label: size?.label ?? null,
        });
      } catch (e: any) {
        console.error("cover probe error:", e);
        res.status(500).json({ error: "원고를 확인하지 못했습니다: " + (e?.message || e) });
      }
    });

    /**
     * POST /api/cover/make
     * Body: { template, spine, target: "clipboard" | "beside", besidePath?, manuscript? }
     * 응답: { success, path, dir, size, manuscript? } — manuscript = 원고 넣기 결과(이름·쪽 수·
     * 한글 버전·줄 배치 확인·개체 수·warnings·notes)
     */
    app.post("/api/cover/make", async (req, res) => {
      const template = String(req.body?.template || "");
      const spine = Number(req.body?.spine);
      const target = req.body?.target === "beside" ? "beside" : "clipboard";
      let papers: Papers;
      try {
        papers = loadPapers();
      } catch (e: any) {
        return res.status(500).json({ error: e.message });
      }
      if (!papers.sizes.some((s) => s.template === template)) {
        return res.status(400).json({ error: "편집 용지를 다시 고르세요." });
      }
      if (!Number.isInteger(spine) || spine < 1 || spine > 999) {
        return res.status(400).json({ error: "책등 폭이 올바르지 않습니다." });
      }
      if (spine > maxSpine(papers)) {
        return res.status(400).json({ error: `${BIND_OVER_TEXT} (책등 ${spine}mm, 최대 ${maxSpine(papers)}mm)` });
      }

      const manuscript = target === "beside" && req.body?.manuscript === true;
      let output: string;
      let dir: string;
      if (target === "beside") {
        const besidePath = String(req.body?.besidePath || "");
        let stat: fs.Stats;
        try {
          stat = fs.statSync(besidePath);
        } catch {
          return res.status(400).json({ error: "첨부한 파일을 찾을 수 없습니다." });
        }
        if (manuscript && (!stat.isFile() || !MANUSCRIPT_EXT.has(path.extname(besidePath).toLowerCase()))) {
          return res.status(400).json({ error: "원고는 한글 파일(.hwp, .hwpx)만 넣을 수 있습니다." });
        }
        dir = stat.isDirectory() ? besidePath : path.dirname(besidePath);
        output = uniqueCoverPath(dir);
      } else {
        discardCurrent(); // 다시 누르면 새로 만든다(앞의 것은 버림)
        dir = newWorkDir();
        output = path.join(dir, OUTPUT_NAME);
      }

      const work = manuscript ? makeWorkDir("cover-ms") : "";
      try {
        const job: Record<string, unknown> = { template: templatePath(template), spine, output, clipboard: target === "clipboard" };
        if (manuscript) Object.assign(job, { manuscript: String(req.body.besidePath), workDir: work });
        const events = await runHwpWorkerJob("--cover-make", job, manuscript ? MANUSCRIPT_TIMEOUT_MS : 60000);
        const made = events.find((e) => e.event === "coverMade");
        if (!made) {
          if (target === "clipboard") removeCoverDir(dir);
          const error = events.find((e) => e.event === "error")?.error || "표지를 만들지 못했습니다";
          return res.status(500).json({ error });
        }
        if (target === "clipboard") current = { path: output, dir };
        res.json({ success: true, path: output, dir, size: made.size, manuscript: made.manuscript });
      } catch (e: any) {
        if (target === "clipboard") removeCoverDir(dir);
        console.error("cover make error:", e);
        res.status(500).json({ error: "표지를 만들지 못했습니다: " + (e?.message || e) });
      } finally {
        if (work) removeWorkDir(work);
      }
    });

    /** GET /api/cover/watch → { state: "none" | "pasted" | "waiting", onClipboard: boolean | null } */
    app.get("/api/cover/watch", (_req, res) => {
      if (!current) return res.json({ state: "none", onClipboard: null });
      if (!fs.existsSync(current.path)) {
        // 탐색기가 옮겨 갔다 = 붙여넣었다. 빈 작업 폴더만 남는다.
        removeCoverDir(current.dir);
        current = null;
        return res.json({ state: "pasted", onClipboard: null });
      }
      res.json({ state: "waiting", onClipboard: onClipboard(current.path) });
    });

    app.post("/api/cover/discard", (_req, res) => {
      discardCurrent();
      res.json({ success: true });
    });
  },
};
