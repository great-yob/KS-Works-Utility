import type { Express } from "express";
import type { ApiModule } from "./types";
import { getHwpWorkerCommand, makeWorkDir, removeWorkDir, runHwpWorkerJob } from "./shared";
import { spawn, execFile, type ChildProcess } from "child_process";
import path from "path";
import fs from "fs";

/**
 * PDF 변환의 백엔드 API 모듈(KS-AutoCover 이식). 실제 작업은 HWP 워커(hwp_topdf.py)가 한다:
 * 고른 버전의 한글을 숨겨 띄워 문서를 열고 Adobe PDF 프린터로 인쇄한다(경성인쇄용 설정 그대로).
 *
 * 엔드포인트:
 *   GET  /api/hwp-pdf/info    — 설치된 한글 버전(2010·2007·2022)과 Adobe PDF 프린터 유무
 *   POST /api/hwp-pdf/scan    — 드롭된 파일·폴더를 문서 목록으로 펼치고 미리 검사(합본기와 같은 검사)
 *   POST /api/hwp-pdf/run     — 변환 (NDJSON 스트리밍, 마지막에 complete 이벤트)
 *   POST /api/hwp-pdf/cancel  — 중단
 *
 * PDF는 원본 옆에 "이름.pdf"로 만든다(있으면 "이름 (1).pdf" — 덮어쓰지 않음). 변환할 쪽을 고르면
 * 한글 인쇄의 '일부분'(쪽번호 기준)으로 그 쪽만 — "(3-5p) 이름.pdf" / "(3p) 이름.pdf".
 *
 * 취소는 강제 종료가 아니라 취소 표시 파일로 알린다: 워커가 인쇄 중인 것을 마무리하고, 바꿔 둔
 * Adobe PDF 트루타입 옵션과 PDF 경로 레지스트리를 스스로 되돌린 뒤 끝나게 하기 위해서다. 그래도
 * 끝나지 않으면 워커와 워커가 띄운 한글을 끝내고 --pdf-cleanup으로 마저 정리한다.
 */

const FORCE_KILL_MS = 45000; // 워커의 취소 유예(15초) + 한글 닫기를 넉넉히 넘는 시간

let current: {
  child: ChildProcess;
  hwpPids: Set<number>;
  cancelFile: string;
  files: string[];
  cancelled: boolean;
  killed: boolean;
  killTimer?: NodeJS.Timeout;
} | null = null;

let infoCache: Promise<{ versions: any[]; printer: boolean }> | null = null;

function loadInfo(refresh: boolean) {
  if (!infoCache || refresh) {
    infoCache = runHwpWorkerJob("--pdf-info", {}, 60000)
      .then((events) => {
        const info = events.find((e) => e.event === "pdfInfo");
        if (!info) throw new Error(events.find((e) => e.event === "error")?.error || "한글 정보를 읽지 못했습니다");
        return { versions: info.versions || [], printer: info.printer === true };
      })
      .catch((e) => {
        infoCache = null;
        throw e;
      });
  }
  return infoCache;
}

/** 워커(onefile이라 트리째)와 워커가 띄운 한글을 끝낸다. 사용자가 연 한글은 건드리지 않는다. */
function killConvert(job: NonNullable<typeof current>) {
  job.killed = true;
  const pids = [job.child.pid, ...job.hwpPids].filter((p): p is number => typeof p === "number");
  for (const pid of pids) {
    execFile("taskkill", ["/PID", String(pid), "/T", "/F"], { windowsHide: true }, () => {});
  }
}

export const hwpPdfModule: ApiModule = {
  id: "hwp-pdf",

  register(app: Express) {
    /** GET /api/hwp-pdf/info[?refresh=1] → { success, versions: [{id, major, installed, ...}], printer } */
    app.get("/api/hwp-pdf/info", async (req, res) => {
      try {
        const info = await loadInfo(req.query.refresh === "1");
        res.json({ success: true, ...info });
      } catch (e: any) {
        console.error("HWP pdf info error:", e);
        res.status(500).json({ error: "한글 정보를 읽지 못했습니다: " + (e?.message || e) });
      }
    });

    /**
     * POST /api/hwp-pdf/scan
     * Body: { paths: string[] }
     * 응답: { success, files: [{ path, name, folder, size, format, status, message, ... }] }
     */
    app.post("/api/hwp-pdf/scan", async (req, res) => {
      const paths: string[] = Array.isArray(req.body?.paths) ? req.body.paths.map(String) : [];
      if (paths.length === 0) {
        return res.status(400).json({ error: "추가할 파일이나 폴더가 없습니다." });
      }
      try {
        const events = await runHwpWorkerJob("--merge-scan", { paths }, 180000);
        const scan = events.find((e) => e.event === "mergeScan");
        if (!scan) {
          return res.status(500).json({ error: events.find((e) => e.event === "error")?.error || "워커에서 검사 결과를 받지 못했습니다." });
        }
        res.json({ success: true, files: scan.files || [] });
      } catch (e: any) {
        console.error("HWP pdf scan error:", e);
        res.status(500).json({ error: "문서 검사 중 오류가 발생했습니다: " + (e?.message || e) });
      }
    });

    /**
     * POST /api/hwp-pdf/run
     * Body: { files: string[], version: "2010"|"2007"|"2022", font: "auto"|"outline", range?: { from: number, to?: number } }
     *       range = 변환할 쪽번호(한글 쪽번호 기준, to를 빼면 그 쪽만). 없으면 문서 전체.
     * 응답: NDJSON — 워커 이벤트(engine, fontMode, hwpPid, pages, printing, printed, range, file, warn, error, done)를 그대로 흘리고
     *       마지막에 { event: "complete", outputDir, code, cancelled }
     */
    app.post("/api/hwp-pdf/run", (req, res) => {
      if (current) {
        return res.status(409).json({ error: "이미 변환하는 중입니다." });
      }
      const files: string[] = Array.isArray(req.body?.files) ? req.body.files.map(String) : [];
      if (files.length === 0) {
        return res.status(400).json({ error: "변환할 문서를 하나 이상 선택하세요." });
      }
      const missing = files.find((f) => !fs.existsSync(f));
      if (missing) {
        return res.status(400).json({ error: `파일을 찾을 수 없습니다: ${missing}` });
      }
      const version = ["2010", "2007", "2022"].includes(req.body?.version) ? req.body.version : "2010";
      const font = req.body?.font === "auto" ? "auto" : "outline"; // 기본 = 윤곽선
      let range: { from: number; to: number } | undefined;
      if (req.body?.range) {
        const page = (v: unknown) => (Number.isInteger(v) && (v as number) >= 1 ? (v as number) : NaN);
        const from = page(req.body.range.from);
        const to = req.body.range.to === undefined || req.body.range.to === null ? from : page(req.body.range.to);
        if (Number.isNaN(from) || Number.isNaN(to) || to < from) {
          return res.status(400).json({ error: "변환할 쪽번호가 올바르지 않습니다." });
        }
        range = { from, to };
      }
      const outputDir = path.dirname(files[0]);

      const dir = makeWorkDir("pdf-run");
      const cancelFile = path.join(dir, "cancel");
      const jobPath = path.join(dir, "job.json");
      fs.writeFileSync(jobPath, JSON.stringify({ files, version, font, cancelFile, range }), "utf-8");

      res.setHeader("Content-Type", "application/x-ndjson; charset=utf-8");
      res.setHeader("Transfer-Encoding", "chunked");

      const { cmd, args } = getHwpWorkerCommand(["--pdf", jobPath]);
      const child = spawn(cmd, args, { windowsHide: true });
      const job: NonNullable<typeof current> = {
        child,
        hwpPids: new Set(),
        cancelFile,
        files,
        cancelled: false,
        killed: false,
      };
      current = job;

      // 워커가 띄운 한글의 PID(강제 종료 때 끝낼 대상)를 줄 단위로 읽어 둔다.
      let buffer = "";
      child.stdout.on("data", (chunk: Buffer) => {
        res.write(chunk);
        buffer += chunk.toString("utf-8");
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          try {
            const data = JSON.parse(line);
            if (data.event === "hwpPid" && typeof data.pid === "number") job.hwpPids.add(data.pid);
          } catch {
            // 잘못된 줄은 무시
          }
        }
      });
      child.stderr.on("data", (data) => {
        console.error(`HWP pdf worker stderr: ${data}`);
      });

      let finished = false;
      const finish = (code: number | null, error?: string) => {
        if (finished) return;
        finished = true;
        current = null;
        if (job.killTimer) clearTimeout(job.killTimer);
        if (job.killed) {
          // 강제로 끝냈다: 워커가 못 한 정리(트루타입 옵션·PDF 경로 항목)를 따로 한다.
          for (const pid of job.hwpPids) {
            execFile("taskkill", ["/PID", String(pid), "/T", "/F"], { windowsHide: true }, () => {});
          }
          runHwpWorkerJob("--pdf-cleanup", { files }, 60000).catch(() => {});
        }
        if (error) {
          res.write(JSON.stringify({ event: "error", error }) + "\n");
        } else if (!job.cancelled && code !== 0 && code !== 1) {
          // 1(일부 실패)은 워커가 file/error 이벤트로 이미 알렸다.
          res.write(
            JSON.stringify({ event: "error", error: `워커가 비정상 종료되었습니다 (코드: ${code})` }) + "\n"
          );
        }
        res.write(JSON.stringify({ event: "complete", outputDir, code, cancelled: job.cancelled }) + "\n");
        res.end();
        removeWorkDir(dir);
      };
      child.on("close", (code) => finish(code));
      child.on("error", (err) => {
        console.error("HWP pdf worker spawn error:", err);
        finish(null, "워커 실행 실패: " + err.message);
      });
    });

    /** POST /api/hwp-pdf/cancel — 진행 중인 변환을 멈춘다(인쇄 중인 것은 마무리). */
    app.post("/api/hwp-pdf/cancel", (_req, res) => {
      if (!current) return res.json({ success: true, running: false });
      const job = current;
      if (!job.cancelled) {
        job.cancelled = true;
        try {
          fs.writeFileSync(job.cancelFile, "cancel");
        } catch {
          killConvert(job);
        }
        job.killTimer = setTimeout(() => {
          if (current === job) killConvert(job);
        }, FORCE_KILL_MS);
      }
      res.json({ success: true, running: true });
    });
  },
};
