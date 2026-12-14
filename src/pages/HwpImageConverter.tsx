import React, { useState, useRef, DragEvent } from "react";
import {
  UploadCloud,
  Sliders,
  Terminal,
  AlertCircle,
  CheckCircle,
  RotateCcw,
  FolderOpen,
  Puzzle,
  Check,
} from "lucide-react";
import ResetButton from "../components/ResetButton";
import LogView, { log, type LogEntry } from "../components/LogView";
import { useReportBusy } from "../widget/useWidget";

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

type HwpState = {
  status: "idle" | "ready" | "scanned" | "converting" | "success" | "error";
  filePath: string;
  fileName: string;
  fileType: string; // "hwp" | "hwpx"
  images: ImageInfo[];
  targetCount: number;
  totalCount: number;
  convertedCount: number;
  skippedCount: number;
  outputDir: string;
  outputPath: string;
  linkedCount: number; // 링크를 건 그림 수(추가 기능 '링크 걸기')
  cellFillCount: number; // 스캔: 그림 개체로 꺼낼 수 있는 셀 배경 그림 수
  cellFilledCount: number; // 변환: 셀 배경에서 꺼낸 그림 수(추가 기능 '셀 배경그림 꺼내기')
  errorMessage?: string;
  logs: LogEntry[];
};

const INITIAL_STATE: HwpState = {
  status: "idle",
  filePath: "",
  fileName: "",
  fileType: "",
  images: [],
  targetCount: 0,
  totalCount: 0,
  convertedCount: 0,
  skippedCount: 0,
  outputDir: "",
  outputPath: "",
  linkedCount: 0,
  cellFillCount: 0,
  cellFilledCount: 0,
  logs: [],
};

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

/** 스캔 요약 한 줄 — 그림 수·형식별 개수·변환 대상(·셀 배경 그림 수). 옵션을 바꾸면 이 줄만 다시 만든다. */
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

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/* ─────────────── 컴포넌트 ─────────────── */

export default function HwpImageConverter() {
  const [state, setState] = useState<HwpState>(INITIAL_STATE);
  const [optionId, setOptionId] = useState<OptionId>(DEFAULT_OPTION);
  // 추가 기능 '링크 걸기': 정리한 결과 문서의 그림을 '링크 이미지' 폴더로 꺼내 연결 그림으로 바꿈.
  // 켜면 결과 파일 이름도 '(변환+링크) 원본이름'으로 따로 저장된다(서버가 정함).
  const [linkOut, setLinkOut] = useState(false);
  // 추가 기능 '셀 배경그림 꺼내기': 정리하기 전에 표 셀의 배경 그림(셀 테두리/배경 → 그림)을
  // 같은 자리의 일반 그림 개체(글자처럼 취급)로 바꾼다. HWP·HWPX, 벡터·연결 그림 포함.
  const [cellFillOut, setCellFillOut] = useState(false);
  const [dragActive, setDragActive] = useState(false);

  // 선택된 정리 옵션에서 백엔드로 보낼 변환 범위(mode)와 사이즈 조정 여부를 파생합니다.
  const selectedOption = CLEANUP_OPTIONS.find((o) => o.id === optionId);
  const mode: ConvertMode = selectedOption?.mode ?? "selective";
  const sizeAdjust: boolean = selectedOption?.sizeAdjust ?? false;
  const fileInputRef = useRef<HTMLInputElement>(null);

  /* ── 파일 드롭/선택 ── */

  const handleDragOver = (e: DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (!dragActive) setDragActive(true);
  };

  const handleDragLeave = (e: DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
  };

  const selectFile = (filePath: string, fileName: string) => {
    const ext = fileName.split(".").pop()?.toLowerCase() || "";
    if (ext !== "hwp" && ext !== "hwpx") {
      setState((prev) => ({
        ...prev,
        status: "error",
        errorMessage: "HWP 또는 HWPX 파일만 지원합니다.",
      }));
      return;
    }

    setState((prev) => ({
      ...INITIAL_STATE,
      status: "ready",
      filePath,
      fileName,
      fileType: ext,
      logs: [],
    }));
  };

  const handleDrop = (e: DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);

    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const file = e.dataTransfer.files[0];
      const filePath = (window as any).electronAPI
        ? (window as any).electronAPI.getPathForFile(file)
        : (file as any).path;
      if (filePath) {
        selectFile(filePath, file.name);
      }
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const file = e.target.files[0];
      const filePath = (window as any).electronAPI
        ? (window as any).electronAPI.getPathForFile(file)
        : (file as any).path;
      if (filePath) {
        selectFile(filePath, file.name);
      }
    }
  };

  /* ── 정리 옵션 변경 시 대상 수 재계산 ── */

  const changeOption = (newId: OptionId) => {
    setOptionId(newId);
    const newMode = CLEANUP_OPTIONS.find((o) => o.id === newId)?.mode ?? "selective";
    if (state.images.length > 0) {
      const newTarget = countTargets(state.images, newMode);
      setState((prev) => ({
        ...prev,
        targetCount: newTarget,
        logs: prev.logs.map((l) => (l.tag === "스캔" ? scanLine(prev.images, newTarget, prev.cellFillCount) : l)),
      }));
    }
  };

  /* ── 시작 액션 (스캔 후 변환 자동 진행) ── */

  const startAction = async () => {
    if (!state.filePath) return;

    setState((prev) => ({
      ...prev,
      status: "converting", // 스캔 중에도 진행 중 상태로 표시
    }));

    try {
      const res = await fetch("/api/hwp-image/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: state.filePath }),
      });
      const data = await res.json();

      if (data.success && data.images) {
        const targetCount = countTargets(data.images, mode);
        const cellFills: number = data.cellFills || 0;
        const mismatched = (data.images as ImageInfo[]).filter((img) => img.nameExt && img.used !== false);

        // 스캔 결과 저장 후 바로 변환 시작
        const scanLogs: LogEntry[] = [
          ...state.logs.filter((l) => l.tag !== "스캔" && l.tag !== "확장자"), // 다시 시작해도 한 번만
          scanLine(data.images, targetCount, cellFills),
          ...(mismatched.length > 0
            ? [log("확장자", `이름과 실제 형식이 다른 그림 ${mismatched.length}개 → .jpg로 맞춤`)]
            : []),
        ];
        setState((prev) => ({
          ...prev,
          status: "scanned", // 임시로 scanned 상태를 거침
          images: data.images,
          targetCount,
          totalCount: data.images.length,
          cellFillCount: cellFills,
          logs: scanLogs,
        }));

        if (targetCount > 0 || linkOut || (cellFillOut && cellFills > 0)) {
          // 변환할 그림이 없어도 링크 걸기나 셀 배경그림 꺼내기가 할 일이 있으면 진행한다.
          // 상태 업데이트를 기다렸다가 변환 트리거 (timeout으로 약간의 딜레이)
          // 이 클로저의 state.logs는 스캔 전 것이라, 스캔 줄을 직접 넘긴다.
          setTimeout(() => triggerConversion(targetCount, scanLogs, cellFills), 100);
        } else {
          setState((prev) => ({
            ...prev,
            status: "success",
            logs: [
              ...prev.logs,
              log("안내", cellFillOut ? "변환할 그림·꺼낼 셀 배경 그림 없음" : "변환할 그림 없음"),
            ],
          }));
        }
      } else {
        setState((prev) => ({
          ...prev,
          status: "error",
          errorMessage: data.error || "이미지를 찾을 수 없습니다.",
        }));
      }
    } catch (err: any) {
      setState((prev) => ({
        ...prev,
        status: "error",
        errorMessage: "스캔 중 오류가 발생했습니다.",
      }));
    }
  };

  /* ── 변환 시작 ── */

  const triggerConversion = async (tCount?: number, baseLogs?: LogEntry[], cellFills?: number) => {
    const targets = tCount !== undefined ? tCount : state.targetCount;
    const cells = cellFills !== undefined ? cellFills : state.cellFillCount;
    if (!state.filePath || (targets === 0 && !linkOut && !(cellFillOut && cells > 0))) return;

    setState((prev) => ({
      ...prev,
      status: "converting",
      convertedCount: 0,
      skippedCount: 0,
      linkedCount: 0,
      cellFilledCount: 0,
    }));

    try {
      const response = await fetch("/api/hwp-image/convert", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: state.filePath, mode, sizeAdjust, link: linkOut, cellFill: cellFillOut }),
      });

      const reader = response.body?.getReader();
      if (!reader) throw new Error("No reader from response");
      const decoder = new TextDecoder("utf-8");

      let converted = 0;
      let skippedCount = 0;
      let outputDir = "";
      let outputPath = "";
      // 상태가 클로저에 묶이지 않도록 여기서 추가
      let logs = baseLogs ? [...baseLogs] : [...state.logs];
      let wrapped = 0;
      let linked = 0;
      let cellFilled = 0;
      let result = { converted: 0, skipped: 0 };

      let buffer = ""; // NDJSON 한 줄이 청크 경계에서 잘려도 이어붙이도록 버퍼링
      while (true) {
        const { done, value } = await reader.read();
        buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
        const parts = buffer.split("\n");
        buffer = done ? "" : parts.pop() ?? "";
        const lines = parts.filter((l) => l.trim());

        for (const line of lines) {
          try {
            const data = JSON.parse(line);

            const add = (...entries: LogEntry[]) => {
              logs = [...logs, ...entries];
              setState((prev) => ({ ...prev, convertedCount: converted, skippedCount, logs }));
            };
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
                add(log("변환", text, "success", { ...pageInfo(data), detail: true }));
              } else {
                skippedCount++;
                add(log("실패", `${data.name}: ${data.message || "알 수 없는 오류"}`, "fail", pageInfo(data)));
              }
            } else if (data.event === "done") {
              result = { converted: data.totalConverted, skipped: data.totalSkipped };
            } else if (data.event === "size") {
              add(log("사이즈", `${data.name ? `${data.name}: ` : ""}${data.message}`, "size", { ...pageInfo(data), detail: true }));
            } else if (data.event === "rotate") {
              // 바로 세운 그림은 '자세히'에, 그대로 둔 그림은 PDF 변환 전 직접 확인하도록 오류로.
              add(
                data.success
                  ? log("회전", `${data.name}: ${data.message}`, "rotate", { ...pageInfo(data), detail: true })
                  : log("회전 유지", `${data.name}: ${data.message}`, "fail", pageInfo(data))
              );
            } else if (data.event === "wrap") {
              // 투명 배경 그림을 '글 앞으로' → '글 뒤로'(JPG의 흰 바탕이 글자를 가리지 않게).
              wrapped++;
              add(log("배치", `${data.name}: ${data.message}`, "layout", { ...pageInfo(data), detail: true }));
            } else if (data.event === "rotateDone") {
              if (data.fixed) add(log("회전", `회전된 그림 ${data.fixed}개 바로 세움`, "rotate"));
            } else if (data.event === "approx") {
              add(log("안내", `${data.fromPage}쪽부터 쪽 번호는 근사치 (~ 표시, 표가 여러 쪽에 걸침)`));
            } else if (data.event === "unused") {
              const names = (data.names as string[] | undefined) ?? [];
              const more = data.count > names.length ? ` 외 ${data.count - names.length}개` : "";
              add(
                log("제외", `문서에서 쓰지 않는 그림 ${data.count}개는 건너뜀`),
                log("제외", `${names.join(", ")}${more}`, "info", { detail: true })
              );
            } else if (data.event === "link") {
              // 링크를 건 그림 하나: 원래 이름 → 폴더 안 파일 이름(쪽 순서, 실제 쪽 기준).
              // 이 줄의 칩은 파일 이름과 같은 실제 쪽이다(인쇄 번호가 다르면 printedPage).
              const where = typeof data.page === "number"
                ? { chipTitle: `문서의 ${data.page}번째 쪽${data.printedPage ? ` · 인쇄 번호 ${data.printedPage}` : ""}` }
                : {};
              add(log("링크", `${data.from} → ${data.name}`, "success", { ...pageInfo(data), ...where, detail: true }));
            } else if (data.event === "linkDone") {
              linked = data.linked || 0;
              const kept = (data.kept as string[] | undefined) ?? [];
              if (data.error) {
                add(log("링크", data.error, "fail"));
              } else if (!linked) {
                add(log("링크", "링크를 걸 그림 없음"));
              } else {
                add(log("링크", `그림 ${linked}개 → '${data.folder}' 폴더로 꺼내 링크 (문서와 함께 두세요)`, "success"));
              }
              if (kept.length) {
                add(
                  log("링크", `링크를 걸 수 없는 형식 ${kept.length}개는 문서에 포함된 채로 둠`, "warn"),
                  log("링크", kept.join(", "), "info", { detail: true })
                );
              }
            } else if (data.event === "cellFill") {
              // 셀 배경 → 그림 개체로 꺼낸 셀은 '자세히'에, 그대로 둔 셀은 사유와 함께 주의 줄로.
              const who = data.name ? `${data.name}: ` : "";
              add(
                data.success
                  ? log("셀 배경", `${who}${data.message}`, "success", { ...pageInfo(data), detail: true })
                  : log("셀 배경", `${who}${data.message}`, "warn", pageInfo(data))
              );
            } else if (data.event === "cellFillDone") {
              cellFilled = data.extracted || 0;
              if (data.error) {
                add(log("셀 배경", data.error, "fail"));
              } else if (!cellFilled && !data.kept) {
                add(log("셀 배경", "셀 배경 그림 없음"));
              } else if (cellFilled) {
                add(log("셀 배경", `셀 배경 그림 ${cellFilled}개 → 일반 그림 개체로 꺼냄`, "success"));
              }
            } else if (data.event === "sizeDone") {
              add(log("사이즈", `용량 줄임 ${data.adjusted}개 · 그대로 ${data.skipped}개`, "size"));
            } else if (data.event === "complete") {
              outputDir = data.outputDir || "";
              outputPath = data.outputPath || "";
              const fileName = outputPath.split(/[\\/]/).pop() || outputPath;
              const extra: LogEntry[] = wrapped ? [log("배치", `투명 배경 그림 ${wrapped}개 → 글 뒤로`, "layout")] : [];
              add(
                ...extra,
                // done의 totalSkipped에는 선택 정리가 일부러 두는 그림도 들어 있어, 실패는
                // progress의 실패 줄로 센 skippedCount를 쓴다.
                log(
                  "완료",
                  `${fileName} · 변환 ${result.converted}${skippedCount ? ` · 실패 ${skippedCount}` : ""}${
                    cellFilled ? ` · 셀 배경 ${cellFilled}` : ""
                  }${linked ? ` · 링크 ${linked}` : ""}`,
                  "success"
                )
              );
            } else if (data.event === "error") {
              add(log("오류", data.error, "fail"));
            }
          } catch {
            // 잘못된 JSON 라인은 무시
          }
        }
        if (done) break;
      }

      setState((prev) => ({
        ...prev,
        status: "success",
        convertedCount: converted,
        skippedCount: skippedCount,
        outputDir,
        outputPath,
        linkedCount: linked,
        cellFilledCount: cellFilled,
        logs,
      }));
    } catch (err: any) {
      setState((prev) => ({
        ...prev,
        status: "error",
        errorMessage: "변환 통신 중 오류가 발생했습니다.",
      }));
    }
  };

  /* ── 폴더 열기 ── */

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

  const resetOptions = () => {
    setOptionId(DEFAULT_OPTION);
    setLinkOut(false);
    setCellFillOut(false);
  };

  const resetFiles = () => {
    setState(INITIAL_STATE);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const resetResult = () => {
    setState((prev) =>
      prev.images.length
        ? {
            ...prev,
            status: "scanned",
            convertedCount: 0,
            skippedCount: 0,
            linkedCount: 0,
            cellFilledCount: 0,
            outputDir: "",
            outputPath: "",
            errorMessage: undefined,
            logs: prev.logs.filter((l) => l.tag === "스캔" || l.tag === "확장자"), // 스캔 로그만 유지
          }
        : INITIAL_STATE
    );
  };

  /* ── 렌더링 변수 ── */

  const busy = state.status === "converting";
  useReportBusy(busy); // 독의 작업 중 점
  const total = state.targetCount || 1;
  const done = state.convertedCount + state.skippedCount;
  const donePct = state.targetCount ? Math.round((done / total) * 100) : 0;
  const R = 34;
  const C = 2 * Math.PI * R;

  return (
    <div className="grid grid-cols-[3fr_7fr] gap-4 flex-1 min-h-0 relative z-10">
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
                onClick={() => changeOption(opt.id)}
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

      {/* ===== Right: 파일(2) / 결과(3) ===== */}
      <div className="grid grid-rows-[minmax(0,2fr)_minmax(0,5fr)] gap-4 min-h-0">
        {/* ----- 파일 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <UploadCloud className="w-[18px] h-[18px] text-teal-400" /> HWP / HWPX 파일
            <ResetButton onClick={resetFiles} disabled={busy} title="파일 초기화" />
          </h3>

          <div className="flex-1 flex flex-col min-h-0">
            {state.status === "idle" ? (
              <div
                id="hwp-dropzone"
                onDragOver={handleDragOver}
                onDragLeave={handleDragLeave}
                onDrop={handleDrop}
                onClick={() => fileInputRef.current?.click()}
                className={`flex-1 min-h-[70px] border-2 border-dashed rounded-2xl flex flex-col items-center justify-center text-center px-3 transition-all cursor-pointer no-drag ${
                  dragActive
                    ? "border-teal-400 bg-teal-500/10"
                    : "border-line-strong hover:border-ink/20 hover:bg-ink/[0.03]"
                }`}
              >
                <input
                  id="hwp-file-input"
                  type="file"
                  ref={fileInputRef}
                  onChange={handleFileChange}
                  accept=".hwp,.hwpx"
                  className="hidden"
                />
                <UploadCloud className="w-7 h-7 text-teal-400 mb-1.5" />
                <p className="text-ink text-sm font-medium">HWP/HWPX 파일 첨부</p>
                <p className="text-slate-500 text-[13px] mt-0.5">한글 2010(.hwp) · 한글 2022(.hwpx)</p>
              </div>
            ) : (
              <div className="flex-1 flex flex-col gap-2 min-h-0 justify-center">
                <div className="bg-teal-500/5 border border-teal-500/40 rounded-xl p-2.5 text-center">
                  <div className="flex items-center justify-center gap-1.5 text-teal-400 font-bold text-base">
                    <CheckCircle className="w-4 h-4" />
                    {state.fileName}
                  </div>
                  {state.status !== "ready" && (
                    <>
                      <div className="text-slate-400 text-[13px] mt-1">
                        {state.fileType.toUpperCase()} · 전체 {state.totalCount}개 이미지 · 변환 대상{" "}
                        <span className="text-teal-400 font-semibold">{state.targetCount}개</span>
                      </div>
                      {state.images.length > 0 && (
                        <div className="text-slate-500 text-[13px] mt-1 flex flex-wrap justify-center gap-x-2 gap-y-0.5">
                          {(() => {
                            const counts: Record<string, number> = {};
                            state.images.forEach((img) => {
                              const key = formatLabel(img);
                              counts[key] = (counts[key] || 0) + 1;
                            });
                            return Object.entries(counts).map(([fmt, cnt]) => (
                              <span key={fmt}>{fmt}:{cnt}</span>
                            ));
                          })()}
                        </div>
                      )}
                    </>
                  )}
                  {state.status === "ready" && (
                    <div className="text-slate-400 text-[13px] mt-1">
                      {state.fileType.toUpperCase()} 문서 대기 중
                    </div>
                  )}
                </div>
                {(state.status === "ready" || state.status === "scanned") && (
                  <button
                    onClick={startAction}
                    className="w-full bg-amber-500 hover:bg-amber-400 text-slate-900 font-bold py-2.5 rounded-xl shadow-lg shadow-amber-900/30 transition-all active:scale-95 no-drag"
                  >
                    변환 시작
                  </button>
                )}
                {state.status === "scanned" && state.targetCount === 0 && !linkOut &&
                  !(cellFillOut && state.cellFillCount > 0) && (
                  <p className="text-slate-500 text-sm text-center">변환 대상 이미지가 없습니다</p>
                )}
                {state.status === "converting" && (
                  <p className="text-amber-400 text-sm text-center animate-pulse">
                    {state.targetCount > 0
                      ? "변환 진행 중…"
                      : cellFillOut && state.cellFillCount > 0
                      ? "셀 배경 꺼내는 중…"
                      : linkOut && state.images.length
                      ? "링크 거는 중…"
                      : "분석 진행 중…"}
                  </p>
                )}
                {state.status === "success" && (
                  <p className="text-teal-400 text-sm text-center flex items-center justify-center gap-1">
                    <CheckCircle className="w-[18px] h-[18px]" /> 완료
                  </p>
                )}
              </div>
            )}
          </div>

        </section>

        {/* ----- 진행 및 결과 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <Terminal className="w-[18px] h-[18px] text-teal-400" /> 진행 및 결과
            <ResetButton onClick={resetResult} disabled={busy} title="결과 초기화" />
          </h3>

          {/* status block */}
          <div className="shrink-0 mb-3 flex items-center justify-center min-h-[56px]">
            {state.status === "converting" && (
              <div className="flex items-center gap-4">
                <div className="relative w-20 h-20">
                  <svg className="w-full h-full transform -rotate-90">
                    <circle cx="40" cy="40" r={R} className="stroke-ink/10" strokeWidth="6" fill="transparent" />
                    <circle
                      cx="40"
                      cy="40"
                      r={R}
                      className="stroke-amber-400"
                      strokeWidth="6"
                      fill="transparent"
                      strokeDasharray={C}
                      strokeDashoffset={C * (1 - donePct / 100)}
                      strokeLinecap="round"
                    />
                  </svg>
                  <div className="absolute inset-0 flex items-center justify-center font-bold text-lg">{donePct}%</div>
                </div>
                <div className="text-left">
                  <p className="text-amber-400 text-base font-semibold animate-pulse">
                    {state.targetCount > 0
                      ? "변환 중…"
                      : cellFillOut && state.cellFillCount > 0
                      ? "셀 배경 꺼내는 중…"
                      : linkOut && state.images.length
                      ? "링크 거는 중…"
                      : "변환 중…"}
                  </p>
                  <p className="text-slate-400 text-sm mt-1">
                    대상 {state.targetCount} · 완료 {done}
                  </p>
                </div>
              </div>
            )}
            {state.status === "success" && (
              <div className="flex flex-wrap items-center justify-center gap-2">
                <span
                  className={`flex items-center gap-1 font-bold text-base ${
                    state.skippedCount === 0 ? "text-teal-400" : "text-red-400"
                  }`}
                >
                  {state.skippedCount === 0 ? (
                    <CheckCircle className="w-5 h-5" />
                  ) : (
                    <AlertCircle className="w-5 h-5" />
                  )}{" "}
                  변환 종료
                </span>
                <span className="bg-teal-500/10 text-teal-300 px-2.5 py-1 rounded-lg text-sm font-semibold">
                  성공 {state.convertedCount}
                </span>
                {state.skippedCount > 0 && (
                  <span className="bg-red-500/15 text-red-300 ring-1 ring-red-400/30 px-2.5 py-1 rounded-lg text-sm font-semibold">
                    실패 {state.skippedCount}
                  </span>
                )}
                {state.cellFilledCount > 0 && (
                  <span className="bg-teal-500/10 text-teal-300 px-2.5 py-1 rounded-lg text-sm font-semibold">
                    셀 배경 {state.cellFilledCount}
                  </span>
                )}
                {state.linkedCount > 0 && (
                  <span className="bg-teal-500/10 text-teal-300 px-2.5 py-1 rounded-lg text-sm font-semibold">
                    링크 {state.linkedCount}
                  </span>
                )}
              </div>
            )}
            {state.status === "error" && (
              <div className="flex flex-col items-center gap-1 text-center">
                <AlertCircle className="w-7 h-7 text-red-400" />
                <p className="text-slate-400 text-sm px-2">{state.errorMessage}</p>
              </div>
            )}
            {(state.status === "idle" || state.status === "scanned") && (
              <p className="text-slate-600 text-sm text-center px-2">
                {state.status === "scanned"
                  ? "'변환 시작'을 누르면 진행 상황이 표시됩니다"
                  : "HWP/HWPX 파일을 추가하면 시작할 수 있습니다"}
              </p>
            )}
          </div>

          {/* log window */}
          <LogView entries={state.logs} accent="teal" />

          {/* actions */}
          <div className="flex gap-2 mt-3 shrink-0">
            {state.status === "success" && state.outputDir && (
              <button
                onClick={() => openFolderPath(state.outputDir)}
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
