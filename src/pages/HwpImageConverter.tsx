import React, { useState, useRef, DragEvent } from "react";
import { UploadCloud, Sliders, Terminal, FolderOpen, Puzzle, Check, X, ArrowDownAZ, Plus, CircleStop } from "lucide-react";
import ResetButton from "../components/ResetButton";
import LogView, { log, CHIP_BASE, type LogEntry } from "../components/LogView";
import { Lane, Lanes, RunRing, StepDots } from "../components/RunProgress";
import { useReportBusy } from "../widget/useWidget";
import { openFolder, readNdjson } from "../api";

/* ─────────────── 타입 ─────────────── */

/**
 * used=false면 문서가 참조하지 않는 그림이라 변환에서 제외됩니다.
 * rotated=true면 한글에서 회전돼 있어 바로 세울 그림입니다(선택 정리에서도 변환됨).
 * nameExt가 있으면 이름의 확장자와 실제 내용(format)이 다른 그림입니다 — 예: 이름은 png인데
 * 내용은 JPEG라 포토샵이 열지 못함. 선택 정리에서도 .jpg로 맞춥니다.
 */
type ImageInfo = {
  name: string;
  format: string;
  size: number;
  used?: boolean;
  rotated?: boolean;
  nameExt?: string;
};

/** 형식 요약용 이름. 확장자가 내용과 다른 그림은 "jpg(.png)"처럼 둘 다 보여 줍니다. */
const formatLabel = (img: ImageInfo) => (img.nameExt ? `${img.format}(.${img.nameExt})` : img.format);

type ConvertMode = "selective" | "all";

/** 드롭한 파일·폴더를 펼쳐 미리 검사한 문서(/api/hwp-image/list — 합본기·PDF 변환과 같은 검사) */
type ScanFile = {
  path: string;
  name: string;
  folder: string;
  size: number;
  format: string;
  status: "ok" | "encrypted" | "broken" | "notHwp" | "empty" | "unreadable";
  message: string;
};

/** 문서 하나의 정리 단계: 그림 검사 → 그림 변환 → 마무리(사이즈·회전·셀 배경·링크·저장) */
type Step = "scan" | "convert" | "finish";
const STEPS: { id: Step; dot: string; doing: string }[] = [
  { id: "scan", dot: "검사", doing: "문서의 그림을 살펴보는 중" },
  { id: "convert", dot: "변환", doing: "그림을 JPG로 바꾸는 중" },
  { id: "finish", dot: "마무리", doing: "사이즈·회전·링크 등 마무리하고 저장하는 중" },
];
const stepIndex = (s: Step) => STEPS.findIndex((p) => p.id === s);

type ImgFile = ScanFile & {
  id: string;
  checked: boolean;
  outcome?: "ok" | "fail" | "none"; // none = 정리할 그림이 없어 그대로 둠
  out?: string;
  note?: string;
  images?: number; // 문서의 그림 수(검사)
  targets?: number; // 이번 옵션의 변환 대상 수
  processed?: number; // 변환 + 실패
  step?: Step; // 지금 정리 중인 문서만
};

type Status = "idle" | "scanning" | "ready" | "converting" | "done";

const STATUS_BADGE: Record<Exclude<ScanFile["status"], "ok">, string> = {
  encrypted: "암호",
  broken: "손상",
  notHwp: "한글 문서 아님",
  empty: "빈 파일",
  unreadable: "읽기 불가",
};

const collator = new Intl.Collator("ko", { numeric: true, sensitivity: "base" });
const keyOf = (p: string) => p.toLowerCase();

/** 지난 정리의 결과·진행 표시를 지운 파일 */
const clearRun = (f: ImgFile): ImgFile => ({
  ...f,
  outcome: undefined,
  out: undefined,
  note: undefined,
  images: undefined,
  targets: undefined,
  processed: undefined,
  step: undefined,
});

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/* ─────────────── 정리 옵션 정의 ─────────────── */

type OptionId = "all-size" | "all-format" | "sel-size" | "sel-format";

/**
 * 정리 옵션은 두 축의 조합입니다.
 *   범위: 전체(all) / 선택(selective, 문제 이미지만 — jpg/bmp/emf 제외.
 *         단 회전 그림과 이름·내용이 다른 그림은 형식과 무관하게 포함)
 *   방식: JPG+사이즈(변환 후 사이즈 조정까지) / JPG(형식만 변환)
 * mode·sizeAdjust 둘 다 백엔드 /api/hwp-image/convert 로 전달됩니다.
 */
const CLEANUP_OPTIONS: {
  id: OptionId;
  label: string;
  desc: string;
  mode: ConvertMode;
  sizeAdjust: boolean;
}[] = [
  { id: "sel-format", label: "선택 정리 (JPG)", desc: "문제 그림만 JPG로 정리", mode: "selective", sizeAdjust: false },
  { id: "sel-size", label: "선택 정리 (JPG+사이즈)", desc: "문제 그림만 JPG + 용량 줄이기", mode: "selective", sizeAdjust: true },
  { id: "all-format", label: "전체 정리 (JPG)", desc: "모든 그림 JPG로 정리", mode: "all", sizeAdjust: false },
  { id: "all-size", label: "전체 정리 (JPG+사이즈)", desc: "모든 그림 JPG + 용량 줄이기", mode: "all", sizeAdjust: true },
];

const DEFAULT_OPTION: OptionId = "sel-format";

/** 선택 정리 시 제외할 형식(이미 정상인 형식) */
const EXCLUDE_SELECTIVE = new Set(["jpg", "jpeg", "bmp", "emf"]);

function countTargets(images: ImageInfo[], mode: ConvertMode): number {
  // 문서가 참조하지 않는 그림은 워커가 건드리지 않으므로 대상 수에서도 뺀다.
  const used = images.filter((img) => img.used !== false);
  if (mode === "all") return used.length;
  // 회전된 그림은 바로 세우려면 다시 저장해야 하고, 확장자가 내용과 다른 그림은 이름을
  // 맞춰야 하므로 형식과 무관하게 변환된다.
  return used.filter((img) => img.rotated || img.nameExt || !EXCLUDE_SELECTIVE.has(img.format)).length;
}

/** 칩에 한 번에 늘어놓을 쪽 수. 배경 그림처럼 수십 곳에 쓰이면 줄이 너무 길어집니다. */
const MAX_LISTED_PAGES = 6;

/**
 * 그림이 원본 한글 문서에서 놓인 쪽 칩("3p"). 값은 문서에 인쇄되는 쪽 번호('새 번호로 시작'
 * 반영). 여러 곳에 쓰이면 나열하고("3, 13, 45p"), 여러 쪽에 걸친 표 뒤라 장담할 수 없으면
 * 물결표("109p~"). 쪽을 매길 수 없는 쓰임새(그림 채우기·글머리표 등)는 하늘색 메모 칩.
 */
function pageInfo(data: any): Partial<LogEntry> {
  if (typeof data.page !== "number") {
    return data.pageNote ? { chip: data.pageNote, chipTone: "layout", chipTitle: "쪽에 놓이지 않는 쓰임새" } : {};
  }
  const all: number[] = Array.isArray(data.pages) && data.pages.length > 1 ? data.pages : [data.page];
  const shown = all.slice(0, MAX_LISTED_PAGES).join(", ");
  const rest = all.length > MAX_LISTED_PAGES ? ` 외 ${all.length - MAX_LISTED_PAGES}곳` : "";
  return {
    chip: `${shown}p${data.pageApprox ? "~" : ""}${rest}`,
    chipTitle: data.physicalPage ? `문서의 ${data.physicalPage}번째 쪽` : "원본 문서의 쪽",
  };
}

/** 스캔 요약 한 줄 — 그림 수·형식별 개수·변환 대상(·셀 배경 그림 수). 문서 이름은 위 [파일] 줄에. */
function scanLine(images: ImageInfo[], targets: number, cellFills = 0): LogEntry {
  if (!images.length) return log("스캔", "문서에 삽입된 그림 없음");
  const counts: Record<string, number> = {};
  images.forEach((img) => {
    const key = formatLabel(img);
    counts[key] = (counts[key] || 0) + 1;
  });
  const summary = Object.entries(counts)
    .map(([fmt, cnt]) => `${fmt} ${cnt}`)
    .join(" · ");
  const cells = cellFills > 0 ? ` · 셀 배경 그림 ${cellFills}개` : "";
  return log("스캔", `그림 ${images.length}개 (${summary}) → 변환 대상 ${targets}개${cells}`);
}

/** 추가 기능 체크 상자 한 개(링크 걸기 · 셀 배경그림 꺼내기). */
function ExtraToggle(props: {
  checked: boolean;
  onToggle: () => void;
  disabled: boolean;
  label: string;
  desc: string;
  title: string;
}) {
  const { checked, onToggle, disabled, label, desc, title } = props;
  return (
    <button
      role="checkbox"
      aria-checked={checked}
      onClick={onToggle}
      disabled={disabled}
      title={title}
      className={`w-full px-3 py-2.5 rounded-xl border transition-all flex items-center gap-2.5 text-left no-drag disabled:opacity-50 ${
        checked
          ? "bg-teal-500/20 border-teal-400/30 text-teal-400 font-semibold shadow-md shadow-teal-500/15"
          : "bg-fill border-transparent hover:bg-fill-strong text-slate-300 font-medium"
      }`}
    >
      <span
        className={`w-5 h-5 shrink-0 rounded-md border-2 flex items-center justify-center ${
          checked ? "bg-teal-400 border-teal-400" : "border-ink/25"
        }`}
      >
        {checked && <Check className="w-4 h-4 text-slate-900" strokeWidth={3} />}
      </span>
      <span className="min-w-0">
        <span className="block text-base">{label}</span>
        <span className="text-[13px] opacity-70">{desc}</span>
      </span>
    </button>
  );
}

/* ─────────────── 컴포넌트 ─────────────── */

/** 한 문서를 정리한 결과(전체 요약·폴더 열기에 씀) */
type RunResult = { ok: boolean; converted: number; failed: number; outputDir: string };

export default function HwpImageConverter() {
  const [files, setFiles] = useState<ImgFile[]>([]);
  const [status, setStatus] = useState<Status>("idle");
  const [optionId, setOptionId] = useState<OptionId>(DEFAULT_OPTION);
  // 추가 기능 '링크 걸기': 정리한 결과 문서의 그림을 '링크 이미지' 폴더로 꺼내 연결 그림으로 바꿈.
  // 켜면 결과 파일 이름도 '(변환+링크) 원본이름'으로 따로 저장된다(서버가 정함).
  const [linkOut, setLinkOut] = useState(false);
  // 추가 기능 '셀 배경그림 꺼내기': 정리하기 전에 표 셀의 배경 그림(셀 테두리/배경 → 그림)을
  // 같은 자리의 일반 그림 개체(글자처럼 취급)로 바꾼다. HWP·HWPX, 벡터·연결 그림 포함.
  const [cellFillOut, setCellFillOut] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [runOrder, setRunOrder] = useState<string[]>([]);
  const [outputDir, setOutputDir] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const cancelRef = useRef(false);
  const [dragActive, setDragActive] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // 선택된 정리 옵션에서 백엔드로 보낼 변환 범위(mode)와 사이즈 조정 여부를 파생합니다.
  const selectedOption = CLEANUP_OPTIONS.find((o) => o.id === optionId);
  const mode: ConvertMode = selectedOption?.mode ?? "selective";
  const sizeAdjust: boolean = selectedOption?.sizeAdjust ?? false;

  const busy = status === "converting" || status === "scanning";
  useReportBusy(busy); // 독의 작업 중 점
  const selected = files.filter((f) => f.checked && f.status === "ok");
  const addLogs = (...entries: LogEntry[]) => setLogs((prev) => [...prev, ...entries]);

  /* ── 파일 추가 ── */

  const pathOf = (file: File): string =>
    (window as any).electronAPI ? (window as any).electronAPI.getPathForFile(file) : (file as any).path;

  const addPaths = async (paths: string[]) => {
    if (paths.length === 0) return;
    setStatus("scanning");
    try {
      const res = await fetch("/api/hwp-image/list", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || "문서를 검사하지 못했습니다.");
      const known = new Set(files.map((f) => f.id));
      const incoming: ImgFile[] = (data.files as ScanFile[])
        .filter((f) => !known.has(keyOf(f.path)))
        .map((f) => ({ ...f, id: keyOf(f.path), checked: f.status === "ok" }));
      // 추가된 문서는 목록에 보이므로 로그엔 안 남긴다 — 아무것도 안 늘었을 때의 안내와 제외 사유만
      const entries: LogEntry[] =
        incoming.length === 0 ? [log("안내", "새로 추가할 문서 없음 (폴더는 바로 아래 문서만 읽음)")] : [];
      for (const f of incoming.filter((f) => f.status !== "ok")) entries.push(log("제외", `${f.name}: ${f.message}`, "fail"));
      setFiles((prev) => [...prev, ...incoming]);
      if (entries.length) addLogs(...entries);
      setStatus(runOrder.length ? "done" : "ready");
    } catch (e: any) {
      addLogs(log("오류", e.message || "문서 검사 중 오류가 발생했습니다.", "fail"));
      setStatus(runOrder.length ? "done" : files.length ? "ready" : "idle");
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

  const edit = (fn: (list: ImgFile[]) => ImgFile[]) => {
    if (busy) return;
    setFiles((prev) => fn(prev.map((f) => ({ ...f }))));
  };
  const remove = (id: string) => edit((list) => list.filter((f) => f.id !== id));
  const toggle = (id: string) =>
    edit((list) => list.map((f) => (f.id === id && f.status === "ok" ? { ...f, checked: !f.checked } : f)));
  const allChecked = files.some((f) => f.status === "ok") && files.every((f) => f.status !== "ok" || f.checked);
  const toggleAll = () => edit((list) => list.map((f) => (f.status === "ok" ? { ...f, checked: !allChecked } : f)));
  const sortByName = () => edit((list) => [...list].sort((a, b) => collator.compare(a.name, b.name)));

  /* ── 정리: 문서마다 스캔 → 변환(스트리밍)을 차례로 ── */

  const patchFile = (id: string, fields: Partial<ImgFile>) =>
    setFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...fields } : f)));

  /** 문서 하나 정리. 로그는 [파일] 이름 한 줄 아래에 그 문서의 줄들 — 긴 이름을 줄마다 붙이지 않는다
   *  (PDF 변환과 같은 모양, 사용자 의견 2026-12-16). */
  const runOne = async (f: ImgFile): Promise<RunResult> => {
    addLogs(log("파일", f.name));
    const fail = (message: string): RunResult => {
      addLogs(log("실패", message, "fail"));
      patchFile(f.id, { outcome: "fail", note: message, step: undefined });
      return { ok: false, converted: 0, failed: 0, outputDir: "" };
    };

    patchFile(f.id, { step: "scan" });
    let images: ImageInfo[] = [];
    let cellFills = 0;
    try {
      const res = await fetch("/api/hwp-image/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: f.path }),
      });
      const data = await res.json();
      if (!data.success || !data.images) return fail(data.error || "그림을 읽지 못함");
      images = data.images;
      cellFills = data.cellFills || 0;
    } catch {
      return fail("스캔 중 통신 오류");
    }

    const targets = countTargets(images, mode);
    const mismatched = images.filter((img) => img.nameExt && img.used !== false);
    addLogs(
      scanLine(images, targets, cellFills),
      ...(mismatched.length > 0 ? [log("확장자", `이름과 실제 형식이 다른 그림 ${mismatched.length}개 → .jpg로 맞춤`)] : [])
    );
    // 변환할 그림이 없어도 링크 걸기나 셀 배경그림 꺼내기가 할 일이 있으면 진행한다.
    if (!(targets > 0 || (linkOut && images.length > 0) || (cellFillOut && cellFills > 0))) {
      const note = cellFillOut ? "변환할 그림·꺼낼 셀 배경 그림 없음" : "변환할 그림 없음";
      addLogs(log("안내", note));
      patchFile(f.id, { outcome: "none", note, images: images.length, targets, processed: 0, step: undefined });
      return { ok: true, converted: 0, failed: 0, outputDir: "" };
    }
    patchFile(f.id, { images: images.length, targets, processed: 0, step: "convert" });

    let converted = 0;
    let failed = 0;
    let wrapped = 0;
    let linked = 0;
    let cellFilled = 0;
    let doneConverted = 0;
    let sawDone = false;
    let lastError = "";
    let outputDir = "";
    let outputPath = "";
    const counted = () => {
      const processed = converted + failed;
      patchFile(f.id, { processed, ...(targets && processed >= targets ? { step: "finish" as Step } : {}) });
    };

    try {
      const response = await fetch("/api/hwp-image/convert", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: f.path, mode, sizeAdjust, link: linkOut, cellFill: cellFillOut }),
      });
      if (!response.ok || !response.body) {
        const data = await response.json().catch(() => ({}));
        return fail(data.error || "변환을 시작하지 못함");
      }

      await readNdjson(response, (data) => {
        try {
          if (data.event === "progress") {
            // 성공 줄은 '자세히'에만 — 수백 줄이 되면 실패가 묻힌다. 실패는 늘 보인다.
            if (data.success) {
              converted++;
              // nameExt: 이름의 확장자가 실제 내용(from)과 달랐던 그림. kept면 이름만 맞춤.
              const text = data.nameExt
                ? data.kept
                  ? `${data.name}: 확장자만 ${data.nameExt} → ${data.to} (재압축 없음)`
                  : `${data.name}: ${data.nameExt}(실제 ${data.from}) → ${data.to}`
                : `${data.name}: ${data.from} → ${data.to}`;
              addLogs(log("변환", text, "success", { ...pageInfo(data), detail: true }));
            } else {
              failed++;
              addLogs(log("실패", `${data.name}: ${data.message || "알 수 없는 오류"}`, "fail", pageInfo(data)));
            }
            counted();
          } else if (data.event === "done") {
            sawDone = true;
            doneConverted = data.totalConverted || 0;
            patchFile(f.id, { step: "finish" });
          } else if (data.event === "size") {
            addLogs(
              log("사이즈", `${data.name ? `${data.name}: ` : ""}${data.message}`, "size", { ...pageInfo(data), detail: true })
            );
          } else if (data.event === "rotate") {
            // 바로 세운 그림은 '자세히'에, 그대로 둔 그림은 PDF 변환 전 직접 확인하도록 오류로.
            addLogs(
              data.success
                ? log("회전", `${data.name}: ${data.message}`, "rotate", { ...pageInfo(data), detail: true })
                : log("회전 유지", `${data.name}: ${data.message}`, "fail", pageInfo(data))
            );
          } else if (data.event === "wrap") {
            // 투명 배경 그림을 '글 앞으로' → '글 뒤로'(JPG의 흰 바탕이 글자를 가리지 않게).
            wrapped++;
            addLogs(log("배치", `${data.name}: ${data.message}`, "layout", { ...pageInfo(data), detail: true }));
          } else if (data.event === "rotateDone") {
            if (data.fixed) addLogs(log("회전", `회전된 그림 ${data.fixed}개 바로 세움`, "rotate"));
          } else if (data.event === "approx") {
            addLogs(log("안내", `${data.fromPage}쪽부터 쪽 번호는 근사치 (~ 표시, 표가 여러 쪽에 걸침)`));
          } else if (data.event === "unused") {
            const names = (data.names as string[] | undefined) ?? [];
            const more = data.count > names.length ? ` 외 ${data.count - names.length}개` : "";
            addLogs(
              log("제외", `문서에서 쓰지 않는 그림 ${data.count}개는 건너뜀`),
              log("제외", `${names.join(", ")}${more}`, "info", { detail: true })
            );
          } else if (data.event === "link") {
            // 링크를 건 그림 하나: 원래 이름 → 폴더 안 파일 이름(쪽 순서, 실제 쪽 기준).
            // 이 줄의 칩은 파일 이름과 같은 실제 쪽이다(인쇄 번호가 다르면 printedPage).
            const where =
              typeof data.page === "number"
                ? { chipTitle: `문서의 ${data.page}번째 쪽${data.printedPage ? ` · 인쇄 번호 ${data.printedPage}` : ""}` }
                : {};
            addLogs(log("링크", `${data.from} → ${data.name}`, "success", { ...pageInfo(data), ...where, detail: true }));
          } else if (data.event === "linkDone") {
            linked = data.linked || 0;
            const kept = (data.kept as string[] | undefined) ?? [];
            if (data.error) {
              addLogs(log("링크", data.error, "fail"));
            } else if (!linked) {
              addLogs(log("링크", "링크를 걸 그림 없음"));
            } else {
              addLogs(log("링크", `그림 ${linked}개 → '${data.folder}' 폴더로 꺼내 링크 (문서와 함께 두세요)`, "success"));
            }
            if (kept.length) {
              addLogs(
                log("링크", `링크를 걸 수 없는 형식 ${kept.length}개는 문서에 포함된 채로 둠`, "warn"),
                log("링크", kept.join(", "), "info", { detail: true })
              );
            }
          } else if (data.event === "cellFill") {
            // 셀 배경 → 그림 개체로 꺼낸 셀은 '자세히'에, 그대로 둔 셀은 사유와 함께 주의 줄로.
            const who = data.name ? `${data.name}: ` : "";
            addLogs(
              data.success
                ? log("셀 배경", `${who}${data.message}`, "success", { ...pageInfo(data), detail: true })
                : log("셀 배경", `${who}${data.message}`, "warn", pageInfo(data))
            );
          } else if (data.event === "cellFillDone") {
            cellFilled = data.extracted || 0;
            if (data.error) {
              addLogs(log("셀 배경", data.error, "fail"));
            } else if (!cellFilled && !data.kept) {
              addLogs(log("셀 배경", "셀 배경 그림 없음"));
            } else if (cellFilled) {
              addLogs(log("셀 배경", `셀 배경 그림 ${cellFilled}개 → 일반 그림 개체로 꺼냄`, "success"));
            }
          } else if (data.event === "sizeDone") {
            addLogs(log("사이즈", `용량 줄임 ${data.adjusted}개 · 그대로 ${data.skipped}개`, "size"));
          } else if (data.event === "complete") {
            outputDir = data.outputDir || "";
            outputPath = data.outputPath || "";
          } else if (data.event === "error") {
            lastError = data.error || "알 수 없는 오류";
            addLogs(log("오류", lastError, "fail"));
          }
        } catch {
          // 한 줄 처리 실패는 무시(나머지 진행은 계속 보여 준다)
        }
      });
    } catch {
      return fail("변환 중 통신 오류");
    }

    // 워커가 오류로 끝나 정리 결과(done)가 없으면 실패 — 오류 줄은 이미 남겼다
    if (lastError && !sawDone) {
      patchFile(f.id, { outcome: "fail", note: lastError, step: undefined });
      return { ok: false, converted, failed, outputDir: "" };
    }
    addLogs(
      ...(wrapped ? [log("배치", `투명 배경 그림 ${wrapped}개 → 글 뒤로`, "layout")] : []),
      // done의 totalSkipped에는 선택 정리가 일부러 두는 그림도 들어 있어, 실패는
      // progress의 실패 줄로 센 failed를 쓴다.
      log(
        "완료",
        `변환 ${doneConverted || converted}${failed ? ` · 실패 ${failed}` : ""}${
          cellFilled ? ` · 셀 배경 ${cellFilled}` : ""
        }${linked ? ` · 링크 ${linked}` : ""}`,
        "success"
      )
    );
    patchFile(f.id, { outcome: "ok", out: outputPath, step: undefined });
    return { ok: true, converted: doneConverted || converted, failed, outputDir };
  };

  const startConvert = async () => {
    if (busy || selected.length === 0) return;
    const run = selected;
    setFiles((prev) => prev.map(clearRun));
    setRunOrder(run.map((f) => f.id));
    setOutputDir("");
    setCancelling(false);
    cancelRef.current = false;
    setStatus("converting");

    let dir = "";
    let docs = 0;
    let pics = 0;
    let picFails = 0;
    let docFails = 0;
    let stopped = 0;
    for (let i = 0; i < run.length; i++) {
      if (cancelRef.current) {
        stopped = run.length - i;
        for (const f of run.slice(i)) patchFile(f.id, { note: "취소되었습니다" });
        break;
      }
      const r = await runOne(run[i]);
      if (r.ok) docs += 1;
      else docFails += 1;
      pics += r.converted;
      picFails += r.failed;
      if (!dir && r.outputDir) dir = r.outputDir;
    }
    // 문서가 여럿이면 전체 요약 한 줄(문서마다의 완료 줄은 위에)
    if (stopped) {
      addLogs(log("취소", `정리를 멈춤 — 끝낸 문서 ${docs}개 · 남은 문서 ${stopped}개`, "warn"));
    } else if (run.length > 1) {
      addLogs(
        log(
          "완료",
          `문서 ${docs}개 · 변환 그림 ${pics}개${picFails ? ` · 실패 그림 ${picFails}` : ""}${docFails ? ` · 실패 문서 ${docFails}` : ""}`,
          "success"
        )
      );
    }
    setOutputDir(dir);
    setCancelling(false);
    setStatus("done");
  };

  const cancelConvert = () => {
    cancelRef.current = true;
    setCancelling(true);
  };

  /* ── 초기화 ── */

  const resetOptions = () => {
    setOptionId(DEFAULT_OPTION);
    setLinkOut(false);
    setCellFillOut(false);
  };

  const resetFiles = () => {
    setFiles([]);
    setLogs([]);
    setRunOrder([]);
    setOutputDir("");
    setStatus("idle");
  };

  const resetResult = () => {
    setFiles((prev) => prev.map(clearRun));
    setLogs([]);
    setRunOrder([]);
    setOutputDir("");
    setStatus(files.length ? "ready" : "idle");
  };

  /* ── 렌더링 ── */

  // PDF 변환과 같은 모양: 원형(전체 %, 끝난 문서 / 문서 수) │ 막대(지금 문서의 그림 n / N장 + 단계 점).
  // 끝나도 그대로 남고(100%), 결과는 로그의 [완료] 줄로.
  const runFiles = runOrder.map((id) => files.find((f) => f.id === id)).filter(Boolean) as ImgFile[];
  const running = status === "converting";
  const finished = (f: ImgFile) => !!f.outcome || !!f.note;
  const current = runFiles.find((f) => !!f.step);
  const allFinished = runFiles.length > 0 && runFiles.every(finished);
  const docFrac = (f: ImgFile) => {
    if (finished(f)) return 1;
    if (f.step === "scan") return 0.05;
    if (f.step === "convert") return 0.1 + 0.8 * (f.targets ? Math.min(1, (f.processed ?? 0) / f.targets) : 0);
    if (f.step === "finish") return 0.9;
    return 0;
  };
  const rawPct = runFiles.length
    ? Math.floor((runFiles.reduce((s, f) => s + docFrac(f), 0) / runFiles.length) * 100)
    : 0;
  const pct = allFinished ? 100 : Math.min(99, rawPct);
  const doneDocs = runFiles.filter(finished).length;
  const sumProcessed = runFiles.reduce((s, f) => s + (f.processed ?? 0), 0);
  const sumTargets = runFiles.reduce((s, f) => s + (f.targets ?? 0), 0);
  const laneRight =
    running && current
      ? `${(current.processed ?? 0).toLocaleString()} / ${current.targets === undefined ? "–" : current.targets.toLocaleString()}장`
      : `${sumProcessed.toLocaleString()} / ${sumTargets.toLocaleString()}장`;
  const laneMax = Math.max(sumTargets, ...runFiles.map((f) => f.targets ?? 0)); // 숫자 칸 폭 미리 잡기
  const lanePct =
    running && current
      ? current.step === "convert" && current.targets
        ? Math.min(100, Math.floor(((current.processed ?? 0) / current.targets) * 100))
        : null
      : allFinished
        ? 100
        : sumTargets
          ? Math.floor((sumProcessed / sumTargets) * 100)
          : 0;

  return (
    <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,7fr)] gap-4 flex-1 min-h-0 relative z-10">
      {/* ===== 옵션 ===== */}
      <section className="bg-well border border-line rounded-2xl p-4 flex flex-col min-h-0">
        <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-3 flex items-center gap-2 shrink-0">
          <Sliders className="w-[18px] h-[18px] text-teal-400" /> 옵션
          <ResetButton onClick={resetOptions} disabled={busy} title="옵션 초기화" />
        </h3>

        <div className="flex-1 overflow-auto terminal-scroll pr-1 -mr-1">
          <div className="grid grid-cols-1 gap-2">
            {CLEANUP_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                onClick={() => setOptionId(opt.id)}
                disabled={busy}
                className={`px-3 py-2.5 rounded-xl border transition-all text-left no-drag disabled:opacity-50 ${
                  optionId === opt.id
                    ? "bg-teal-500/20 border-teal-400/30 text-teal-400 font-semibold shadow-md shadow-teal-500/15"
                    : "bg-fill border-transparent hover:bg-fill-strong text-slate-300 font-medium"
                }`}
              >
                <span className="block text-base">{opt.label}</span>
                <span className="text-[13px] opacity-70">{opt.desc}</span>
              </button>
            ))}
          </div>

          <h3 className="mt-4 mb-2 text-slate-300 text-[15px] font-bold tracking-wide flex items-center gap-2">
            <Puzzle className="w-[18px] h-[18px] text-teal-400" /> 추가 기능
          </h3>
          <div className="grid grid-cols-1 gap-2">
            <ExtraToggle
              checked={linkOut}
              onToggle={() => setLinkOut((v) => !v)}
              disabled={busy}
              label="링크 걸기"
              desc="그림을 '링크 이미지' 폴더로 꺼내 링크"
              title={
                "정리한 문서의 그림을 문서 옆 '링크 이미지' 폴더에 쪽 순서 이름(7p-01)으로 저장하고\n" +
                "문서에는 링크만 남김 — 결과는 '(변환+링크) 파일명'으로 따로 저장 · 문서와 폴더를 같은 곳에 함께 두세요"
              }
            />
            <ExtraToggle
              checked={cellFillOut}
              onToggle={() => setCellFillOut((v) => !v)}
              disabled={busy}
              label="셀 배경그림 꺼내기"
              desc="셀 배경으로 삽입된 그림 → 일반 개체"
              title={
                "표 셀의 배경(셀 테두리/배경 → 그림)으로 들어간 사진을 배경에서 빼고, 같은 자리에\n" +
                "셀 크기에 맞춘 일반 그림(글자처럼 취급)으로 넣음 — 빈 셀만 (WMF/EMF·연결 그림·HWPX 포함)"
              }
            />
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
            dragActive && files.length ? "border-teal-400/60 bg-teal-500/[0.06]" : "border-line"
          }`}
        >
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <UploadCloud className="w-[18px] h-[18px] text-teal-400" /> HWP / HWPX 파일
            {files.length > 0 && (
              <span className="ml-auto normal-case tracking-normal font-medium text-slate-400">
                선택 <span className="text-teal-300">{selected.length}</span> / {files.length}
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
                dragActive ? "border-teal-400 bg-teal-500/10" : "border-line-strong hover:border-ink/20 hover:bg-ink/[0.03]"
              }`}
            >
              <UploadCloud className="w-7 h-7 text-teal-400 mb-1.5" />
              <p className="text-ink text-sm font-medium">
                {status === "scanning" ? "문서를 검사하는 중…" : "HWP/HWPX 파일 또는 폴더 첨부"}
              </p>
              <p className="text-slate-500 text-[13px] mt-0.5">결과는 원본 옆에 '(변환) 파일명'으로 생성</p>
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
                        className="accent-teal-500 shrink-0"
                      />
                      <span className="truncate">{f.name}</span>
                      {!ok && (
                        <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>
                          {STATUS_BADGE[f.status as Exclude<ScanFile["status"], "ok">]}
                        </span>
                      )}
                      {f.outcome === "fail" && <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>실패</span>}
                      <span className="ml-auto flex items-center gap-1 shrink-0">
                        {f.step && (
                          <span className="text-[13px] text-amber-300 tabular-nums">
                            {f.step === "convert" && f.targets
                              ? `${f.processed ?? 0}/${f.targets}장`
                              : f.step === "scan"
                                ? "검사 중"
                                : f.step === "finish"
                                  ? "마무리 중"
                                  : "변환 중"}
                          </span>
                        )}
                        {!f.step && f.outcome === "none" && (
                          <span className="text-[13px] text-slate-500">할 일 없음</span>
                        )}
                        {!f.step && f.outcome !== "none" && f.images !== undefined && (
                          <span className="text-[13px] text-slate-500 tabular-nums">그림 {f.images}</span>
                        )}
                        {f.outcome === "ok" && (
                          <span className={`${CHIP_BASE} bg-teal-400/20 ring-teal-400/30`} title={f.out}>
                            변환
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
                disabled={busy || selected.length === 0}
                title={selected.length === 0 ? "변환할 파일을 체크하세요" : undefined}
                className="shrink-0 mt-2 w-full bg-amber-500 hover:bg-amber-400 disabled:bg-fill-strong disabled:text-slate-500 disabled:shadow-none text-slate-900 font-bold py-2.5 rounded-xl shadow-lg shadow-amber-900/30 transition-all active:scale-95 no-drag"
              >
                {selected.length === 0 ? "변환할 파일을 체크하세요" : status === "done" ? "다시 변환" : "변환 시작"}
              </button>
            </>
          )}
        </section>

        {/* ----- 진행 및 결과 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <Terminal className="w-[18px] h-[18px] text-teal-400" /> 진행 및 결과
            {running && (
              <button
                onClick={cancelConvert}
                disabled={cancelling}
                title="변환 취소 — 정리 중인 문서는 마무리하고 멈춤"
                className="ml-auto shrink-0 flex items-center gap-1 px-3 py-1 rounded-lg bg-red-500 hover:bg-red-400 text-white text-[13px] font-bold tracking-normal shadow-md shadow-red-900/30 disabled:opacity-50 disabled:cursor-not-allowed transition-colors no-drag"
              >
                <CircleStop className="w-4 h-4" /> {cancelling ? "취소하는 중…" : "변환 취소"}
              </button>
            )}
            <ResetButton onClick={resetResult} disabled={busy} title="결과 초기화" className={running ? "" : "ml-auto"} />
          </h3>

          <div className="shrink-0 mb-2 flex items-center justify-center min-h-[40px]">
            {runFiles.length > 0 ? (
              <div className="w-full flex items-center gap-5 pl-1">
                <RunRing
                  pct={pct}
                  done={doneDocs}
                  total={runFiles.length}
                  ring="stroke-teal-400"
                  text="text-teal-300"
                  title="전체 진행 — 끝난 문서 / 문서 수"
                />
                <div className="shrink-0 self-stretch w-px bg-line-strong" />
                <Lanes>
                  {/* 지금 문서 — 그림 n / N장(처음부터 끝까지 보임) + 단계 점 */}
                  <Lane
                    color="bg-amber-400"
                    pct={lanePct}
                    idle={!running}
                    name={
                      running
                        ? current
                          ? `${current.name}${cancelling ? " — 이 문서까지 하고 멈춤" : ""}`
                          : "준비 중…"
                        : allFinished
                          ? "모든 문서 정리 끝"
                          : "정리 멈춤"
                    }
                    right={laneRight}
                    reserve={`${laneMax.toLocaleString()} / ${laneMax.toLocaleString()}장`}
                    below={
                      <StepDots
                        steps={STEPS}
                        at={running ? (current?.step ? stepIndex(current.step) : -1) : allFinished ? STEPS.length : -1}
                        activeText="text-amber-300"
                        activeDot="bg-amber-400"
                        title={running && current?.step ? STEPS[stepIndex(current.step)].doing : undefined}
                      />
                    }
                  />
                </Lanes>
              </div>
            ) : (
              <p className="text-slate-600 text-sm text-center px-2">
                {files.length ? "'변환 시작'을 누르면 진행 상황이 표시됩니다" : "HWP/HWPX 파일을 추가하면 시작할 수 있습니다"}
              </p>
            )}
          </div>

          <LogView entries={logs} accent="teal" />

          <div className="flex gap-2 mt-3 shrink-0">
            {status === "done" && outputDir && (
              <button
                onClick={() => openFolder(outputDir)}
                className="flex-1 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-semibold flex items-center justify-center gap-1.5 transition-colors no-drag"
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
