import path from "path";
import os from "os";
import fs from "fs";
import { execFile } from "child_process";

/**
 * Shared backend utilities used by every API module. Centralizes the
 * dev-vs-packaged path resolution that used to be copy-pasted across endpoints.
 */

/** True when running inside a packaged Electron app (asar). */
export function isPackaged(): boolean {
  // In dev, server.ts runs via tsx as ESM where __dirname is undefined; guard it
  // so path resolution falls back to process.cwd()/resources instead of throwing.
  // Packaged builds are bundled to CJS by esbuild, so __dirname is defined there.
  const dir = typeof __dirname !== "undefined" ? __dirname : "";
  return (
    dir.includes("app.asar") ||
    dir.includes("resources\\app") ||
    dir.includes("resources/app")
  );
}

/**
 * Resolve a path inside the bundled `resources/` directory. Works in dev
 * (process.cwd()/resources/...) and in a packaged app
 * (process.resourcesPath/resources/...). electron-builder ships `resources/`
 * as extraResources, i.e. outside the asar — see package.json `build`.
 */
export function getResourcePath(...segments: string[]): string {
  if (isPackaged()) {
    const resPath = (process as any).resourcesPath || path.join(__dirname, "..", "..");
    return path.join(resPath, "resources", ...segments);
  }
  return path.join(process.cwd(), "resources", ...segments);
}

/** Absolute path to the bundled Ghostscript console binary. */
export function getGhostscriptPath(): string {
  return getResourcePath("ghostscript", "bin", "gswin64c.exe");
}

/** Absolute path to the bundled Python image worker exe. */
export function getImageWorkerPath(): string {
  return getResourcePath("image_worker", "image_worker.exe");
}

/** Absolute path to the bundled Python HWP worker exe. */
export function getHwpWorkerPath(): string {
  return getResourcePath("hwp_worker", "hwp_worker.exe");
}

/**
 * How to launch the HWP worker with the given arguments. Uses the bundled exe
 * whenever it exists (even in dev); otherwise falls back to running
 * python_worker/hwp_worker.py with `python` in dev.
 */
export function getHwpWorkerCommand(args: string[]): { cmd: string; args: string[] } {
  const exePath = getHwpWorkerPath();
  if (fs.existsSync(exePath)) {
    return { cmd: exePath, args };
  }
  const pyScript = path.join(process.cwd(), "python_worker", "hwp_worker.py");
  if (fs.existsSync(pyScript)) {
    return { cmd: "python", args: [pyScript, ...args] };
  }
  // 그래도 없으면 exe 경로 그대로 (실행 오류는 호출한 쪽에서 알린다)
  return { cmd: exePath, args };
}

/** Shared scratch directory for all utilities. Created on import. */
export const tempDir = path.join(os.tmpdir(), "pdf-compressor-temp");
if (!fs.existsSync(tempDir)) {
  fs.mkdirSync(tempDir, { recursive: true });
}

/**
 * 하루 넘게 남은 작업 폴더·파일을 지운다. 정상 종료된 작업은 스스로 치우지만, 작업 중에 앱이
 * 강제 종료되면 남는다(PDF 변환의 PostScript 폴더가 830MB로 남아 있던 적이 있음, 2026-12).
 * 하루로 잡아 다른 창(개발 실행 등)에서 진행 중인 작업은 건드리지 않는다.
 */
function sweepStaleTemp(maxAgeMs = 24 * 60 * 60 * 1000) {
  const now = Date.now();
  let names: string[] = [];
  try { names = fs.readdirSync(tempDir); } catch { return; }
  for (const name of names) {
    const p = path.join(tempDir, name);
    try {
      if (now - fs.statSync(p).mtimeMs > maxAgeMs) fs.rm(p, { recursive: true, force: true }, () => {});
    } catch { /* 지우는 중 사라졌거나 잠김 — 다음 실행 때 다시 */ }
  }
}
sweepStaleTemp();

/** 작업마다 쓰는 임시 폴더(작업 정보 JSON 등). 끝나면 removeWorkDir로 통째로 지운다. */
export function makeWorkDir(prefix: string): string {
  const dir = path.join(tempDir, `${prefix}-${Date.now()}-${Math.round(Math.random() * 1e6)}`);
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

export function removeWorkDir(dir: string) {
  fs.rm(dir, { recursive: true, force: true }, () => {});
}

/** NDJSON 출력을 이벤트 배열로(잘못된 줄은 건너뜀). */
export function parseNdjson(text: string): any[] {
  const events: any[] = [];
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    try {
      events.push(JSON.parse(line));
    } catch {
      // 잘못된 줄은 무시
    }
  }
  return events;
}

/**
 * HWP 워커를 `<명령> <job.json>` 형식으로 한 번 실행하고 NDJSON 이벤트를 돌려준다
 * (--merge-scan, --cover-info, --cover-make, --pdf-info 처럼 금방 끝나는 명령용). 워커가 0이 아닌
 * 코드로 끝나도 출력한 이벤트(대개 error)는 그대로 돌려주고, 실행 자체가 안 되면 예외를 던진다.
 */
export function runHwpWorkerJob(command: string, job: object, timeoutMs = 120000): Promise<any[]> {
  const dir = makeWorkDir("job");
  const jobPath = path.join(dir, "job.json");
  fs.writeFileSync(jobPath, JSON.stringify(job), "utf-8");
  const { cmd, args } = getHwpWorkerCommand([command, jobPath]);
  return new Promise((resolve, reject) => {
    execFile(
      cmd,
      args,
      { maxBuffer: 1024 * 1024 * 50, timeout: timeoutMs, windowsHide: true, encoding: "utf-8" },
      (error, stdout) => {
        removeWorkDir(dir);
        const events = parseNdjson(stdout || "");
        if (events.length === 0 && error) {
          reject(error);
        } else {
          resolve(events);
        }
      }
    );
  });
}

/**
 * Electron 클립보드(서버가 Electron 메인 프로세스 안에서 돌 때만). 개발 모드(tsx, ESM)에는
 * require가 없거나 electron 패키지가 실행 파일 경로 문자열만 돌려주므로 null.
 */
export function electronClipboard(): { readBuffer(format: string): Buffer; clear(): void } | null {
  try {
    const electron = require("electron");
    return electron && typeof electron === "object" && electron.clipboard ? electron.clipboard : null;
  } catch {
    return null;
  }
}
