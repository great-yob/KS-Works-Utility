import type { Express } from "express";
import type { ApiModule } from "./types";
import { getHwpWorkerCommand, makeWorkDir, removeWorkDir } from "./shared";
import { spawn, execFile, type ChildProcess } from "child_process";
import path from "path";
import fs from "fs";

/**
 * 목차 검토의 백엔드 API 모듈. 실제 검토는 HWP 워커(toc_check.py)가 한다 — 문서를 읽고
 * (HWP/HWPX는 직접, PDF는 pdfium), 쪽번호는 숨긴 한글이 그린 쪽(있을 때)과 PDF에 찍힌
 * 쪽번호로 확인한다. 원본은 읽기만 하고 아무것도 쓰지 않는다.
 *
 * 엔드포인트:
 *   POST /api/toc-check/pair   — 첨부한 파일 옆에 같은 이름의 짝(HWP↔PDF)이 있는지
 *   POST /api/toc-check/run    — 검토 (NDJSON 스트리밍: progress · hwpPid · result | error, 끝에 complete)
 *   POST /api/toc-check/cancel — 중단(워커와 워커가 띄운 한글만 끝냄)
 *
 * 규칙과 실측: docs/modules/toc-check.md
 */

const HWP_EXT = new Set([".hwp", ".hwpx"]);

let current: { child: ChildProcess; hwpPid?: number; cancelled: boolean } | null = null;

/** 워커(트리째)와 워커가 COM으로 띄운 한글을 끝낸다. 사용자가 연 한글은 건드리지 않는다. */
function killCheck(job: NonNullable<typeof current>) {
  const pids = [job.child.pid, job.hwpPid].filter((p): p is number => typeof p === "number");
  for (const pid of pids) {
    execFile("taskkill", ["/PID", String(pid), "/T", "/F"], { windowsHide: true }, () => {});
  }
}

/** "이름.hwp" 옆의 "이름.pdf"(또는 그 반대). 없으면 "". */
function findPair(file: string): string {
  const ext = path.extname(file).toLowerCase();
  const base = file.slice(0, file.length - ext.length);
  const wanted = HWP_EXT.has(ext) ? [".pdf"] : ext === ".pdf" ? [".hwp", ".hwpx"] : [];
  for (const w of wanted) {
    for (const cand of [base + w, base + w.toUpperCase()]) {
      if (fs.existsSync(cand)) return cand;
    }
  }
  return "";
}

export const tocCheckModule: ApiModule = {
  id: "toc-check",

  register(app: Express) {
    /** POST /api/toc-check/pair  Body: { path } → { success, pair: string } */
    app.post("/api/toc-check/pair", (req, res) => {
      const p = typeof req.body?.path === "string" ? req.body.path : "";
      res.json({ success: true, pair: p ? findPair(p) : "" });
    });

    /**
     * POST /api/toc-check/run
     * Body: { hwp: string, pdf: string }   (첨부한 파일의 절대 경로, 둘 다 — 사용자 결정 2026-12-23)
     * 응답: NDJSON — 워커 이벤트를 그대로 흘리고 마지막에 { event: "complete", code, cancelled }
     */
    app.post("/api/toc-check/run", (req, res) => {
      if (current) {
        return res.status(409).json({ error: "이미 검토하는 중입니다." });
      }
      const hwp = typeof req.body?.hwp === "string" ? req.body.hwp : "";
      const pdf = typeof req.body?.pdf === "string" ? req.body.pdf : "";
      if (!hwp || !pdf) {
        return res.status(400).json({ error: "HWP와 PDF를 모두 첨부하세요." });
      }
      if (!HWP_EXT.has(path.extname(hwp).toLowerCase())) {
        return res.status(400).json({ error: "HWP 자리에는 .hwp/.hwpx 파일만 넣을 수 있습니다." });
      }
      if (path.extname(pdf).toLowerCase() !== ".pdf") {
        return res.status(400).json({ error: "PDF 자리에는 .pdf 파일만 넣을 수 있습니다." });
      }
      const missing = [hwp, pdf].find((f) => !fs.existsSync(f));
      if (missing) {
        return res.status(400).json({ error: `파일을 찾을 수 없습니다: ${missing}` });
      }

      const dir = makeWorkDir("toc-check");
      const jobPath = path.join(dir, "job.json");
      fs.writeFileSync(jobPath, JSON.stringify({ hwp, pdf }), "utf-8");

      res.setHeader("Content-Type", "application/x-ndjson; charset=utf-8");
      res.setHeader("Transfer-Encoding", "chunked");

      const { cmd, args } = getHwpWorkerCommand(["--toc-check", jobPath]);
      const child = spawn(cmd, args, { windowsHide: true });
      const job: NonNullable<typeof current> = { child, cancelled: false };
      current = job;

      let buffer = "";
      let answered = false; // result 또는 error 이벤트를 워커가 보냈는지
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
            if (data.event === "result" || data.event === "error") answered = true;
          } catch {
            // 잘못된 줄은 무시
          }
        }
      });
      child.stderr.on("data", (data) => {
        console.error(`TOC check worker stderr: ${data}`);
      });

      let finished = false;
      const finish = (code: number | null, error?: string) => {
        if (finished) return;
        finished = true;
        current = null;
        if (job.hwpPid && (job.cancelled || code !== 0)) {
          // 워커가 끝난 뒤에도 그 한글이 남아 있으면 마저 끝낸다(평소엔 워커가 닫고 끝냄).
          execFile("taskkill", ["/PID", String(job.hwpPid), "/T", "/F"], { windowsHide: true }, () => {});
        }
        if (error) {
          res.write(JSON.stringify({ event: "error", error }) + "\n");
        } else if (!job.cancelled && !answered) {
          res.write(
            JSON.stringify({ event: "error", error: `워커가 비정상 종료되었습니다 (코드: ${code})` }) + "\n"
          );
        }
        res.write(JSON.stringify({ event: "complete", code, cancelled: job.cancelled }) + "\n");
        res.end();
        removeWorkDir(dir);
      };
      child.on("close", (code) => finish(code));
      child.on("error", (err) => {
        console.error("TOC check worker spawn error:", err);
        finish(null, "워커 실행 실패: " + err.message);
      });
    });

    /** POST /api/toc-check/cancel — 진행 중인 검토를 멈춘다. */
    app.post("/api/toc-check/cancel", (_req, res) => {
      if (!current) return res.json({ success: true, running: false });
      current.cancelled = true;
      killCheck(current);
      res.json({ success: true, running: true });
    });
  },
};
