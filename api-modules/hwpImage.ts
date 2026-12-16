import type { Express } from "express";
import type { ApiModule } from "./types";
import { getHwpWorkerCommand, runHwpWorkerJob } from "./shared";
import { spawn, execFile } from "child_process";
import path from "path";
import fs from "fs";
import util from "util";

const execFileAsync = util.promisify(execFile);

/**
 * HWP/HWPX 문서 내 이미지 변환 유틸리티의 백엔드 API 모듈.
 *
 * 엔드포인트:
 *   POST /api/hwp-image/list    — 드롭된 파일·폴더를 문서 목록으로 펼치고 미리 검사(합본기·PDF 변환과 같은 검사)
 *   POST /api/hwp-image/scan    — 문서 내 이미지 목록 스캔
 *   POST /api/hwp-image/convert — 이미지 JPG 변환 (NDJSON 스트리밍)
 */

export const hwpImageModule: ApiModule = {
  id: "hwp-image-converter",

  register(app: Express) {
    /**
     * POST /api/hwp-image/list
     * Body: { paths: string[] }
     * 응답: { success, files: [{ path, name, folder, size, format, status, message, ... }] }
     * 폴더를 끌어 놓으면 그 폴더에 있던 지난 결과("(변환) …", "(변환+링크) …")는 빼고 펼친다 —
     * 다시 돌리면 "(변환) (변환) …"이 생기므로. 파일로 직접 고른 결과 문서는 그대로 둔다.
     */
    app.post("/api/hwp-image/list", async (req, res) => {
      const paths: string[] = Array.isArray(req.body?.paths) ? req.body.paths.map(String) : [];
      if (paths.length === 0) {
        return res.status(400).json({ error: "추가할 파일이나 폴더가 없습니다." });
      }
      try {
        const events = await runHwpWorkerJob("--merge-scan", { paths }, 180000);
        const scan = events.find((e) => e.event === "mergeScan");
        if (!scan) {
          return res
            .status(500)
            .json({ error: events.find((e) => e.event === "error")?.error || "워커에서 검사 결과를 받지 못했습니다." });
        }
        const key = (p: string) => path.resolve(p).toLowerCase();
        const droppedDirs = new Set(
          paths.filter((p) => {
            try {
              return fs.statSync(p).isDirectory();
            } catch {
              return false;
            }
          }).map(key)
        );
        const direct = new Set(paths.map(key));
        const files = (scan.files || []).filter(
          (f: any) =>
            direct.has(key(f.path)) ||
            !droppedDirs.has(key(path.dirname(f.path))) ||
            !/^\(변환(\+링크)?\) /.test(path.basename(f.path))
        );
        res.json({ success: true, files });
      } catch (e: any) {
        console.error("HWP image list error:", e);
        res.status(500).json({ error: "문서 검사 중 오류가 발생했습니다: " + (e?.message || e) });
      }
    });

    /**
     * POST /api/hwp-image/scan
     * Body: { path: string }
     * 응답: { success: true, images: [...], fileType: "hwp"|"hwpx" }
     */
    app.post("/api/hwp-image/scan", async (req, res) => {
      try {
        const filePath: string = req.body.path;
        if (!filePath || !fs.existsSync(filePath)) {
          return res.status(400).json({ error: "파일을 찾을 수 없습니다." });
        }

        const ext = path.extname(filePath).toLowerCase();
        if (ext !== ".hwp" && ext !== ".hwpx") {
          return res.status(400).json({ error: "HWP 또는 HWPX 파일만 지원합니다." });
        }

        const { cmd, args } = getHwpWorkerCommand(["--scan", "--input", filePath]);

        // 수백 MB급 HWP는 워커가 임시 복사 후 여는 구조라 30초로는 부족할 수 있다
        const { stdout } = await execFileAsync(cmd, args, {
          maxBuffer: 1024 * 1024 * 50,
          timeout: 180000,
        });

        // NDJSON에서 scan 이벤트 파싱
        const lines = stdout.split("\n").filter((l: string) => l.trim());
        let scanResult: any = null;

        for (const line of lines) {
          try {
            const data = JSON.parse(line);
            if (data.event === "scan") {
              scanResult = data;
            } else if (data.event === "error") {
              return res.status(500).json({ error: data.error });
            }
          } catch {
            // JSON 파싱 오류 무시
          }
        }

        if (scanResult) {
          res.json({
            success: true,
            images: scanResult.images || [],
            // 그림 개체로 꺼낼 수 있는 셀 배경 그림 수 — 추가 기능 '셀 배경그림 꺼내기'
            cellFills: scanResult.cellFills || 0,
            fileType: ext.replace(".", ""),
          });
        } else {
          res.status(500).json({ error: "워커에서 스캔 결과를 받지 못했습니다." });
        }
      } catch (e: any) {
        console.error("HWP scan error:", e);
        // 파이썬 워커가 에러 JSON을 stdout에 출력하고 종료코드 1을 반환한 경우 e.stdout에 결과가 있습니다.
        if (e.stdout) {
          try {
            const lines = e.stdout.split("\n").filter((l: string) => l.trim());
            for (const line of lines) {
              const data = JSON.parse(line);
              if (data.event === "error" && data.error) {
                return res.status(500).json({ error: data.error });
              }
            }
          } catch {
            // ignore JSON parse error
          }
        }
        res.status(500).json({ error: "스캔 중 오류가 발생했습니다: " + e.message });
      }
    });

    /**
     * POST /api/hwp-image/convert
     * Body: { path: string, mode: "selective"|"all", sizeAdjust?: boolean, link?: boolean, cellFill?: boolean }
     * link: 정리한 뒤 문서 안의 그림을 "링크 이미지" 폴더로 꺼내 연결 그림으로 바꿈(UI '링크 걸기').
     * cellFill: 정리하기 전에 표 셀의 배경 그림을 일반 그림 개체로 바꿈(UI '셀 배경그림 꺼내기').
     * 응답: NDJSON 스트리밍
     */
    app.post("/api/hwp-image/convert", async (req, res) => {
      try {
        const filePath: string = req.body.path;
        const mode: string = req.body.mode || "selective";
        const sizeAdjust: boolean = req.body.sizeAdjust === true;
        const link: boolean = req.body.link === true;
        const cellFill: boolean = req.body.cellFill === true;

        if (!filePath || !fs.existsSync(filePath)) {
          return res.status(400).json({ error: "파일을 찾을 수 없습니다." });
        }

        const ext = path.extname(filePath).toLowerCase();
        if (ext !== ".hwp" && ext !== ".hwpx") {
          return res.status(400).json({ error: "HWP 또는 HWPX 파일만 지원합니다." });
        }

        // 출력 경로: 원본 옆에 "(변환) 원본이름.hwp/hwpx". 링크 걸기를 켜면 그림이 빠진 다른 문서가
        // 되므로 "(변환+링크) 원본이름.hwp/hwpx"로 따로 저장한다(그림이 든 변환본을 덮어쓰지 않게).
        const dir = path.dirname(filePath);
        const baseName = path.basename(filePath, ext);
        const outputPath = path.join(dir, link ? `(변환+링크) ${baseName}${ext}` : `(변환) ${baseName}${ext}`);

        const workerArgs = ["--input", filePath, "--output", outputPath, "--mode", mode];
        if (sizeAdjust) workerArgs.push("--size-adjust");
        if (link) workerArgs.push("--link");
        if (cellFill) workerArgs.push("--cell-fill");
        const { cmd, args } = getHwpWorkerCommand(workerArgs);

        res.setHeader("Content-Type", "application/x-ndjson; charset=utf-8");
        res.setHeader("Transfer-Encoding", "chunked");

        const child = spawn(cmd, args);

        child.stdout.on("data", (data) => {
          res.write(data);
        });

        child.stderr.on("data", (data) => {
          console.error(`HWP Worker stderr: ${data}`);
        });

        child.on("close", (code) => {
          // 워커가 비정상 종료한 경우 에러 이벤트 추가
          if (code !== 0 && code !== null) {
            res.write(
              JSON.stringify({
                event: "error",
                error: `워커가 비정상 종료되었습니다 (코드: ${code})`,
              }) + "\n"
            );
          }
          // 최종 출력 경로 정보 전달
          res.write(
            JSON.stringify({
              event: "complete",
              outputPath,
              outputDir: dir,
            }) + "\n"
          );
          res.end();
        });

        child.on("error", (err) => {
          console.error("HWP Worker spawn error:", err);
          res.write(
            JSON.stringify({
              event: "error",
              error: "워커 실행 실패: " + err.message,
            }) + "\n"
          );
          res.end();
        });
      } catch (e: any) {
        console.error("HWP convert error:", e);
        res.write(
          JSON.stringify({
            event: "error",
            error: "서버 내부 오류: " + e.message,
          }) + "\n"
        );
        res.end();
      }
    });
  },
};
