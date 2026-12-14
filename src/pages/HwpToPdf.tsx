import React, { useEffect, useRef, useState, DragEvent } from "react";
import {
  UploadCloud,
  Sliders,
  Terminal,
  AlertCircle,
  CheckCircle,
  FolderOpen,
  X,
  ArrowDownAZ,
  Plus,
  Sparkles,
} from "lucide-react";
import ResetButton from "../components/ResetButton";
import LogView, { log, CHIP_BASE, type LogEntry } from "../components/LogView";
import { useReportBusy } from "../widget/useWidget";

/**
 * PDF 변환 (KS-AutoCover 이식). 고른 버전의 한글을 숨겨 띄워 문서를 열고 Adobe PDF 프린터로 인쇄한다 —
 * Acrobat의 인쇄 설정(경성인쇄용 등)이 그대로 쓰이고, 쪽마다 문서의 용지 크기대로 나온다.
 * 결과는 원본 옆의 "이름.pdf"(있으면 "이름 (1).pdf").
 *
 * 한글 버전에 따라 결과가 달라서(글자 모양·줄 배치) 사용자가 고른다. 트루타입 글꼴 다운로드 옵션
 * (자동/윤곽선)은 Adobe PDF 인쇄 기본 설정을 변환하는 동안만 바꾸고 끝나면 되돌린다.
 */

type ScanFile = {
  path: string;
  name: string;
  folder: string;
  size: number;
  format: string;
  status: "ok" | "encrypted" | "broken" | "notHwp" | "empty" | "unreadable";
  message: string;
  distribution: boolean;
};

type PdfFile = ScanFile & {
  id: string;
  checked: boolean;
  outcome?: "ok" | "fail";
  out?: string;
  note?: string;
  pages?: number; // 한글이 연 문서의 쪽 수
  sent?: number; // 인쇄 대기열로 보낸 쪽 수
  stage?: "printing" | "pdf" | "stitch"; // 인쇄 중 / 인쇄가 끝나 Adobe가 PDF를 만드는 중 / 찢어진 그림 합치는 중(2010)
  stitch?: { step: StitchStep; done: number; total: number };
};

/** 찢어진 그림 합치기(한글 2010) 단계: 1차 PDF에서 찾기 → PS에서 합치기 → 다시 PDF → 확인 */
type StitchStep = "scan" | "merge" | "distill" | "verify";
const STITCH_LABEL: Record<StitchStep, string> = {
  scan: "찢어진 그림 찾는 중",
  merge: "찢어진 그림 합치는 중",
  distill: "합친 그림으로 PDF 다시 만드는 중",
  verify: "합친 PDF 확인 중",
};

/** 지금 인쇄 중인 문서(한 번에 하나만 인쇄한다) — 예전 한글 '인쇄 중' 창이 보여 주던 쪽 진행. */
type Live = { index: number; name: string; page: number; pages: number; phase: "print" | "pdf" };

/** 진행 줄에 보이는 문서 — 인쇄 중이면 그 문서, 아니면 PDF를 만들거나 그림을 합치는 문서. */
type Shown = {
  name: string;
  page: number;
  pages: number;
  phase: "print" | "pdf" | "stitch";
  stitch?: PdfFile["stitch"];
};

type Version = { id: "2010" | "2007" | "2022"; major: number; installed: boolean; exe: string; registered: boolean };
type Status = "idle" | "scanning" | "ready" | "converting" | "done" | "error";
type Font = "auto" | "outline";
type Options = { version: Version["id"]; font: Font };

const DEFAULT_OPTIONS: Options = { version: "2010", font: "auto" };
const CANCELLED = "취소되었습니다"; // hwp_topdf가 취소한 문서에 다는 이유

const VERSION_CARDS: { id: Version["id"]; label: string; desc: string }[] = [
  { id: "2010", label: "한글 2010", desc: "기본" },
  { id: "2007", label: "한글 2007", desc: "" },
  { id: "2022", label: "한글 2022", desc: "" },
];

const FONT_OPTIONS: { id: Font; label: string }[] = [
  { id: "auto", label: "자동" },
  { id: "outline", label: "윤곽선" },
];

const cardClass = (on: boolean) =>
  `rounded-xl border transition-all ${
    on
      ? "bg-rose-500/20 border-rose-400/30 text-rose-300 font-semibold shadow-md shadow-rose-500/15"
      : "bg-fill border-transparent hover:bg-fill-strong text-slate-300 font-medium"
  }`;

const STATUS_BADGE: Record<Exclude<ScanFile["status"], "ok">, string> = {
  encrypted: "암호",
  broken: "손상",
  notHwp: "한글 문서 아님",
  empty: "빈 파일",
  unreadable: "읽기 불가",
};

const collator = new Intl.Collator("ko", { numeric: true, sensitivity: "base" });
const keyOf = (p: string) => p.toLowerCase();

/** " · 3, 15, 61쪽" — 많으면 앞 8개 + " 외 N곳" */
const pageList = (pages: unknown): string => {
  if (!Array.isArray(pages) || pages.length === 0) return "";
  const head = pages.slice(0, 8).join(", ");
  return ` · ${head}쪽${pages.length > 8 ? ` 외 ${pages.length - 8}곳` : ""}`;
};

/** 지난 변환의 결과·진행 표시를 지운 파일 */
const clearRun = (f: PdfFile): PdfFile => ({
  ...f,
  outcome: undefined,
  out: undefined,
  note: undefined,
  pages: undefined,
  sent: undefined,
  stage: undefined,
  stitch: undefined,
});

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function HwpToPdf() {
  const [files, setFiles] = useState<PdfFile[]>([]);
  const [status, setStatus] = useState<Status>("idle");
  const [options, setOptions] = useState<Options>(DEFAULT_OPTIONS);
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [printer, setPrinter] = useState(true);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [progress, setProgress] = useState({ done: 0, total: 0 });
  const [live, setLive] = useState<Live | null>(null);
  const [runOrder, setRunOrder] = useState<string[]>([]);
  const [summary, setSummary] = useState<{ made: number; failed: number; cancelled: number; pages: number } | null>(
    null
  );
  const [outputDir, setOutputDir] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const busy = status === "converting" || status === "scanning";
  useReportBusy(busy); // 독의 작업 중 점
  const selected = files.filter((f) => f.checked && f.status === "ok");
  const addLogs = (...entries: LogEntry[]) => setLogs((prev) => [...prev, ...entries]);
  const versionOf = (id: string) => versions?.find((v) => v.id === id);
  const engineOk = !!versionOf(options.version)?.installed;

  /* ── 설치된 한글 · 프린터 ── */

  useEffect(() => {
    let alive = true;
    fetch("/api/hwp-pdf/info")
      .then((r) => r.json())
      .then((data) => {
        if (!alive) return;
        if (!data.success) throw new Error(data.error || "한글 정보를 읽지 못했습니다.");
        const list = data.versions as Version[];
        setVersions(list);
        setPrinter(data.printer !== false);
        // 기본은 2010 — 없으면 설치된 첫 버전
        setOptions((o) =>
          list.find((v) => v.id === o.version)?.installed
            ? o
            : { ...o, version: list.find((v) => v.installed)?.id ?? o.version }
        );
        if (!list.some((v) => v.installed)) addLogs(log("오류", "이 PC에 한글이 없어 변환할 수 없음", "fail"));
        if (data.printer === false) addLogs(log("오류", "Adobe PDF 프린터가 없음 (Acrobat이 설치된 PC에서만 변환)", "fail"));
      })
      .catch((e) => {
        if (!alive) return;
        setVersions([]);
        addLogs(log("오류", e.message || "한글 정보를 읽지 못했습니다.", "fail"));
      });
    return () => {
      alive = false;
    };
  }, []);

  /* ── 파일 추가 ── */

  const pathOf = (file: File): string =>
    (window as any).electronAPI ? (window as any).electronAPI.getPathForFile(file) : (file as any).path;

  const addPaths = async (paths: string[]) => {
    if (paths.length === 0) return;
    setStatus("scanning");
    try {
      const res = await fetch("/api/hwp-pdf/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || "문서를 검사하지 못했습니다.");
      const known = new Set(files.map((f) => f.id));
      const incoming: PdfFile[] = (data.files as ScanFile[])
        .filter((f) => !known.has(keyOf(f.path)))
        .map((f) => ({ ...f, id: keyOf(f.path), checked: f.status === "ok" }));
      const problems = incoming.filter((f) => f.status !== "ok");
      // 추가된 문서는 목록에 보이므로 로그엔 안 남긴다 — 아무것도 안 늘었을 때의 안내와 제외 사유만
      const entries: LogEntry[] =
        incoming.length === 0 ? [log("안내", "새로 추가할 문서 없음 (폴더는 바로 아래 문서만 읽음)")] : [];
      for (const f of problems) entries.push(log("제외", `${f.name}: ${f.message}`, "fail"));
      setFiles((prev) => [...prev, ...incoming]);
      if (entries.length) addLogs(...entries);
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
    addPaths(Array.from(e.dataTransfer.files).map(pathOf).filter(Boolean));
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const paths = Array.from(e.target.files || []).map(pathOf).filter(Boolean);
    e.target.value = "";
    addPaths(paths);
  };

  /* ── 목록 편집 ── */

  const edit = (fn: (list: PdfFile[]) => PdfFile[]) => {
    if (busy) return;
    setFiles((prev) => fn(prev.map((f) => ({ ...f }))));
  };
  const remove = (id: string) => edit((list) => list.filter((f) => f.id !== id));
  const toggle = (id: string) =>
    edit((list) => list.map((f) => (f.id === id && f.status === "ok" ? { ...f, checked: !f.checked } : f)));
  const allChecked = files.some((f) => f.status === "ok") && files.every((f) => f.status !== "ok" || f.checked);
  const toggleAll = () => edit((list) => list.map((f) => (f.status === "ok" ? { ...f, checked: !allChecked } : f)));
  const sortByName = () => edit((list) => [...list].sort((a, b) => collator.compare(a.name, b.name)));

  /* ── 변환 ── */

  const startConvert = async () => {
    if (busy || selected.length === 0 || !engineOk || !printer) return;
    const order = selected.map((f) => f.id);
    const patch = (index: number, fields: Partial<PdfFile>) => {
      const id = order[index];
      setFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...fields } : f)));
    };

    const names = selected.map((f) => f.name);
    setFiles((prev) => prev.map(clearRun));
    setStatus("converting");
    setCancelling(false);
    setSummary(null);
    setOutputDir("");
    setErrorMessage("");
    setProgress({ done: 0, total: selected.length });
    setLive(null);
    setRunOrder(order);
    const fontLabel = FONT_OPTIONS.find((o) => o.id === options.font)?.label;
    addLogs(log("시작", `한글 ${options.version} · 글꼴 ${fontLabel} · 문서 ${selected.length}개`));

    let finalStatus: Status = "done";
    let dir = "";
    try {
      const response = await fetch("/api/hwp-pdf/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ files: selected.map((f) => f.path), version: options.version, font: options.font }),
      });
      if (!response.ok || !response.body) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || "변환을 시작하지 못했습니다.");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = ""; // NDJSON 한 줄이 청크 경계에서 잘려도 이어붙이도록 버퍼링
      let sawError = false;
      let made = 0;
      let failed = 0;
      let madePages = 0;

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
          switch (data.event) {
            case "pages":
              patch(data.index, { pages: data.pages || undefined });
              break;
            case "printing": {
              const pages = data.pages || 0;
              patch(data.index, { stage: "printing", sent: data.page, ...(pages ? { pages } : {}) });
              setLive({ index: data.index, name: names[data.index] ?? "", page: data.page, pages, phase: "print" });
              break;
            }
            case "stitching":
              // 인쇄가 끝난 문서의 PDF를 만든 뒤 찢어진 그림을 합치는 동안 — 멈춘 것처럼 보이지 않게
              patch(data.index, {
                stage: "stitch",
                stitch: { step: data.step as StitchStep, done: data.done || 0, total: data.total || 0 },
              });
              break;
            case "printed":
              patch(data.index, { stage: "pdf" });
              setLive((l) => (l && l.index === data.index ? { ...l, page: l.pages || l.page, phase: "pdf" } : l));
              break;
            case "file": {
              setProgress({ done: data.done, total: data.total });
              setLive((l) => (l && l.index === data.index ? null : l));
              if (data.ok) {
                made += 1;
                madePages += data.pages || 0;
                patch(data.index, { outcome: "ok", out: data.out, stage: undefined, stitch: undefined });
              } else if (data.error === CANCELLED) {
                patch(data.index, { note: data.error, stage: undefined, stitch: undefined }); // 취소는 실패로 치지 않는다
              } else {
                failed += 1;
                patch(data.index, { outcome: "fail", note: data.error, stage: undefined, stitch: undefined });
                addLogs(log("실패", `${data.name}: ${data.error}`, "fail"));
              }
              break;
            }
            case "stitch": {
              // 한글 2010이 띠로 나눠 인쇄해 찢어진 그림 → PostScript에서 한 장으로 합침(ps_stitch).
              // 성공은 한 줄로 짧게, 실패는 그림 단위(건너뛴 그림만 찢어진 채) — 남은 쪽과 이유만.
              const name = names[data.index] ?? "";
              if (data.ok) addLogs(log("조각", `${name}: 찢어진 그림 ${data.groups}개 합침`, "success"));
              if (data.skipped) {
                const where = pageList(data.skippedPages);
                const why = data.message ? ` — ${data.message}` : "";
                addLogs(log("조각", `${name}: 찢어진 채 남음 ${data.skipped}개${where}${why}`, "warn"));
              } else if (!data.ok) {
                addLogs(log("조각", `${name}: 찢어진 그림을 합치지 못함 — ${data.message}`, "warn"));
              }
              break;
            }
            case "warn":
              addLogs(log("주의", data.message, "warn"));
              break;
            case "done": {
              const skipped = data.cancelled ? data.total - data.made - failed : 0;
              setSummary({ made: data.made, failed, cancelled: skipped, pages: madePages });
              // 결과는 위 요약(PDF n개 · 쪽 · 실패 · 취소)에 나온다 — 요약이 안 뜨는 '하나도 못 만들고 취소'만 로그로
              if (data.cancelled && !data.made) addLogs(log("취소", "변환을 취소함 — 만든 PDF 없음", "warn"));
              break;
            }
            case "error":
              sawError = true;
              addLogs(log("오류", data.error, "fail"));
              break;
            case "complete":
              dir = data.outputDir || "";
              if (data.cancelled) {
                finalStatus = made ? "done" : "ready";
              } else if (made === 0) {
                finalStatus = "error";
                if (!sawError) addLogs(log("오류", "PDF를 만들지 못함", "fail"));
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
    setOutputDir(dir);
    setCancelling(false);
    setLive(null);
    setFiles((prev) => prev.map((f) => (f.stage ? { ...f, stage: undefined, stitch: undefined } : f)));
    if (finalStatus === "error") setErrorMessage("PDF를 만들지 못했습니다 — 로그를 확인하세요.");
    setStatus(finalStatus);
  };

  const cancelConvert = async () => {
    setCancelling(true);
    try {
      await fetch("/api/hwp-pdf/cancel", { method: "POST" });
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

  const resetOptions = () =>
    setOptions((o) => ({
      ...DEFAULT_OPTIONS,
      version: versionOf(DEFAULT_OPTIONS.version)?.installed
        ? DEFAULT_OPTIONS.version
        : versions?.find((v) => v.installed)?.id ?? o.version,
    }));

  const resetFiles = () => {
    setFiles([]);
    setLogs([]);
    setSummary(null);
    setOutputDir("");
    setErrorMessage("");
    setProgress({ done: 0, total: 0 });
    setStatus("idle");
  };

  const resetResult = () => {
    setFiles((prev) => prev.map(clearRun));
    setLogs([]);
    setSummary(null);
    setOutputDir("");
    setErrorMessage("");
    setProgress({ done: 0, total: 0 });
    setStatus(files.length ? "ready" : "idle");
  };

  /* ── 렌더링 ── */

  // 지금 문서: 보낸 쪽 / 전체 쪽. 전체: 모든 문서의 쪽 수를 알면 쪽 기준, 아니면 문서 기준(지금 문서는 쪽 비율만큼).
  // 100%는 PDF 파일이 실제로 생긴 뒤에만 — 모든 쪽을 보냈어도 PDF를 만들거나 그림을 합치는 동안은 99%
  // ("100%인데 PDF가 없어요" — 쪽을 다 보낸 뒤에도 Distiller·그림 합치기가 몇 분 걸릴 수 있다).
  const runFiles = runOrder.map((id) => files.find((f) => f.id === id)).filter(Boolean) as PdfFile[];
  const finished = (f: PdfFile) => !!f.outcome || !!f.note;
  const making = runFiles.find((f) => !finished(f) && (f.stage === "pdf" || f.stage === "stitch"));
  const shown: Shown | null =
    live && live.phase === "print"
      ? live
      : making
        ? {
            name: making.name,
            page: making.pages || making.sent || 0,
            pages: making.pages || 0,
            phase: making.stage === "stitch" ? "stitch" : "pdf",
            stitch: making.stitch,
          }
        : live;
  const livePct = shown
    ? shown.phase === "print" && shown.pages
      ? Math.min(99, Math.floor((shown.page / shown.pages) * 100))
      : shown.phase === "print"
        ? 0
        : 99
    : 0;
  const settled = (f: PdfFile) => finished(f) || f.stage === "pdf" || f.stage === "stitch";
  const allPagesKnown = runFiles.length > 0 && runFiles.every((f) => (f.pages ?? 0) > 0);
  const totalPages = allPagesKnown ? runFiles.reduce((s, f) => s + (f.pages ?? 0), 0) : 0;
  const donePages = allPagesKnown
    ? runFiles.reduce((s, f) => s + (settled(f) ? f.pages ?? 0 : Math.min(f.sent ?? 0, f.pages ?? 0)), 0)
    : 0;
  const docFraction =
    progress.total > 0
      ? Math.min(1, (progress.done + (live && live.phase === "print" && live.pages ? live.page / live.pages : 0)) / progress.total)
      : 0;
  const rawPct = allPagesKnown && totalPages ? Math.floor((donePages / totalPages) * 100) : Math.floor(docFraction * 100);
  const pct = runFiles.length > 0 && runFiles.every(finished) ? rawPct : Math.min(99, rawPct);
  const stitchText = (st?: PdfFile["stitch"]) =>
    !st
      ? ""
      : st.step === "scan" && st.total
        ? `${st.done.toLocaleString()} / ${st.total.toLocaleString()}쪽 살펴봄`
        : st.step === "merge" && st.total
          ? `그림 ${st.done.toLocaleString()} / ${st.total.toLocaleString()}장`
          : "";
  const currentDoc = Math.min(progress.total, progress.done + 1);
  const blocked = !printer
    ? "Adobe PDF 프린터가 없어 변환할 수 없습니다"
    : versions && !engineOk
      ? `이 PC에 한글 ${options.version}이(가) 없습니다`
      : "";

  return (
    <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,7fr)] gap-4 flex-1 min-h-0 relative z-10">
      {/* ===== 옵션 ===== */}
      <section className="bg-well border border-line rounded-2xl p-4 flex flex-col min-h-0">
        <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-3 flex items-center gap-2 shrink-0">
          <Sliders className="w-[18px] h-[18px] text-rose-400" /> 옵션
          <ResetButton onClick={resetOptions} disabled={busy} title="옵션 초기화" />
        </h3>

        <div className="flex-1 overflow-auto terminal-scroll pr-1 -mr-1 flex flex-col gap-2">
          <div className="mb-0.5 text-[13px] font-semibold text-slate-400">문서를 열 한글 버전</div>
          {VERSION_CARDS.map((card) => {
            const v = versionOf(card.id);
            const installed = !!v?.installed;
            const on = options.version === card.id;
            const desc = versions === null ? "확인 중…" : installed ? card.desc || "설치됨" : "설치 안 됨";
            return (
              <button
                key={card.id}
                onClick={() => setOptions((o) => ({ ...o, version: card.id }))}
                disabled={busy || !installed}
                title={installed ? v?.exe : "이 PC에 설치되어 있지 않습니다"}
                className={`${cardClass(on && installed)} px-3 py-2.5 text-left no-drag disabled:opacity-45 disabled:cursor-not-allowed`}
              >
                <span className="block text-base">{card.label}</span>
                <span className="text-[13px] opacity-70">{desc}</span>
              </button>
            );
          })}

          <h3 className="mt-3 mb-1 text-slate-300 text-[15px] font-bold tracking-wide flex items-center gap-2">
            <Sparkles className="w-[18px] h-[18px] text-rose-400" /> 추가기능
          </h3>
          <div className="text-[13px] text-slate-400 -mt-0.5 mb-0.5">트루타입 글꼴 다운로드 옵션</div>
          <div className="grid grid-cols-2 gap-2">
            {FONT_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                onClick={() => setOptions((o) => ({ ...o, font: opt.id }))}
                disabled={busy}
                title="Adobe PDF 인쇄 기본 설정 → 고급 → 트루타입 글꼴 다운로드 옵션 (변환하는 동안만 바꾸고 되돌림)"
                className={`${cardClass(options.font === opt.id)} h-11 text-base text-center no-drag disabled:opacity-50`}
              >
                {opt.label}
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
            dragActive && files.length ? "border-rose-400/60 bg-rose-500/[0.06]" : "border-line"
          }`}
        >
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <UploadCloud className="w-[18px] h-[18px] text-rose-400" /> 변환할 파일
            {files.length > 0 && (
              <span className="ml-auto normal-case tracking-normal font-medium text-slate-400">
                선택 <span className="text-rose-300">{selected.length}</span> / {files.length}
              </span>
            )}
            <ResetButton
              onClick={resetFiles}
              disabled={busy}
              title="파일 초기화"
              className={files.length > 0 ? "ml-2" : "ml-auto"}
            />
          </h3>

          <input type="file" ref={fileInputRef} onChange={handleFileChange} accept=".hwp,.hwpx" multiple className="hidden" />

          {files.length === 0 ? (
            <div
              onClick={() => !busy && fileInputRef.current?.click()}
              className={`flex-1 min-h-[70px] border-2 border-dashed rounded-2xl flex flex-col items-center justify-center text-center px-3 transition-all cursor-pointer no-drag ${
                dragActive ? "border-rose-400 bg-rose-500/10" : "border-line-strong hover:border-ink/20 hover:bg-ink/[0.03]"
              }`}
            >
              <UploadCloud className="w-7 h-7 text-rose-400 mb-1.5" />
              <p className="text-ink text-sm font-medium">
                {status === "scanning" ? "문서를 검사하는 중…" : "HWP/HWPX 파일 또는 폴더 첨부"}
              </p>
              <p className="text-slate-500 text-[13px] mt-0.5">PDF는 원본과 같은 폴더에 생성</p>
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
                  {status === "scanning" ? "검사 중…" : "더 끌어 놓으면 추가"}
                </span>
              </div>

              <div className="flex-1 min-h-0 overflow-auto terminal-scroll bg-shade/20 border border-line rounded-xl p-1">
                {files.map((f) => {
                  const ok = f.status === "ok";
                  return (
                    <div
                      key={f.id}
                      title={f.note || f.message || f.out || f.path}
                      className={`group flex items-center gap-1.5 h-7 px-1.5 rounded-md text-sm no-drag ${
                        f.checked && ok ? "text-slate-200" : "text-slate-500"
                      } ${f.outcome === "fail" ? "bg-red-500/10" : "hover:bg-ink/[0.04]"}`}
                    >
                      <input
                        type="checkbox"
                        checked={f.checked && ok}
                        disabled={!ok || busy}
                        onChange={() => toggle(f.id)}
                        className="accent-rose-500 shrink-0"
                      />
                      <span className="truncate">{f.name}</span>
                      {!ok && (
                        <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>
                          {STATUS_BADGE[f.status as Exclude<ScanFile["status"], "ok">]}
                        </span>
                      )}
                      {ok && f.distribution && (
                        <span
                          className={`${CHIP_BASE} bg-amber-400/20 ring-amber-400/30`}
                          title="배포용 문서는 인쇄가 막혀 있을 수 있습니다"
                        >
                          배포용
                        </span>
                      )}
                      {f.outcome === "fail" && <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>실패</span>}
                      <span className="ml-auto flex items-center gap-1 shrink-0">
                        {f.stage === "printing" && (
                          <span className="text-[13px] text-amber-300 tabular-nums">
                            {f.pages ? `${f.sent ?? 0}/${f.pages}쪽` : `${f.sent ?? 0}쪽`}
                          </span>
                        )}
                        {f.stage === "pdf" && <span className="text-[13px] text-amber-300">PDF 만드는 중</span>}
                        {f.stage === "stitch" && (
                          <span className="text-[13px] text-amber-300" title={f.stitch ? STITCH_LABEL[f.stitch.step] : undefined}>
                            그림 합치는 중
                          </span>
                        )}
                        {!f.stage && f.pages ? (
                          <span className="text-[13px] text-slate-500 tabular-nums">{f.pages.toLocaleString()}쪽</span>
                        ) : null}
                        {f.outcome === "ok" && (
                          <span className={`${CHIP_BASE} bg-rose-400/20 ring-rose-400/30`} title={f.out}>
                            PDF
                          </span>
                        )}
                        <span className="text-[13px] text-slate-600 tabular-nums w-14 text-right">{formatBytes(f.size)}</span>
                        <button
                          onClick={() => remove(f.id)}
                          disabled={busy}
                          className="p-0.5 rounded opacity-0 group-hover:opacity-100 hover:bg-red-500/20 hover:text-red-300 disabled:opacity-0 transition-opacity"
                          title="목록에서 빼기"
                        >
                          <X className="w-4 h-4" />
                        </button>
                      </span>
                    </div>
                  );
                })}
              </div>

              <button
                onClick={startConvert}
                disabled={busy || selected.length === 0 || !!blocked || versions === null}
                title={blocked || (selected.length === 0 ? "변환할 파일을 체크하세요" : undefined)}
                className="shrink-0 mt-2 w-full bg-amber-500 hover:bg-amber-400 disabled:bg-fill-strong disabled:text-slate-500 disabled:shadow-none text-slate-900 font-bold py-2.5 rounded-xl shadow-lg shadow-amber-900/30 transition-all active:scale-95 no-drag"
              >
                {selected.length === 0 ? "변환할 파일을 체크하세요" : status === "done" ? "다시 변환" : "PDF 변환 시작"}
              </button>
            </>
          )}
        </section>

        {/* ----- 진행 및 결과 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <Terminal className="w-[18px] h-[18px] text-rose-400" /> 진행 및 결과
            <ResetButton onClick={resetResult} disabled={busy} title="결과 초기화" />
          </h3>

          <div className="shrink-0 mb-2 flex items-center justify-center min-h-[40px]">
            {status === "converting" && (
              <div className="w-full flex items-center gap-3">
                <div className="flex-1 min-w-0">
                  {/* 지금 문서 — 예전 한글 '인쇄 중' 창처럼 쪽 단위 */}
                  <div className="flex justify-between items-baseline gap-3 text-[13px] mb-1">
                    <span className="min-w-0 truncate text-amber-400">
                      {cancelling
                        ? "취소하는 중… (인쇄 중인 문서는 마무리)"
                        : shown
                          ? `${
                              shown.phase === "stitch"
                                ? STITCH_LABEL[shown.stitch?.step ?? "scan"]
                                : shown.phase === "pdf"
                                  ? "PDF 만드는 중"
                                  : "인쇄 중"
                            } · ${shown.name}`
                          : "문서를 여는 중…"}
                    </span>
                    {progress.total > 1 && (
                      <span className="shrink-0 text-slate-400 tabular-nums">
                        문서 {currentDoc} / {progress.total}
                      </span>
                    )}
                  </div>
                  <div className="h-2 rounded-full bg-fill-strong overflow-hidden">
                    <div
                      className={`h-full bg-amber-400 transition-all duration-200 ${
                        shown && shown.phase !== "print" ? "animate-pulse" : ""
                      }`}
                      style={{ width: `${progress.total > 1 ? livePct : pct}%` }}
                    />
                  </div>
                  <div className="flex justify-between items-baseline gap-3 mt-1 tabular-nums">
                    <span className="text-[15px] font-semibold text-slate-100">
                      {shown
                        ? shown.phase === "stitch" && stitchText(shown.stitch)
                          ? stitchText(shown.stitch)
                          : shown.pages
                            ? `${shown.page.toLocaleString()} / ${shown.pages.toLocaleString()}쪽`
                            : `${shown.page.toLocaleString()}쪽 보냄`
                        : "–"}
                      {shown && shown.pages > 0 && shown.phase === "print" && (
                        <span className="ml-2 text-[13px] font-medium text-slate-400">
                          남은 {(shown.pages - shown.page).toLocaleString()}쪽
                        </span>
                      )}
                      {shown && shown.phase !== "print" && (
                        <span className="ml-2 text-[13px] font-medium text-slate-400">
                          {shown.phase === "pdf" ? "인쇄 끝 · PDF 파일 기다리는 중" : "인쇄 끝 · 그림 정리 뒤 PDF 저장"}
                        </span>
                      )}
                    </span>
                    <span className="text-[15px] font-bold text-amber-300">{progress.total > 1 ? livePct : pct}%</span>
                  </div>
                  {/* 여러 문서면 전체도 */}
                  {progress.total > 1 && (
                    <div className="mt-1.5 flex items-center gap-2 text-[13px] tabular-nums text-slate-400">
                      <span className="shrink-0">전체</span>
                      <div className="flex-1 h-1 rounded-full bg-fill-strong overflow-hidden">
                        <div className="h-full bg-rose-400/80 transition-all duration-300" style={{ width: `${pct}%` }} />
                      </div>
                      <span className="shrink-0">
                        {allPagesKnown
                          ? `${donePages.toLocaleString()} / ${totalPages.toLocaleString()}쪽 · 남은 ${(totalPages - donePages).toLocaleString()}쪽 · ${pct}%`
                          : `${pct}%`}
                      </span>
                    </div>
                  )}
                </div>
                <button
                  onClick={cancelConvert}
                  disabled={cancelling}
                  className="shrink-0 px-3 py-1.5 rounded-lg bg-fill hover:bg-red-500/20 text-slate-300 hover:text-red-300 text-sm disabled:opacity-50 no-drag"
                >
                  취소
                </button>
              </div>
            )}
            {status === "done" && summary && (
              <div className="flex flex-wrap items-center justify-center gap-2">
                <span
                  className={`flex items-center gap-1 font-bold text-base ${summary.failed ? "text-red-400" : summary.cancelled ? "text-amber-300" : "text-emerald-400"}`}
                >
                  {summary.failed ? <AlertCircle className="w-5 h-5" /> : <CheckCircle className="w-5 h-5" />}
                  {summary.cancelled ? "PDF 변환 중단" : "PDF 변환 완료"}
                </span>
                <span className="bg-rose-500/10 text-rose-200 px-2.5 py-1 rounded-lg text-sm font-semibold">
                  PDF {summary.made}개{summary.pages > 0 && ` · ${summary.pages.toLocaleString()}쪽`}
                </span>
                {summary.failed > 0 && (
                  <span className="bg-red-500/15 text-red-300 ring-1 ring-red-400/30 px-2.5 py-1 rounded-lg text-sm font-semibold">
                    실패 {summary.failed}
                  </span>
                )}
                {summary.cancelled > 0 && (
                  <span className="bg-amber-400/15 text-amber-200 ring-1 ring-amber-400/30 px-2.5 py-1 rounded-lg text-sm font-semibold">
                    취소 {summary.cancelled}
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
                {blocked ||
                  (files.length ? "'PDF 변환 시작'을 누르면 진행 상황이 표시됩니다" : "문서를 추가하면 시작할 수 있습니다")}
              </p>
            )}
          </div>

          <LogView entries={logs} accent="rose" />

          <div className="flex gap-2 mt-3 shrink-0">
            {status === "done" && outputDir && (
              <button
                onClick={() => openFolderPath(outputDir)}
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
