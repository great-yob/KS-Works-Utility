import type { Express } from "express";
import type { ApiModule } from "./types";
import { getHwpWorkerCommand, tempDir } from "./shared";
import { spawn, execFile, type ChildProcess } from "child_process";
import path from "path";
import fs from "fs";
import util from "util";

const execFileAsync = util.promisify(execFile);

/**
 * 한글 합본기의 백엔드 API 모듈. 실제 작업은 HWP 워커(hwp_merge.py)가 한글 자동화로 한다.
 *
 * 엔드포인트:
 *   POST /api/hwp-merge/scan   — 드롭된 파일·폴더를 합칠 문서 목록으로 펼치고 미리 검사
 *   POST /api/hwp-merge/run    — 합치기 (NDJSON 스트리밍, 마지막에 complete 이벤트)
 *   POST /api/hwp-merge/cancel — 진행 중인 합치기 중단(워커와 워커가 띄운 한글만 종료)
 *
 * 결과는 첫 문서가 있는 폴더에 "(합본) 폴더명.hwp(x)"로 저장한다. 같은 이름이 있으면
 * "(합본) 폴더명 (2).hwp"처럼 비어 있는 이름을 찾는다(손본 지난 합본을 덮어쓰지 않게).
 */

const MERGE_PREFIX = "(합본)";

/** 진행 중인 합치기. 한글을 하나만 띄우도록 한 번에 하나만 돌린다. */
let current: {
  child: ChildProcess;
  hwpPid?: number;
  cancelled: boolean;
} | null = null;

/** 작업마다 쓰는 임시 폴더(작업 정보 JSON, 간지·사본 문서). 끝나면 통째로 지운다. */
function makeWorkDir(prefix: string): string {
  const dir = path.join(tempDir, `${prefix}-${Date.now()}-${Math.round(Math.random() * 1e6)}`);
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function writeJob(dir: string, job: object): string {
  const jobPath = path.join(dir, "job.json");
  fs.writeFileSync(jobPath, JSON.stringify(job), "utf-8");
  return jobPath;
}

function removeDir(dir: string) {
  fs.rm(dir, { recursive: true, force: true }, () => {});
}

/** 같은 이름이 있으면 " (2)", " (3)"…을 붙여 비어 있는 이름을 고른다. */
export function uniqueOutputPath(folder: string, ext: string): string {
  const base = `${MERGE_PREFIX} ${path.basename(folder) || "문서"}`;
  let candidate = path.join(folder, `${base}${ext}`);
  for (let n = 2; fs.existsSync(candidate); n++) {
    candidate = path.join(folder, `${base} (${n})${ext}`);
  }
  return candidate;
}

/**
 * 워커와, 워커가 COM으로 띄운 한글을 끝낸다. PyInstaller onefile은 부트로더 아래에
 * 실제 프로세스가 하나 더 있어 트리째(/T) 끝내야 한다. 한글은 COM이 띄워 워커의 자식이
 * 아니므로, 워커가 알려 준 PID(hwpPid 이벤트)로 따로 끝낸다 — 사용자가 연 한글은 건드리지
 * 않는다.
 */
function killMerge(job: NonNullable<typeof current>) {
  const pids = [job.child.pid, job.hwpPid].filter((p): p is number => typeof p === "number");
  for (const pid of pids) {
    execFile("taskkill", ["/PID", String(pid), "/T", "/F"], { windowsHide: true }, () => {});
  }
}

export const hwpMergeModule: ApiModule = {
  id: "hwp-merger",

  register(app: Express) {
    /**
     * POST /api/hwp-merge/scan
     * Body: { paths: string[] }   (드롭된 파일·폴더의 절대 경로)
     * 응답: { success: true, files: [...], hangul: boolean }
     */
    app.post("/api/hwp-merge/scan", async (req, res) => {
      const paths: string[] = Array.isArray(req.body?.paths) ? req.body.paths.map(String) : [];
      if (paths.length === 0) {
        return res.status(400).json({ error: "추가할 파일이나 폴더가 없습니다." });
      }
      const dir = makeWorkDir("merge-scan");
      const jobPath = writeJob(dir, { paths });
      try {
        const { cmd, args } = getHwpWorkerCommand(["--merge-scan", jobPath]);
        const { stdout } = await execFileAsync(cmd, args, {
          maxBuffer: 1024 * 1024 * 50,
          timeout: 180000,
          windowsHide: true,
        });
        for (const line of stdout.split("\n")) {
          if (!line.trim()) continue;
          try {
            const data = JSON.parse(line);
            if (data.event === "mergeScan") {
              return res.json({ success: true, files: data.files || [], hangul: data.hangul !== false });
            }
            if (data.event === "error") {
              return res.status(500).json({ error: data.error });
            }
          } catch {
            // 잘못된 줄은 무시
          }
        }
        res.status(500).json({ error: "워커에서 검사 결과를 받지 못했습니다." });
      } catch (e: any) {
        console.error("HWP merge scan error:", e);
        res.status(500).json({ error: "문서 검사 중 오류가 발생했습니다: " + e.message });
      } finally {
        removeDir(dir);
      }
    });

    /**
     * POST /api/hwp-merge/run
     * Body: { files: string[], format: "hwp"|"hwpx", divider: boolean, oddStart: boolean,
     *         clean?: "selective"|"all" }  — clean이 있으면 합치기 전에 문서마다 삽입그림을 정리
     * 응답: NDJSON 스트리밍 — 워커 이벤트를 그대로 흘리고 마지막에
     *       { event: "complete", outputPath, outputDir, code, cancelled }
     */
    app.post("/api/hwp-merge/run", (req, res) => {
      if (current) {
        return res.status(409).json({ error: "이미 합치는 중입니다." });
      }
      const files: string[] = Array.isArray(req.body?.files) ? req.body.files.map(String) : [];
      if (files.length === 0) {
        return res.status(400).json({ error: "합칠 문서를 하나 이상 선택하세요." });
      }
      const missing = files.find((f) => !fs.existsSync(f));
      if (missing) {
        return res.status(400).json({ error: `파일을 찾을 수 없습니다: ${missing}` });
      }
      const format = req.body?.format === "hwpx" ? "hwpx" : "hwp";
      const outputDir = path.dirname(files[0]);
      const outputPath = uniqueOutputPath(outputDir, `.${format}`);

      const dir = makeWorkDir("merge-run");
      const jobPath = writeJob(dir, {
        files,
        output: outputPath,
        format,
        divider: req.body?.divider === true,
        oddStart: req.body?.oddStart === true,
        clean: req.body?.clean === "selective" || req.body?.clean === "all" ? req.body.clean : "",
        workDir: dir,
      });

      res.setHeader("Content-Type", "application/x-ndjson; charset=utf-8");
      res.setHeader("Transfer-Encoding", "chunked");
      res.write(JSON.stringify({ event: "output", outputPath, outputDir }) + "\n");

      const { cmd, args } = getHwpWorkerCommand(["--merge", jobPath]);
      const child = spawn(cmd, args, { windowsHide: true });
      const job = { child, cancelled: false } as NonNullable<typeof current>;
      current = job;

      // 워커가 띄운 한글의 PID(취소 때 끝낼 대상)와 저장 성공 여부를 줄 단위로 읽어 둔다.
      let buffer = "";
      let saved = false;
      child.stdout.on("data", (chunk: Buffer) => {
        res.write(chunk);
        buffer += chunk.toString("utf-8");
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          try {
            const data = JSON.parse(line);
            if (data.event === "hwpPid") job.hwpPid = data.pid;
            if (data.event === "saved") saved = true;
          } catch {
            // 잘못된 줄은 무시
          }
        }
      });
      child.stderr.on("data", (data) => {
        console.error(`HWP merge worker stderr: ${data}`);
      });

      let finished = false;
      const finish = (code: number | null, error?: string) => {
        if (finished) return;
        finished = true;
        current = null;
        if (job.cancelled && job.hwpPid) {
          // 취소: 워커가 끝난 뒤에도 한글이 남아 있으면 마저 끝낸다.
          execFile("taskkill", ["/PID", String(job.hwpPid), "/T", "/F"], { windowsHide: true }, () => {});
        }
        if (!saved && fs.existsSync(outputPath)) {
          // 저장 도중 멈췄거나 취소된 반쪽짜리 결과는 남기지 않는다(이번에 새로 고른 이름).
          fs.rm(outputPath, { force: true }, () => {});
        }
        if (error) {
          res.write(JSON.stringify({ event: "error", error }) + "\n");
        } else if (!job.cancelled && code !== 0 && code !== 1 && code !== 3) {
          // 1(실패)·3(한글 응답 없음)은 워커가 error/hang 이벤트로 이미 알렸다.
          res.write(
            JSON.stringify({ event: "error", error: `워커가 비정상 종료되었습니다 (코드: ${code})` }) + "\n"
          );
        }
        res.write(
          JSON.stringify({
            event: "complete",
            outputPath: saved ? outputPath : "",
            outputDir,
            code,
            cancelled: job.cancelled,
          }) + "\n"
        );
        res.end();
        removeDir(dir);
      };
      child.on("close", (code) => finish(code));
      child.on("error", (err) => {
        console.error("HWP merge worker spawn error:", err);
        finish(null, "워커 실행 실패: " + err.message);
      });
    });

    /** POST /api/hwp-merge/cancel — 진행 중인 합치기를 멈춘다. */
    app.post("/api/hwp-merge/cancel", (_req, res) => {
      if (!current) return res.json({ success: true, running: false });
      current.cancelled = true;
      killMerge(current);
      res.json({ success: true, running: true });
    });
  },
};
