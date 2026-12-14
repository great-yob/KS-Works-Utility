import React, { useRef, useState, DragEvent } from "react";
import {
  UploadCloud,
  Sliders,
  Terminal,
  AlertCircle,
  CheckCircle,
  RotateCcw,
  FolderOpen,
  GripVertical,
  ChevronUp,
  ChevronDown,
  X,
  ArrowDownAZ,
  Plus,
  Save,
  Sparkles,
  Check,
} from "lucide-react";
import ResetButton from "../components/ResetButton";
import LogView, { log, CHIP_BASE, type LogEntry } from "../components/LogView";
import { useReportBusy } from "../widget/useWidget";

/* ─────────────── 타입 ─────────────── */

/** 워커(--merge-scan)가 미리 검사한 문서. status가 ok가 아니면 한글이 멈추거나 열지 못한다. */
type ScanFile = {
  path: string;
  name: string;
  title: string;
  folder: string;
  size: number;
  format: string;
  status: "ok" | "encrypted" | "broken" | "notHwp" | "empty" | "unreadable";
  message: string;
  distribution: boolean;
  previous: "merge" | "convert" | null;
};

type MergeFile = ScanFile & {
  id: string;
  checked: boolean;
  pages?: number; // 한글로 열어 센 원본 쪽 수
  range?: [number, number]; // 합본에서 차지한 쪽
  mismatch?: boolean; // 합본에서의 쪽 수가 원본과 다름
  outcome?: "ok" | "fail" | "skip" | "hang";
  note?: string;
};

type Status = "idle" | "scanning" | "ready" | "merging" | "done" | "error";

/**
 * 합치는 방식 — 둘 중 하나. '합본'은 '각 파일 홀수 시작' 스위치를 따로 갖고,
 * '합본 + 간지'는 늘 홀수 쪽에서 시작한다(간지가 오른쪽 면, 뒷면은 빈 쪽).
 */
type MergeMode = "plain" | "divider";

/**
 * 삽입그림 정리 — 합치기 전에 문서마다 삽입그림을 정리한다(삽입그림 정리기와 같은 처리).
 * 원본은 그대로 두고 작업용 사본을 정리해 합치며, 정리에 실패하거나 정리 후 쪽 수가
 * 달라진 문서는 원본을 넣는다. 다시 누르면 꺼진다.
 */
type CleanMode = "" | "selective" | "all";
const CLEAN_OPTIONS: { id: Exclude<CleanMode, "">; label: string; desc: string }[] = [
  { id: "selective", label: "선택 정리 (JPG)", desc: "문제 그림만 JPG로 정리" },
  { id: "all", label: "전체 정리 (JPG+사이즈)", desc: "모든 그림 JPG + 용량 줄이기" },
];

type Options = { mode: MergeMode; oddStart: boolean; clean: CleanMode; format: "hwp" | "hwpx" };
const DEFAULT_OPTIONS: Options = { mode: "plain", oddStart: false, clean: "", format: "hwp" };

/** 옵션 카드의 선택/비선택 모양(삽입그림 정리기의 옵션 카드와 같음). */
const cardClass = (on: boolean) =>
  `rounded-xl border transition-all ${
    on
      ? "bg-emerald-500/20 border-emerald-400/30 text-emerald-400 font-semibold shadow-md shadow-emerald-500/15"
      : "bg-fill border-transparent hover:bg-fill-strong text-slate-300 font-medium"
  }`;

const collator = new Intl.Collator("ko", { numeric: true, sensitivity: "base" });
const keyOf = (p: string) => p.toLowerCase();
const baseName = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() || p;
/** 로그용 문서 이름(확장자 없이) */
const stem = (name: string) => name.replace(/\.hwpx?$/i, "");

const STEP_LABEL: Record<string, string> = {
  start: "한글 실행",
  open: "문서 확인",
  prepare: "문서 준비",
  divider: "간지 넣기",
  insert: "끼워 넣기",
  save: "저장",
};

/** 문제 있는 문서의 짧은 표시. 자세한 이유는 마우스를 올리면 보인다. */
const STATUS_BADGE: Record<Exclude<ScanFile["status"], "ok">, string> = {
  encrypted: "암호",
  broken: "손상",
  notHwp: "한글 문서 아님",
  empty: "빈 파일",
  unreadable: "읽기 불가",
};

const pageChip = (start: number, end: number) => (start === end ? `${start}p` : `${start}–${end}p`);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/* ─────────────── 컴포넌트 ─────────────── */

export default function HwpMerger() {
  const [files, setFiles] = useState<MergeFile[]>([]);
  const [status, setStatus] = useState<Status>("idle");
  const [hangul, setHangul] = useState(true);
  const [options, setOptions] = useState<Options>(DEFAULT_OPTIONS);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [progress, setProgress] = useState({ done: 0, total: 0, label: "" });
  const [summary, setSummary] = useState<{ merged: number; failed: number; mismatches: number; pages: number } | null>(
    null
  );
  const [output, setOutput] = useState({ path: "", dir: "" });
  const [errorMessage, setErrorMessage] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const [dragRow, setDragRow] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<{ id: string; after: boolean } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const busy = status === "merging" || status === "scanning";
  useReportBusy(busy); // 독의 작업 중 점
  const selected = files.filter((f) => f.checked && f.status === "ok");
  const addLogs = (...entries: LogEntry[]) => setLogs((prev) => [...prev, ...entries]);

  /* ── 파일 추가 (드롭·선택) ── */

  const pathOf = (file: File): string =>
    (window as any).electronAPI ? (window as any).electronAPI.getPathForFile(file) : (file as any).path;

  const addPaths = async (paths: string[]) => {
    if (paths.length === 0) return;
    setStatus("scanning");
    try {
      const res = await fetch("/api/hwp-merge/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || "문서를 검사하지 못했습니다.");
      setHangul(data.hangul !== false);

      const known = new Set(files.map((f) => f.id));
      const incoming: MergeFile[] = (data.files as ScanFile[])
        .filter((f) => !known.has(keyOf(f.path)))
        .map((f) => ({ ...f, id: keyOf(f.path), checked: f.status === "ok" && !f.previous }));
      const problems = incoming.filter((f) => f.status !== "ok");
      const previous = incoming.filter((f) => f.status === "ok" && f.previous);

      const entries: LogEntry[] = [];
      if (incoming.length === 0) {
        entries.push(log("안내", "새로 추가할 문서 없음 (폴더는 바로 아래 문서만 읽음)"));
      } else {
        const note = previous.length ? ` · 이전 결과물 ${previous.length}개는 체크 해제` : "";
        entries.push(log("추가", `문서 ${incoming.length}개${note}`));
      }
      for (const f of problems) entries.push(log("제외", `${f.name}: ${f.message}`, "fail"));
      if (data.hangul === false) {
        entries.push(log("오류", "이 PC에 한글이 없어 합칠 수 없음", "fail"));
      }
      setFiles((prev) => [...prev, ...incoming]);
      addLogs(...entries);
      setStatus("ready");
    } catch (e: any) {
      addLogs(log("오류", e.message || "문서 검사 중 오류가 발생했습니다.", "fail"));
      setStatus(files.length ? "ready" : "idle");
    }
  };

  const isFileDrag = (e: DragEvent) => Array.from(e.dataTransfer.types || []).includes("Files");

  const handleDragOver = (e: DragEvent) => {
    if (!isFileDrag(e) || busy) return;
    e.preventDefault();
    if (!dragActive) setDragActive(true);
  };

  const handleDrop = (e: DragEvent) => {
    setDragActive(false);
    if (!isFileDrag(e) || busy) return;
    e.preventDefault();
    const paths = Array.from(e.dataTransfer.files).map(pathOf).filter(Boolean);
    addPaths(paths);
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const paths = Array.from(e.target.files || []).map(pathOf).filter(Boolean);
    e.target.value = "";
    addPaths(paths);
  };

  /* ── 목록 편집 ── */

  const edit = (fn: (list: MergeFile[]) => MergeFile[]) => {
    if (busy) return;
    setFiles((prev) => fn(prev.map((f) => ({ ...f }))));
  };

  const move = (id: string, delta: number) =>
    edit((list) => {
      const i = list.findIndex((f) => f.id === id);
      const j = i + delta;
      if (i < 0 || j < 0 || j >= list.length) return list;
      [list[i], list[j]] = [list[j], list[i]];
      return list;
    });

  const remove = (id: string) => edit((list) => list.filter((f) => f.id !== id));

  const toggle = (id: string) =>
    edit((list) => list.map((f) => (f.id === id && f.status === "ok" ? { ...f, checked: !f.checked } : f)));

  const allChecked = files.some((f) => f.status === "ok") && files.every((f) => f.status !== "ok" || f.checked);
  const toggleAll = () => edit((list) => list.map((f) => (f.status === "ok" ? { ...f, checked: !allChecked } : f)));

  const sortByName = () => edit((list) => [...list].sort((a, b) => collator.compare(a.name, b.name)));

  const dropRow = (targetId: string, after: boolean) => {
    const from = dragRow;
    setDragRow(null);
    setDropTarget(null);
    if (!from || from === targetId) return;
    edit((list) => {
      const moving = list.find((f) => f.id === from);
      if (!moving) return list;
      const rest = list.filter((f) => f.id !== from);
      const at = rest.findIndex((f) => f.id === targetId);
      rest.splice(after ? at + 1 : at, 0, moving);
      return rest;
    });
  };

  /* ── 합치기 ── */

  const startMerge = async () => {
    if (busy || selected.length === 0 || !hangul) return;
    const order = selected.map((f) => f.id);
    const byIndex = (i: number) => order[i];

    setFiles((prev) =>
      prev.map((f) => ({ ...f, range: undefined, mismatch: undefined, outcome: undefined, note: undefined }))
    );
    setStatus("merging");
    setSummary(null);
    setOutput({ path: "", dir: "" });
    setErrorMessage("");
    setProgress({ done: 0, total: 0, label: options.clean ? "그림 정리 준비" : "한글 실행 중" });
    const divider = options.mode === "divider";
    const oddStart = divider || options.oddStart;
    const cleanLabel = CLEAN_OPTIONS.find((o) => o.id === options.clean)?.label ?? "";
    const optionText = [
      divider ? "합본 + 간지" : "합본",
      !divider && oddStart ? "각 파일 홀수 시작" : "",
      cleanLabel,
      options.format.toUpperCase(),
    ]
      .filter(Boolean)
      .join(" · ");
    addLogs(log("시작", `문서 ${selected.length}개 · ${optionText}`));

    const patch = (index: number, fields: Partial<MergeFile>) => {
      const id = byIndex(index);
      setFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...fields } : f)));
    };

    // 문서별 그림 정리 결과 — 합친 줄에 한데 붙여 보여 준다(따로 줄을 늘리지 않게).
    const cleaned: Record<number, string> = {};
    let saved = { name: "", size: 0 };

    let outputDir = "";
    let finalStatus: Status = "done";
    try {
      const response = await fetch("/api/hwp-merge/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          files: selected.map((f) => f.path),
          format: options.format,
          divider,
          oddStart,
          clean: options.clean,
        }),
      });
      if (!response.ok || !response.body) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || "합본을 시작하지 못했습니다.");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = ""; // NDJSON 한 줄이 청크 경계에서 잘려도 이어붙이도록 버퍼링
      let sawError = false;

      while (true) {
        const { done, value } = await reader.read();
        buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
        const parts = buffer.split("\n");
        buffer = done ? "" : parts.pop() ?? "";

        for (const line of parts) {
          if (!line.trim()) continue;
          let data: any;
          try {
            data = JSON.parse(line);
          } catch {
            continue;
          }
          const name = stem(data.name || "");
          switch (data.event) {
            case "output":
              outputDir = data.outputDir || "";
              break;
            case "step":
              setProgress({ done: data.done, total: data.total, label: data.label });
              break;
            case "engine":
              addLogs(log("한글", `한글 ${data.name} 사용${data.major > 8 ? " (설치된 가장 높은 버전)" : ""}`));
              break;
            case "clean": {
              // 정리 실패는 합치기를 막지 않는다(원본을 넣음) → 주의. 확인할 그림은 오류로.
              if (data.ok) {
                const bits = [`그림 ${data.converted}개`];
                if (data.sized) bits.push(`사이즈 ${data.sized}`);
                if (data.rotated) bits.push(`회전 ${data.rotated}`);
                if (data.converted || data.rotated) {
                  cleaned[data.index] = bits.join(" · ");
                  addLogs(log("정리", `${name}: ${bits.join(" · ")}`, "success", { detail: true }));
                }
              } else if (!data.noImages) {
                addLogs(log("정리 실패", `${name}: ${data.message} → 원본으로 합침`, "warn"));
              }
              for (const issue of (data.issues as string[]) || []) {
                const m = /^(\d+)p (.*)$/.exec(issue);
                addLogs(
                  log("그림 확인", `${name} · ${m ? m[2] : issue}`, "fail", m ? { chip: `${m[1]}p`, chipTitle: "원본 문서의 쪽" } : {})
                );
              }
              break;
            }
            case "check":
              if (data.ok) {
                patch(data.index, { pages: data.pages });
                if (!data.cleaned) delete cleaned[data.index];
              } else {
                patch(data.index, { outcome: "skip", note: data.message });
                addLogs(log("제외", `${name}: ${data.message}`, "fail"));
              }
              break;
            case "warn":
              addLogs(log("주의", `${name}: ${data.message}`, "warn"));
              break;
            case "file":
              if (data.ok) {
                patch(data.index, {
                  outcome: "ok",
                  range: [data.start, data.end],
                  mismatch: data.mismatch,
                  pages: data.expected,
                });
                const chip = pageChip(data.start, data.end);
                const extra = cleaned[data.index] ? ` · 정리 ${cleaned[data.index]}` : "";
                addLogs(
                  data.mismatch
                    ? log("쪽 수 다름", `${name}: 원본 ${data.expected}쪽 → 합본 ${data.pages}쪽, 확인 필요`, "fail", {
                        chip,
                      })
                    : log("합침", `${name} · ${data.pages}쪽${extra}`, "success", { chip })
                );
              } else {
                patch(data.index, { outcome: "fail", note: data.message });
                addLogs(log("실패", `${name}: ${data.message}`, "fail"));
              }
              break;
            case "hang": {
              const where = STEP_LABEL[data.step] || "작업";
              if (typeof data.index === "number") {
                patch(data.index, { outcome: "hang", checked: false, note: "한글 응답 없음" });
              }
              addLogs(
                log(
                  "응답 없음",
                  data.name
                    ? `${name}: ${where} 중 한글이 ${data.seconds}초 넘게 멈춤 → 중단 (이 문서는 체크 해제됨)`
                    : `${where} 중 한글이 ${data.seconds}초 넘게 멈춤 → 중단`,
                  "fail"
                )
              );
              sawError = true;
              break;
            }
            case "saved":
              setOutput((prev) => ({ ...prev, path: data.outputPath }));
              saved = { name: baseName(data.outputPath), size: data.size };
              break;
            case "done":
              setSummary({
                merged: data.merged,
                failed: data.failed,
                mismatches: data.mismatches,
                pages: data.pages,
              });
              addLogs(
                log(
                  "완료",
                  `${saved.name} · 문서 ${data.merged}개 · ${data.pages}쪽 · ${formatBytes(saved.size)}`,
                  "success"
                )
              );
              break;
            case "error":
              sawError = true;
              addLogs(log("오류", data.error, "fail"));
              break;
            case "complete":
              outputDir = data.outputDir || outputDir;
              if (data.cancelled) {
                addLogs(log("취소", "합본 중단 — 만들던 합본은 지움", "warn"));
                finalStatus = "ready";
              } else if (!data.outputPath) {
                finalStatus = "error";
                if (!sawError) addLogs(log("오류", "합본을 만들지 못함", "fail"));
              }
              break;
          }
        }
        if (done) break;
      }
    } catch (e: any) {
      finalStatus = "error";
      addLogs(log("오류", e.message || "통신 오류로 중단됨", "fail"));
    }
    setOutput((prev) => ({ ...prev, dir: outputDir }));
    if (finalStatus === "error") setErrorMessage("합본을 만들지 못했습니다 — 로그를 확인하세요.");
    setStatus(finalStatus);
  };

  const cancelMerge = async () => {
    try {
      await fetch("/api/hwp-merge/cancel", { method: "POST" });
    } catch (e) {
      console.error(e);
    }
  };

  const openFolderPath = async (folderPath: string) => {
    if (!folderPath) return;
    try {
      await fetch("/api/open-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: folderPath }),
      });
    } catch (e) {
      console.error(e);
    }
  };

  /* ── 초기화 ── */

  const resetOptions = () => setOptions(DEFAULT_OPTIONS);

  const resetFiles = () => {
    setFiles([]);
    setLogs([]);
    setSummary(null);
    setOutput({ path: "", dir: "" });
    setErrorMessage("");
    setProgress({ done: 0, total: 0, label: "" });
    setStatus("idle");
  };

  const resetResult = () => {
    setFiles((prev) =>
      prev.map((f) => ({ ...f, range: undefined, mismatch: undefined, outcome: undefined, note: undefined }))
    );
    setLogs([]);
    setSummary(null);
    setOutput({ path: "", dir: "" });
    setErrorMessage("");
    setProgress({ done: 0, total: 0, label: "" });
    setStatus(files.length ? "ready" : "idle");
  };

  /* ── 렌더링 ── */

  const pct = progress.total ? Math.round((progress.done / progress.total) * 100) : 0;
  const orderOf = new Map(selected.map((f, i) => [f.id, i + 1]));

  return (
    <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,7fr)] gap-4 flex-1 min-h-0 relative z-10">
      {/* ===== 옵션 ===== */}
      <section className="bg-well border border-line rounded-2xl p-4 flex flex-col min-h-0">
        <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-3 flex items-center gap-2 shrink-0">
          <Sliders className="w-[18px] h-[18px] text-emerald-400" /> 옵션
          <ResetButton onClick={resetOptions} disabled={busy} title="옵션 초기화" />
          </h3>

        <div className="flex-1 overflow-auto terminal-scroll pr-1 -mr-1 flex flex-col gap-2">
          {/* 합본 + 각 파일 홀수 시작 스위치 (카드 안의 두 버튼 — 버튼 안에 버튼을 넣지 않는다) */}
          <div className={`${cardClass(options.mode === "plain")} ${busy ? "opacity-50" : ""}`}>
            <button
              onClick={() => setOptions((o) => ({ ...o, mode: "plain" }))}
              disabled={busy}
              className="w-full px-3 pt-2.5 pb-1.5 text-left no-drag disabled:cursor-not-allowed"
            >
              <span className="block text-base">합본</span>
              <span className="text-[13px] opacity-70">각 파일 원본 형태로 합본</span>
            </button>
            <button
              role="switch"
              aria-checked={options.oddStart}
              onClick={() => setOptions((o) => ({ ...o, mode: "plain", oddStart: !o.oddStart }))}
              disabled={busy}
              title="각 파일이 홀수 쪽에서 시작 (양면 인쇄용 — 필요한 곳에 빈 쪽을 넣음)"
              className="w-full px-3 pt-1 pb-2.5 flex items-center gap-2 text-left no-drag disabled:cursor-not-allowed"
            >
              <span
                className={`relative w-9 h-5 shrink-0 rounded-full transition-colors ${
                  options.oddStart ? "bg-emerald-400" : "bg-ink/15"
                } ${options.mode === "plain" ? "" : "opacity-50"}`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white shadow transition-transform ${
                    options.oddStart ? "translate-x-4" : ""
                  }`}
                />
              </span>
              <span className={`text-sm ${options.oddStart && options.mode === "plain" ? "" : "opacity-70"}`}>
                각 파일 홀수 시작
              </span>
            </button>
          </div>

          <button
            onClick={() => setOptions((o) => ({ ...o, mode: "divider" }))}
            disabled={busy}
            className={`${cardClass(options.mode === "divider")} px-3 py-2.5 text-left no-drag disabled:opacity-50`}
          >
            <span className="block text-base">합본 + 간지</span>
            <span className="text-[13px] opacity-70">각 파일명으로 간지 생성</span>
          </button>

          <h3 className="mt-3 mb-1 text-slate-300 text-[15px] font-bold tracking-wide flex items-center gap-2">
            <Sparkles className="w-[18px] h-[18px] text-emerald-400" /> 삽입그림 정리
          </h3>
          {CLEAN_OPTIONS.map((opt) => {
            const on = options.clean === opt.id;
            return (
              <button
                key={opt.id}
                role="checkbox"
                aria-checked={on}
                onClick={() => setOptions((o) => ({ ...o, clean: o.clean === opt.id ? "" : opt.id }))}
                disabled={busy}
                title="합치기 전에 문서마다 삽입그림을 정리 (원본은 그대로 · 다시 누르면 끔)"
                className={`${cardClass(on)} px-3 py-2.5 flex items-center gap-2.5 text-left no-drag disabled:opacity-50`}
              >
                <span
                  className={`w-5 h-5 shrink-0 rounded-md border-2 flex items-center justify-center ${
                    on ? "bg-emerald-400 border-emerald-400" : "border-ink/25"
                  }`}
                >
                  {on && <Check className="w-4 h-4 text-slate-900" strokeWidth={3} />}
                </span>
                <span className="min-w-0">
                  <span className="block text-base">{opt.label}</span>
                  <span className="text-[13px] opacity-70">{opt.desc}</span>
                </span>
              </button>
            );
          })}

          <h3 className="mt-3 mb-1 text-slate-300 text-[15px] font-bold tracking-wide flex items-center gap-2">
            <Save className="w-[18px] h-[18px] text-emerald-400" /> 저장 형식
          </h3>
          <div className="grid grid-cols-2 gap-2">
            {(["hwp", "hwpx"] as const).map((fmt) => (
              <button
                key={fmt}
                onClick={() => setOptions((o) => ({ ...o, format: fmt }))}
                disabled={busy}
                className={`py-2 rounded-xl border text-base transition-all no-drag disabled:opacity-50 ${
                  options.format === fmt
                    ? "bg-emerald-500/20 border-emerald-400/30 text-emerald-400 font-semibold"
                    : "bg-fill border-transparent hover:bg-fill-strong text-slate-300"
                }`}
              >
                {fmt.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

      </section>

      {/* ===== Right: 파일 / 결과 ===== */}
      <div className="grid grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,2fr)_minmax(0,3fr)] gap-4 min-h-0 min-w-0">
        {/* ----- 파일 ----- */}
        <section
          onDragOver={handleDragOver}
          onDragLeave={() => setDragActive(false)}
          onDrop={handleDrop}
          className={`bg-panel border rounded-2xl p-4 flex flex-col min-h-0 transition-colors ${
            dragActive && files.length ? "border-emerald-400/60 bg-emerald-500/[0.06]" : "border-line"
          }`}
        >
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <UploadCloud className="w-[18px] h-[18px] text-emerald-400" /> 합본할 파일
            {files.length > 0 && (
              <span className="ml-auto normal-case tracking-normal font-medium text-slate-400">
                선택 <span className="text-emerald-400">{selected.length}</span> / {files.length}
              </span>
            )}
            <ResetButton
              onClick={resetFiles}
              disabled={busy}
              title="파일 초기화"
              className={files.length > 0 ? "ml-2" : "ml-auto"}
            />
          </h3>

          <input
            type="file"
            ref={fileInputRef}
            onChange={handleFileChange}
            accept=".hwp,.hwpx"
            multiple
            className="hidden"
          />

          {files.length === 0 ? (
            <div
              onClick={() => !busy && fileInputRef.current?.click()}
              className={`flex-1 min-h-[70px] border-2 border-dashed rounded-2xl flex flex-col items-center justify-center text-center px-3 transition-all cursor-pointer no-drag ${
                dragActive ? "border-emerald-400 bg-emerald-500/10" : "border-line-strong hover:border-ink/20 hover:bg-ink/[0.03]"
              }`}
            >
              <UploadCloud className="w-7 h-7 text-emerald-400 mb-1.5" />
              <p className="text-ink text-sm font-medium">
                {status === "scanning" ? "문서를 검사하는 중…" : "HWP/HWPX 파일 또는 폴더 첨부"}
              </p>
              <p className="text-slate-500 text-[13px] mt-0.5">
                이름순 정렬 · 순서는 목록에서 변경 가능
              </p>
            </div>
          ) : (
            <>
              <div className="shrink-0 flex items-center gap-1.5 mb-1.5 text-[13px]">
                <button
                  onClick={toggleAll}
                  disabled={busy}
                  className="px-2 py-1 rounded-md bg-fill hover:bg-fill-strong text-slate-300 disabled:opacity-40 no-drag"
                >
                  {allChecked ? "모두 해제" : "모두 선택"}
                </button>
                <button
                  onClick={sortByName}
                  disabled={busy}
                  className="px-2 py-1 rounded-md bg-fill hover:bg-fill-strong text-slate-300 disabled:opacity-40 flex items-center gap-1 no-drag"
                >
                  <ArrowDownAZ className="w-4 h-4" /> 이름순
                </button>
                <button
                  onClick={() => fileInputRef.current?.click()}
                  disabled={busy}
                  className="px-2 py-1 rounded-md bg-fill hover:bg-fill-strong text-slate-300 disabled:opacity-40 flex items-center gap-1 no-drag"
                >
                  <Plus className="w-4 h-4" /> 추가
                </button>
                <span className="ml-auto min-w-0 truncate text-slate-500 text-[13px]">
                  {status === "scanning" ? "검사 중…" : "끌어서 순서 변경 · 더 끌어 놓으면 추가"}
                </span>
              </div>

              <div className="flex-1 min-h-0 overflow-auto terminal-scroll bg-shade/20 border border-line rounded-xl p-1">
                {files.map((f, i) => {
                  const ok = f.status === "ok";
                  const order = orderOf.get(f.id);
                  const target = dropTarget?.id === f.id ? dropTarget : null;
                  return (
                    <div
                      key={f.id}
                      draggable={!busy}
                      onDragStart={(e) => {
                        e.dataTransfer.setData("application/x-merge-row", f.id);
                        e.dataTransfer.effectAllowed = "move";
                        setDragRow(f.id);
                      }}
                      onDragEnd={() => {
                        setDragRow(null);
                        setDropTarget(null);
                      }}
                      onDragOver={(e) => {
                        if (!dragRow) return;
                        e.preventDefault();
                        e.stopPropagation();
                        const box = e.currentTarget.getBoundingClientRect();
                        const after = e.clientY > box.top + box.height / 2;
                        if (target?.after !== after || !target) setDropTarget({ id: f.id, after });
                      }}
                      onDrop={(e) => {
                        if (!dragRow) return;
                        e.preventDefault();
                        e.stopPropagation();
                        dropRow(f.id, target?.after ?? false);
                      }}
                      title={f.note || f.message || f.path}
                      className={`group relative flex items-center gap-1.5 h-7 px-1 rounded-md text-sm no-drag ${
                        dragRow === f.id ? "opacity-40" : ""
                      } ${f.checked && ok ? "text-slate-200" : "text-slate-500"} ${
                        f.outcome === "fail" || f.outcome === "hang" ? "bg-red-500/10" : "hover:bg-ink/[0.04]"
                      }`}
                    >
                      {target && (
                        <span
                          className={`absolute left-1 right-1 h-0.5 bg-emerald-400 rounded ${
                            target.after ? "-bottom-px" : "-top-px"
                          }`}
                        />
                      )}
                      <GripVertical className="w-4 h-4 shrink-0 text-slate-600 cursor-grab" />
                      <input
                        type="checkbox"
                        checked={f.checked && ok}
                        disabled={!ok || busy}
                        onChange={() => toggle(f.id)}
                        className="accent-emerald-500 shrink-0"
                      />
                      <span className="w-5 shrink-0 text-right tabular-nums text-[13px] text-slate-500">
                        {order ?? ""}
                      </span>
                      <span className="truncate">{f.name}</span>
                      {!ok && (
                        <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>
                          {STATUS_BADGE[f.status as Exclude<ScanFile["status"], "ok">]}
                        </span>
                      )}
                      {ok && f.previous && (
                        <span className={`${CHIP_BASE} bg-fill-strong ring-ink/15 text-slate-300`}>
                          {f.previous === "merge" ? "이전 합본" : "변환본"}
                        </span>
                      )}
                      {ok && f.distribution && (
                        <span
                          className={`${CHIP_BASE} bg-amber-400/20 ring-amber-400/30`}
                          title="배포용 문서는 한글이 끼워 넣지 못할 수 있습니다"
                        >
                          배포용
                        </span>
                      )}
                      {f.outcome === "hang" && (
                        <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>응답 없음</span>
                      )}
                      {(f.outcome === "fail" || f.outcome === "skip") && (
                        <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>실패</span>
                      )}
                      <span className="ml-auto flex items-center gap-1 shrink-0">
                        {f.range && (
                          <span
                            className={`${CHIP_BASE} ${
                              f.mismatch ? "bg-red-500/30 ring-red-400/40" : "bg-emerald-400/20 ring-emerald-400/30"
                            }`}
                            title={f.mismatch ? `원본 ${f.pages}쪽과 다름` : "합본에서의 쪽"}
                          >
                            {pageChip(f.range[0], f.range[1])}
                          </span>
                        )}
                        {!f.range && f.pages !== undefined && (
                          <span className="text-[13px] text-slate-500 tabular-nums">{f.pages}쪽</span>
                        )}
                        <span className="text-[13px] text-slate-600 tabular-nums w-14 text-right">
                          {formatBytes(f.size)}
                        </span>
                        <span className="flex opacity-0 group-hover:opacity-100 transition-opacity">
                          <button
                            onClick={() => move(f.id, -1)}
                            disabled={busy || i === 0}
                            className="p-0.5 rounded hover:bg-fill-strong disabled:opacity-30"
                            title="위로"
                          >
                            <ChevronUp className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => move(f.id, 1)}
                            disabled={busy || i === files.length - 1}
                            className="p-0.5 rounded hover:bg-fill-strong disabled:opacity-30"
                            title="아래로"
                          >
                            <ChevronDown className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => remove(f.id)}
                            disabled={busy}
                            className="p-0.5 rounded hover:bg-red-500/20 hover:text-red-300 disabled:opacity-30"
                            title="목록에서 빼기"
                          >
                            <X className="w-4 h-4" />
                          </button>
                        </span>
                      </span>
                    </div>
                  );
                })}
              </div>

              <button
                onClick={startMerge}
                disabled={busy || selected.length === 0 || !hangul}
                title={selected.length === 0 ? "합본할 파일을 체크하세요" : undefined}
                className="shrink-0 mt-2 w-full bg-amber-500 hover:bg-amber-400 disabled:bg-fill-strong disabled:text-slate-500 disabled:shadow-none text-slate-900 font-bold py-2.5 rounded-xl shadow-lg shadow-amber-900/30 transition-all active:scale-95 no-drag"
              >
                {selected.length === 0 ? "합본할 파일을 체크하세요" : status === "done" ? "다시 합본" : "합본 시작"}
              </button>
            </>
          )}

        </section>

        {/* ----- 진행 및 결과 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <Terminal className="w-[18px] h-[18px] text-emerald-400" /> 진행 및 결과
            <ResetButton onClick={resetResult} disabled={busy} title="결과 초기화" />
          </h3>

          <div className="shrink-0 mb-2 flex items-center justify-center min-h-[40px]">
            {status === "merging" && (
              <div className="w-full flex items-center gap-3">
                <div className="flex-1">
                  <div className="flex justify-between text-[13px] mb-1">
                    <span className="text-amber-400 animate-pulse">{progress.label || "합치는 중…"}</span>
                    <span className="text-slate-400 tabular-nums">{pct}%</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-fill-strong overflow-hidden">
                    <div className="h-full bg-amber-400 transition-all duration-300" style={{ width: `${pct}%` }} />
                  </div>
                </div>
                <button
                  onClick={cancelMerge}
                  className="shrink-0 px-3 py-1.5 rounded-lg bg-fill hover:bg-red-500/20 text-slate-300 hover:text-red-300 text-sm no-drag"
                >
                  취소
                </button>
              </div>
            )}
            {status === "done" && summary && (
              <div className="flex flex-wrap items-center justify-center gap-2">
                <span
                  className={`flex items-center gap-1 font-bold text-base ${
                    summary.failed || summary.mismatches ? "text-red-400" : "text-emerald-400"
                  }`}
                >
                  {summary.failed || summary.mismatches ? (
                    <AlertCircle className="w-5 h-5" />
                  ) : (
                    <CheckCircle className="w-5 h-5" />
                  )}
                  합본 완료
                </span>
                <span className="bg-emerald-500/10 text-emerald-300 px-2.5 py-1 rounded-lg text-sm font-semibold">
                  {summary.merged}개 문서 · {summary.pages}쪽
                </span>
                {summary.failed > 0 && (
                  <span className="bg-red-500/15 text-red-300 ring-1 ring-red-400/30 px-2.5 py-1 rounded-lg text-sm font-semibold">
                    실패 {summary.failed}
                  </span>
                )}
                {summary.mismatches > 0 && (
                  <span className="bg-red-500/15 text-red-300 ring-1 ring-red-400/30 px-2.5 py-1 rounded-lg text-sm font-semibold">
                    쪽 수 다름 {summary.mismatches}
                  </span>
                )}
              </div>
            )}
            {status === "error" && (
              <p className="flex items-center gap-1.5 text-red-300 text-sm">
                <AlertCircle className="w-4 h-4 text-red-400" /> {errorMessage}
              </p>
            )}
            {(status === "idle" || status === "ready" || status === "scanning") && (
              <p className="text-slate-600 text-sm text-center px-2">
                {hangul
                  ? files.length
                    ? "'합본 시작'을 누르면 진행 상황이 표시됩니다"
                    : "문서를 추가하면 시작할 수 있습니다"
                  : "이 PC에 한글이 없어 합칠 수 없습니다"}
              </p>
            )}
          </div>

          <LogView entries={logs} accent="emerald" />

          <div className="flex gap-2 mt-3 shrink-0">
            {status === "done" && output.dir && (
              <button
                onClick={() => openFolderPath(output.dir)}
                className="flex-1 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold flex items-center justify-center gap-1.5 transition-colors no-drag"
              >
                <FolderOpen className="w-[18px] h-[18px]" /> 폴더 열기
              </button>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
