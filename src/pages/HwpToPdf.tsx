import React, { useEffect, useRef, useState, DragEvent } from "react";
import {
  UploadCloud,
  Sliders,
  Terminal,
  FolderOpen,
  X,
  ArrowDownAZ,
  Plus,
  Sparkles,
  CircleStop,
  Check,
} from "lucide-react";
import ResetButton from "../components/ResetButton";
import { Lane, Lanes, RunRing, StepDots } from "../components/RunProgress";
import LogView, { log, CHIP_BASE, type LogEntry } from "../components/LogView";
import { useReportBusy } from "../widget/useWidget";
import { openFolder, readNdjson } from "../api";

/**
 * PDF 변환 (KS-AutoCover 이식). 고른 버전의 한글을 숨겨 띄워 문서를 열고 Adobe PDF 프린터로 인쇄한다 —
 * Acrobat의 인쇄 설정(경성인쇄용 등)이 그대로 쓰이고, 쪽마다 문서의 용지 크기대로 나온다.
 * 결과는 원본 옆의 "이름.pdf"(있으면 "이름 (1).pdf"). 변환할 페이지를 고르면 한글 인쇄의 '일부분'(쪽번호
 * 기준)으로 그 쪽만 — "(3-5p) 이름.pdf" / "(3p) 이름.pdf".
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
  stage?: "printing" | "pdf" | "stitch"; // 인쇄 중 / 인쇄가 끝나 Adobe가 PDF를 만드는 중(또는 차례 기다림) / 찢어진 그림 찾기·합치기
  stitch?: { step: StitchStep; done: number; total: number };
  torn?: { done: number; total: number }; // 합치기 단계: 합친 그림 / 찢어진 그림 — 재변환·확인에서도 계속 보여 준다
  fixed?: { merged: number; left: number }; // 끝난 뒤: 합친 그림 · 찢어진 채 남은 그림(stitch 이벤트)
};

/** 찢어진 그림 합치기 단계: 1차 PDF에서 찾기 → PS에서 합치기 → 다시 PDF → 확인 (찢어진 그림이 없으면 찾기에서 끝) */
type StitchStep = "scan" | "merge" | "distill" | "verify";

/** 인쇄가 끝난 문서의 단계 — make = Distiller가 1차 PDF를 만드는 중 */
type PostStep = "make" | StitchStep;
/** dot = 단계 점 옆 짧은 이름, doing = 풀어 쓴 설명(툴팁) */
const POST_STEPS: { id: PostStep; dot: string; doing: string }[] = [
  { id: "make", dot: "변환", doing: "인쇄한 내용으로 PDF 만드는 중" },
  { id: "scan", dot: "찾기", doing: "찢어진 그림 찾는 중" },
  { id: "merge", dot: "합치기", doing: "찢어진 그림 합치는 중" },
  { id: "distill", dot: "재변환", doing: "합친 그림으로 PDF 다시 만드는 중" },
  { id: "verify", dot: "확인", doing: "합친 PDF 확인 중" },
];
const stepIndex = (s: PostStep) => POST_STEPS.findIndex((p) => p.id === s);
/** 파일 목록에 붙는 짧은 단계 이름 */
const LIST_STEP: Record<StitchStep, string> = {
  scan: "그림 찾는 중",
  merge: "그림 합치는 중",
  distill: "다시 만드는 중",
  verify: "확인 중",
};

/** 전체 진행에서 인쇄가 차지하는 몫 — 나머지는 PDF 만들기·그림 합치기(단계별) */
const PRINT_SHARE = 0.85;
const POST_AT: Record<PostStep, number> = { make: 0, scan: 0.25, merge: 0.5, distill: 0.7, verify: 0.9 };

/** 인쇄 뒤 작업이 얼마나 됐나(0~1) — 숫자가 있는 단계는 그 안에서도 나아간다 */
function postFraction(f: PdfFile): number {
  if (f.stage !== "stitch" || !f.stitch) return 0;
  const { step, done, total } = f.stitch;
  const inside = total ? Math.min(1, done / total) : 0;
  if (step === "scan") return POST_AT.scan + (POST_AT.merge - POST_AT.scan) * inside;
  if (step === "merge") return POST_AT.merge + (POST_AT.distill - POST_AT.merge) * inside;
  return POST_AT[step];
}

/** 지금 인쇄 중인 문서(한 번에 하나만 인쇄한다) — 예전 한글 '인쇄 중' 창이 보여 주던 쪽 진행. */
type Live = { index: number; name: string; page: number; pages: number; phase: "print" | "pdf" };

type Version = { id: "2010" | "2007" | "2022"; major: number; installed: boolean; exe: string; registered: boolean };
type Status = "idle" | "scanning" | "ready" | "converting" | "done" | "error";
type Font = "auto" | "outline";
type Scope = "all" | "range";
/** from/to = 입력 칸의 글자 그대로(숫자만) — 변환할 쪽은 pageRange()가 읽는다 */
type Options = { version: Version["id"]; font: Font; scope: Scope; from: string; to: string };

const DEFAULT_OPTIONS: Options = { version: "2010", font: "auto", scope: "all", from: "", to: "" };
const CANCELLED = "취소되었습니다"; // hwp_topdf가 취소한 문서에 다는 이유

/** 체크 상자 카드(삽입그림 정리의 추가 기능처럼). 둘 중 하나만 켜진다 — 문서 전체가 기본이고, 페이지 선택을
 *  끄면 다시 문서 전체(문서 전체는 눌러도 꺼지지 않음). */
const SCOPE_CARDS: { id: Scope; label: string; desc: string; tip?: string }[] = [
  { id: "all", label: "문서 전체", desc: "기본" },
  {
    id: "range",
    label: "페이지 선택",
    desc: "한글 쪽번호 기준",
    tip: "한글 인쇄의 '일부분'과 같이 쪽번호(새 번호로 시작이 반영된 번호)로 고릅니다",
  },
];

/**
 * 변환할 쪽 = 한글 인쇄의 '일부분'(쪽번호 기준 — 새 번호로 시작이 반영된 번호). 앞 칸만 쓰면 그 쪽만.
 * 고칠 것이 있으면 why(시작 버튼에 그대로 보임). PDF 이름은 "(3-5p) 이름.pdf" / "(3p) 이름.pdf".
 */
type PageRange = { from: number; to: number; text: string; prefix: string };
function pageRange(o: Options): { range?: PageRange; why?: string } {
  if (o.scope !== "range") return {};
  if (!o.from) return { why: o.to ? "시작 쪽을 입력하세요" : "변환할 쪽을 입력하세요" };
  const from = Number(o.from);
  const to = o.to ? Number(o.to) : from;
  if (from < 1) return { why: "쪽번호는 1부터입니다" };
  if (to < from) return { why: "끝 쪽이 시작 쪽보다 앞입니다" };
  return from === to
    ? { range: { from, to, text: `${from}`, prefix: `(${from}p) ` } }
    : { range: { from, to, text: `${from}~${to}`, prefix: `(${from}-${to}p) ` } };
}
const digits = (v: string) => v.replace(/\D/g, "").slice(0, 5);

/** 한 줄 카드 — 오른쪽 글은 기본값에만(사용자 의견 2026-12-21). 2007의 HWPX 불가는 툴팁과 파일 목록 칩으로 */
const VERSION_CARDS: { id: Version["id"]; label: string; desc: string; tip?: string }[] = [
  { id: "2010", label: "한글 2010", desc: "기본" },
  { id: "2022", label: "한글 2022", desc: "" },
  { id: "2007", label: "한글 2007", desc: "", tip: "HWPX 문서는 열 수 없음" },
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
  torn: undefined,
  fixed: undefined,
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
  const [outputDir, setOutputDir] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const busy = status === "converting" || status === "scanning";
  useReportBusy(busy); // 독의 작업 중 점
  // 한글 2007은 HWPX를 열지 못한다(ZIP을 글자로 읽어 깨진 PDF) — 2007을 고른 동안만 빼 두고 체크는 남긴다
  const no2007 = (f: PdfFile) => options.version === "2007" && f.format === "hwpx";
  const selected = files.filter((f) => f.checked && f.status === "ok" && !no2007(f));
  const held = files.filter((f) => f.checked && f.status === "ok" && no2007(f)).length; // 2007이라 뺀 HWPX
  const addLogs = (...entries: LogEntry[]) => setLogs((prev) => [...prev, ...entries]);
  const versionOf = (id: string) => versions?.find((v) => v.id === id);
  const engineOk = !!versionOf(options.version)?.installed;
  const { range, why: rangeWhy } = pageRange(options);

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
    if (busy || selected.length === 0 || !engineOk || !printer || rangeWhy) return;
    const order = selected.map((f) => f.id);
    const patch = (index: number, fields: Partial<PdfFile>) => {
      const id = order[index];
      setFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...fields } : f)));
    };

    const names = selected.map((f) => f.name);
    setFiles((prev) => prev.map(clearRun));
    setStatus("converting");
    setCancelling(false);
    setOutputDir("");
    setProgress({ done: 0, total: selected.length });
    setLive(null);
    setRunOrder(order);
    const fontLabel = FONT_OPTIONS.find((o) => o.id === options.font)?.label;
    const rangeLabel = range ? ` · 쪽번호 ${range.text}` : "";
    addLogs(log("시작", `한글 ${options.version} · 글꼴 ${fontLabel}${rangeLabel} · 문서 ${selected.length}개`));
    if (held) addLogs(log("제외", `HWPX ${held}개 — 한글 2007은 HWPX를 열 수 없음 (2010 · 2022로 변환)`, "warn"));

    let finalStatus: Status = "done";
    let dir = "";
    try {
      const response = await fetch("/api/hwp-pdf/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          files: selected.map((f) => f.path),
          version: options.version,
          font: options.font,
          ...(range ? { range: { from: range.from, to: range.to } } : {}),
        }),
      });
      if (!response.ok || !response.body) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || "변환을 시작하지 못했습니다.");
      }
      let sawError = false;
      let made = 0;
      let failed = 0;
      let madePages = 0;
      // 문서 하나의 줄들은 [파일] 이름 줄 아래에 모은다 — 바로 앞 줄이 같은 문서면 이름 줄을 다시 달지 않는다
      let lastDoc = -1;
      const docLog = (index: number, ...entries: LogEntry[]) => {
        addLogs(...(lastDoc === index ? [] : [log("파일", names[index] ?? "")]), ...entries);
        lastDoc = index;
      };
      const runLog = (...entries: LogEntry[]) => {
        addLogs(...entries);
        lastDoc = -1;
      };

      await readNdjson(response, (data) => {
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
            // 합치기의 done/total은 그러데이션·투명까지 센 '고칠 것' — 화면 숫자는 찢어진 그림만(picsTotal)
            ...(data.step === "merge" && typeof data.picsTotal === "number"
              ? { torn: { done: data.pics || 0, total: data.picsTotal } }
              : {}),
          });
          break;
        case "range": {
          // 변환할 쪽: 한글이 인쇄한 쪽 수가 입력한 쪽 수와 다름. 많으면 같은 쪽번호가 여러 곳(구역마다 새 번호로
          // 시작 — 한글 2010·2007은 그 번호인 쪽을 모두 인쇄), 적으면 없는 번호(2022는 쪽번호가 찍힌 쪽만)
          const more = data.pages > data.asked;
          docLog(
            data.index,
            log(
              "쪽",
              `쪽번호 ${data.text} → ${data.pages}쪽 변환 (${more ? "같은 번호가 여러 곳" : "없는 번호는 건너뜀"})`,
              more ? "warn" : "info"
            )
          );
          break;
        }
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
            docLog(data.index, log("실패", data.error, "fail"));
          }
          break;
        }
        case "stitch": {
          // 한글이 띠로 나눠 인쇄해 찢어진 그림 → PostScript에서 한 장으로 합침(ps_stitch), 그러데이션 띠 이음매,
          // 투명도(바둑판 무늬 · 흰 바탕에 섞여 아래를 가린 그러데이션) → 진짜 투명.
          // 로그는 파일 이름 한 줄([파일]) 아래 한 일마다 한 줄 — 긴 파일 이름에 붙여 한 줄로 이으면 읽기 어려웠다
          // (사용자 의견 2026-12-16). 성공은 짧게, 실패는 남은 것만.
          patch(data.index, { fixed: { merged: data.groups || 0, left: data.skipped || 0 } });
          const lines: LogEntry[] = [];
          if (data.groups) lines.push(log("조각", `찢어진 그림 ${data.groups}개 합침`, "success"));
          if (data.grads) lines.push(log("조각", `그러데이션 ${data.grads}개 이음매 없앰`, "success"));
          if (data.alphas) lines.push(log("투명", `투명도 ${data.alphas}개 바로잡음`, "success"));
          // 2022의 HFT 글자: 가는 가로줄 수만 개(줄무늬) → 채운 경로 하나(ps_stitch._strokes). 빠른 방식(HftMode)의
          // 투명 비트맵 글자를 색 마스크로 바꾼 것(_xors)은 늘 하는 일이라 알리지 않고, 못 바꾼 것만 알린다.
          if (data.glyphs) lines.push(log("글자", `줄무늬 글자 ${data.glyphs}곳 바로잡음${pageList(data.glyphPages)}`, "success"));
          if (data.glyphSkipped) lines.push(log("글자", `HFT 글자 ${data.glyphSkipped}곳 바로잡지 못함`, "warn"));
          if (data.skipped) {
            const where = pageList(data.skippedPages);
            const why = data.message ? ` — ${data.message}` : "";
            lines.push(log("조각", `찢어진 채 남음 ${data.skipped}개${where}${why}`, "warn"));
          }
          if (data.alphaSkipped) {
            const where = pageList(data.alphaPages);
            const why = data.alphaMessage ? ` — ${data.alphaMessage}` : "";
            lines.push(log("투명", `투명도 그대로 남음 ${data.alphaSkipped}개${where}${why}`, "warn"));
          }
          if (!data.ok && !data.skipped && !data.alphaSkipped) {
            lines.push(log("조각", `찢어진 그림을 합치지 못함 — ${data.message}`, "warn"));
          }
          if (lines.length) docLog(data.index, ...lines);
          break;
        }
        case "warn":
          runLog(log("주의", data.message, "warn"));
          break;
        case "done": {
          // 결과 요약은 로그 한 줄로 — 위 진행 표시는 끝나도 그대로 남는다(사용자 의견 2026-12-16)
          const skipped = data.cancelled ? data.total - data.made - failed : 0;
          const madeText = `PDF ${data.made}개${madePages > 0 ? ` · ${madePages.toLocaleString()}쪽` : ""}`;
          const fails = failed ? ` · 실패 ${failed}` : "";
          if (data.cancelled) {
            runLog(
              log("취소", data.made ? `변환을 중단함 — ${madeText}${fails} · 취소 ${skipped}` : "변환을 취소함 — 만든 PDF 없음", "warn")
            );
          } else if (data.made) {
            runLog(log("완료", `${madeText}${fails}`, "success"));
          }
          break;
        }
        case "error":
          sawError = true;
          runLog(log("오류", data.error, "fail"));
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
      });
    } catch (e: any) {
      finalStatus = "error";
      addLogs(log("오류", e.message || "통신 오류로 중단됨", "fail"));
    }
    setOutputDir(dir);
    setCancelling(false);
    setLive(null);
    setFiles((prev) => prev.map((f) => (f.stage ? { ...f, stage: undefined, stitch: undefined } : f)));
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
    setRunOrder([]);
    setOutputDir("");
    setProgress({ done: 0, total: 0 });
    setStatus("idle");
  };

  const resetResult = () => {
    setFiles((prev) => prev.map(clearRun));
    setLogs([]);
    setRunOrder([]);
    setOutputDir("");
    setProgress({ done: 0, total: 0 });
    setStatus(files.length ? "ready" : "idle");
  };

  /* ── 렌더링 ── */

  // 진행은 세 갈래로 따로 보인다 — 인쇄(한 번에 한 문서)와 PDF 만들기·찢어진 그림 합치기(Distiller, 한 번에
  // 한 문서)는 서로 다른 문서에서 동시에 돌아간다(B를 인쇄하는 동안 A의 그림을 합침). 예전엔 막대 하나에
  // 섞어 99%에서 깜빡이며 멈춘 것처럼 보였다(2026-12-16 사용자 의견).
  //  * 전체(원형): 문서마다 인쇄 85% + 인쇄 뒤 작업 15%(단계별), 모든 문서의 쪽 수를 알면 쪽 수로 가중.
  //    100%는 모든 PDF가 실제로 생긴 뒤에만("100%인데 PDF가 없어요").
  //  * 인쇄(막대): 인쇄 중인 문서의 보낸 쪽 / 전체 쪽.
  //  * PDF(막대 + 단계 점): Distiller가 맡은 문서의 단계 — 숫자가 있는 단계(그림 찾기 n/N쪽, 합치기
  //    n/N장)만 채우는 막대, 잴 수 없는 단계(PDF 만들기, 다시 만들기, 확인)는 흐르는 줄무늬.
  const runFiles = runOrder.map((id) => files.find((f) => f.id === id)).filter(Boolean) as PdfFile[];
  const finished = (f: PdfFile) => !!f.outcome || !!f.note;
  const afterPrint = (f: PdfFile) => !finished(f) && (f.stage === "pdf" || f.stage === "stitch");
  const postQueue = runFiles.filter(afterPrint); // 인쇄가 끝나 Distiller 차례를 기다리거나 하는 중(앞이 지금 문서)
  const post = postQueue[0];
  const postStep: PostStep | null = post ? (post.stage === "stitch" && post.stitch ? post.stitch.step : "make") : null;
  const printing = live && live.phase === "print" ? live : null;
  const allPrinted = runFiles.length > 0 && runFiles.every((f) => finished(f) || afterPrint(f));
  const allPagesKnown = runFiles.length > 0 && runFiles.every((f) => (f.pages ?? 0) > 0);
  const docFrac = (f: PdfFile) => {
    if (finished(f)) return 1;
    if (afterPrint(f)) return PRINT_SHARE + (1 - PRINT_SHARE) * postFraction(f);
    if (f.stage === "printing" && f.pages) return PRINT_SHARE * Math.min(1, (f.sent ?? 0) / f.pages);
    return 0;
  };
  const weight = (f: PdfFile) => (allPagesKnown ? f.pages ?? 0 : 1);
  const weightSum = runFiles.reduce((s, f) => s + weight(f), 0);
  const rawPct = weightSum ? Math.floor((runFiles.reduce((s, f) => s + weight(f) * docFrac(f), 0) / weightSum) * 100) : 0;
  const pct = runFiles.length > 0 && runFiles.every(finished) ? 100 : Math.min(99, rawPct);
  const printPct = printing && printing.pages ? Math.min(100, Math.floor((printing.page / printing.pages) * 100)) : 0;
  const postCount =
    post?.stage === "stitch" && post.stitch && post.stitch.total && (postStep === "scan" || postStep === "merge")
      ? post.stitch
      : null;
  // 끝나도 진행 표시는 남는다 — 막대 오른쪽 숫자도 처음부터 끝까지(사용자 의견 2026-12-16)
  const running = status === "converting";
  const allFinished = runFiles.length > 0 && runFiles.every(finished);
  const totalPages = runFiles.reduce((s, f) => s + (f.pages ?? 0), 0);
  const printedPages = runFiles.reduce(
    (s, f) => s + (f.outcome === "ok" || afterPrint(f) ? f.pages ?? f.sent ?? 0 : f.sent ?? 0),
    0
  );
  /** 인쇄 줄 오른쪽 — 인쇄 중엔 그 문서의 쪽, 아직 안 열었거나 다 끝나면 모든 문서의 쪽 합 */
  const printRight = (() => {
    const of = (n: number) => (n ? n.toLocaleString() : "–");
    if (running && printing) return `${printing.page.toLocaleString()} / ${of(printing.pages)}쪽`;
    if (running && !allPrinted) {
      const next = runFiles.find((f) => !finished(f) && !afterPrint(f));
      return `${(next?.sent ?? 0).toLocaleString()} / ${of(next?.pages ?? 0)}쪽`;
    }
    return `${printedPages.toLocaleString()} / ${of(totalPages)}쪽`;
  })();
  /** PDF 줄 오른쪽 — 단계의 숫자: 찾기 = 살펴본 쪽, 합치기 = 합친 그림 / 찢어진 그림(조각·그러데이션 수가
   *  아니라 — 사용자 의견 2026-12-16). 숫자가 없는 단계는 그 문서의 쪽(변환 0 / N쪽), 재변환·확인은 합친 그림
   *  그대로, 기다릴 땐 다음 문서, 끝나면 합친 그림 / 찢어진 그림 합(찢어진 그림이 없었으면 만든 PDF의 쪽 합). */
  const postRight = (() => {
    const of = (n: number) => (n ? n.toLocaleString() : "–");
    const pics = (d: number, n: number) => `그림 ${d.toLocaleString()} / ${n.toLocaleString()}개`;
    if (running && post && postStep) {
      const pages = post.pages ?? 0;
      if (postStep === "scan" && postCount) {
        return `${postCount.done.toLocaleString()} / ${postCount.total.toLocaleString()}쪽`;
      }
      if ((postStep === "merge" || postStep === "distill" || postStep === "verify") && post.torn?.total) {
        return pics(post.torn.done, post.torn.total);
      }
      if (postStep === "merge" && postCount) {
        // 찢어진 그림 없이 그러데이션·투명만 고칠 때
        return `${postCount.done.toLocaleString()} / ${postCount.total.toLocaleString()}곳`;
      }
      if (postStep === "make" || postStep === "scan") return `0 / ${of(pages)}쪽`;
      return `${of(pages)} / ${of(pages)}쪽`;
    }
    if (running) {
      const next = runFiles.find((f) => !finished(f));
      return `0 / ${of(next?.pages ?? 0)}쪽`;
    }
    const merged = runFiles.reduce((s, f) => s + (f.fixed?.merged ?? 0), 0);
    const tornAll = runFiles.reduce((s, f) => s + (f.fixed ? f.fixed.merged + f.fixed.left : 0), 0);
    if (tornAll) return pics(merged, tornAll);
    const madePages = runFiles.reduce((s, f) => s + (f.outcome === "ok" ? f.pages ?? 0 : 0), 0);
    return `${madePages.toLocaleString()} / ${of(totalPages)}쪽`;
  })();
  // 숫자 칸 폭을 미리 잡아 둘 가장 긴 글 — 숫자가 자라며 막대가 움찔거리지 않게
  const maxPages = Math.max(totalPages, printing?.pages ?? 0, ...runFiles.map((f) => f.pages ?? 0));
  const pageReserve = `${maxPages.toLocaleString()} / ${maxPages.toLocaleString()}쪽`;
  const maxPics = Math.max(
    runFiles.reduce((s, f) => s + (f.fixed ? f.fixed.merged + f.fixed.left : 0), 0),
    ...runFiles.map((f) => Math.max(f.torn?.total ?? 0, f.stitch?.step === "merge" ? f.stitch.total : 0))
  );
  const postReserve = maxPics
    ? [pageReserve, `그림 ${maxPics} / ${maxPics}개`].sort((a, b) => b.length - a.length)[0]
    : pageReserve;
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
          <div className="mb-0.5 text-[13px] font-semibold text-slate-400">한글 버전</div>
          {VERSION_CARDS.map((card) => {
            const v = versionOf(card.id);
            const installed = !!v?.installed;
            const on = options.version === card.id;
            const tip = installed
              ? [v?.exe, card.tip].filter(Boolean).join("\n")
              : versions === null
                ? "설치된 한글을 확인하는 중"
                : "이 PC에 설치되어 있지 않습니다";
            return (
              <button
                key={card.id}
                onClick={() => setOptions((o) => ({ ...o, version: card.id }))}
                disabled={busy || !installed}
                title={tip}
                className={`${cardClass(on && installed)} h-11 px-3 flex items-center gap-2 text-left no-drag disabled:opacity-45 disabled:cursor-not-allowed`}
              >
                <span className="text-base truncate">{card.label}</span>
                {card.desc && <span className="ml-auto shrink-0 text-[13px] opacity-70">{card.desc}</span>}
              </button>
            );
          })}

          {/* 변환 범위 — 한글 인쇄의 '문서 전체' / '일부분'. '현재 쪽'은 문서를 열어 둔 채 인쇄하는 게 아니라 없음.
              체크 상자 카드 둘 중 하나만 켜짐(SCOPE_CARDS) */}
          <div className="mt-2 mb-0.5 text-[13px] font-semibold text-slate-400">변환 범위</div>
          {SCOPE_CARDS.map((card) => {
            const checked = options.scope === card.id;
            return (
              <button
                key={card.id}
                role="checkbox"
                aria-checked={checked}
                onClick={() =>
                  setOptions((o) => ({ ...o, scope: card.id === "range" && o.scope === "range" ? "all" : card.id }))
                }
                disabled={busy}
                title={card.tip}
                className={`${cardClass(checked)} h-11 px-3 flex items-center gap-2.5 text-left no-drag disabled:opacity-50`}
              >
                <span
                  className={`w-5 h-5 shrink-0 rounded-md border-2 flex items-center justify-center ${
                    checked ? "bg-rose-400 border-rose-400" : "border-ink/25"
                  }`}
                >
                  {checked && <Check className="w-4 h-4 text-slate-900" strokeWidth={3} />}
                </span>
                <span className="text-base truncate">{card.label}</span>
                <span className="ml-auto shrink-0 text-[13px] opacity-70">{card.desc}</span>
              </button>
            );
          })}
          {options.scope === "range" && (
            <div className="bg-fill border border-line-strong p-3 rounded-xl flex items-center gap-2">
              {(["from", "to"] as const).map((key, i) => (
                <React.Fragment key={key}>
                  {i > 0 && <span className="text-slate-400 font-semibold">~</span>}
                  <input
                    value={options[key]}
                    onChange={(e) => {
                      const value = digits(e.target.value);
                      setOptions((o) => ({ ...o, [key]: value }));
                    }}
                    inputMode="numeric"
                    placeholder={key === "from" ? "시작 쪽" : "끝 쪽"}
                    disabled={busy}
                    title={key === "from" ? "변환할 첫 쪽번호" : "변환할 마지막 쪽번호 — 비우면 앞 칸의 쪽만"}
                    // 잘못된 입력은 테두리만 붉게 — 이유는 시작 버튼에 나온다
                    className={`min-w-0 flex-1 bg-shade/40 border rounded-lg py-1.5 px-2 text-base text-center tabular-nums text-rose-300 placeholder:text-ink/30 focus:outline-none disabled:opacity-50 no-drag ${
                      (options.from || options.to) && rangeWhy
                        ? "border-red-400/70 focus:border-red-400"
                        : "border-line-strong focus:border-rose-400"
                    }`}
                  />
                </React.Fragment>
              ))}
            </div>
          )}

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
                  const off = ok && no2007(f);
                  return (
                    <div
                      key={f.id}
                      title={off ? "한글 2007은 HWPX를 열 수 없습니다 — 2010 · 2022를 고르면 변환됩니다" : f.note || f.message || f.out || f.path}
                      className={`group flex items-center gap-1.5 h-7 px-1.5 rounded-md text-sm no-drag ${
                        f.checked && ok && !off ? "text-slate-200" : "text-slate-500"
                      } ${f.outcome === "fail" ? "bg-red-500/10" : "hover:bg-ink/[0.04]"}`}
                    >
                      <input
                        type="checkbox"
                        checked={f.checked && ok && !off}
                        disabled={!ok || off || busy}
                        onChange={() => toggle(f.id)}
                        className="accent-rose-500 shrink-0"
                      />
                      <span className="truncate">{f.name}</span>
                      {!ok && (
                        <span className={`${CHIP_BASE} bg-red-500/30 ring-red-400/40`}>
                          {STATUS_BADGE[f.status as Exclude<ScanFile["status"], "ok">]}
                        </span>
                      )}
                      {off && <span className={`${CHIP_BASE} bg-amber-400/20 ring-amber-400/30`}>2007 불가</span>}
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
                        {(f.stage === "pdf" || f.stage === "stitch") && (
                          <span className={`text-[13px] ${f.id === post?.id ? "text-sky-300" : "text-slate-500"}`}>
                            {f.id !== post?.id
                              ? "PDF 대기"
                              : f.stage === "stitch" && f.stitch
                                ? LIST_STEP[f.stitch.step]
                                : "PDF 만드는 중"}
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
                disabled={busy || selected.length === 0 || !!blocked || versions === null || !!rangeWhy}
                title={
                  blocked ||
                  (selected.length === 0
                    ? held
                      ? "한글 2007은 HWPX를 열 수 없습니다 — 2010 · 2022를 고르세요"
                      : "변환할 파일을 체크하세요"
                    : rangeWhy
                      ? `옵션의 변환 범위: ${rangeWhy}`
                      : undefined)
                }
                className="shrink-0 mt-2 w-full bg-amber-500 hover:bg-amber-400 disabled:bg-fill-strong disabled:text-slate-500 disabled:shadow-none text-slate-900 font-bold py-2.5 rounded-xl shadow-lg shadow-amber-900/30 transition-all active:scale-95 no-drag"
              >
                {selected.length === 0
                  ? held
                    ? "한글 2007은 HWPX를 변환할 수 없습니다"
                    : "변환할 파일을 체크하세요"
                  : rangeWhy
                    ? rangeWhy
                    : status === "done"
                      ? "다시 변환"
                      : range
                        ? `PDF 변환 시작 (쪽번호 ${range.text})`
                        : "PDF 변환 시작"}
              </button>
            </>
          )}
        </section>

        {/* ----- 진행 및 결과 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <Terminal className="w-[18px] h-[18px] text-rose-400" /> 진행 및 결과
            {status === "converting" && (
              <button
                onClick={cancelConvert}
                disabled={cancelling}
                title="변환 취소 — 인쇄 중인 문서는 마무리하고 멈춤"
                className="ml-auto shrink-0 flex items-center gap-1 px-3 py-1 rounded-lg bg-red-500 hover:bg-red-400 text-white text-[13px] font-bold tracking-normal shadow-md shadow-red-900/30 disabled:opacity-50 disabled:cursor-not-allowed transition-colors no-drag"
              >
                <CircleStop className="w-4 h-4" /> {cancelling ? "취소하는 중…" : "변환 취소"}
              </button>
            )}
            <ResetButton
              onClick={resetResult}
              disabled={busy}
              title="결과 초기화"
              className={status === "converting" ? "" : "ml-auto"}
            />
          </h3>

          <div className="shrink-0 mb-2 flex items-center justify-center min-h-[40px]">
            {runFiles.length > 0 ? (
              <div className="w-full flex items-center gap-5 pl-1">
                {/* 전체 — 모든 PDF가 생겨야 100%. 안쪽 위 %, 아래 끝난 문서 / 문서 수 */}
                <RunRing
                  pct={pct}
                  done={progress.done}
                  total={progress.total}
                  ring="stroke-rose-400"
                  text="text-rose-300"
                  title="전체 진행 — 끝난 문서 / 문서 수"
                />
                <div className="shrink-0 self-stretch w-px bg-line-strong" />
                <Lanes>
                  {/* 인쇄 — 예전 한글 '인쇄 중' 창처럼 쪽 단위. 숫자는 처음부터 끝까지 늘 보인다 */}
                  {running && cancelling ? (
                    <Lane color="bg-amber-400" pct={null} name="취소하는 중… (인쇄 중인 문서는 마무리)" right={printRight} reserve={pageReserve} />
                  ) : running && printing ? (
                    <Lane color="bg-amber-400" pct={printing.pages ? printPct : null} name={printing.name} right={printRight} reserve={pageReserve} />
                  ) : allPrinted || !running ? (
                    <Lane
                      color="bg-amber-400"
                      pct={allPrinted ? 100 : totalPages ? Math.floor((printedPages / totalPages) * 100) : 0}
                      idle
                      name={allPrinted ? "모든 문서 인쇄 끝" : "인쇄 멈춤"}
                      right={printRight}
                      reserve={pageReserve}
                    />
                  ) : (
                    <Lane color="bg-amber-400" pct={null} name="문서를 여는 중…" right={printRight} reserve={pageReserve} />
                  )}
                  {/* PDF 만들기 · 찢어진 그림 — 인쇄가 끝난 문서(인쇄와 동시에 다른 문서에서 돌아감).
                      단계 점은 처음부터 보이고, 오른쪽엔 단계의 숫자(찾기 n/N쪽, 합치기 그림 n/N장) */}
                  <Lane
                    color="bg-sky-400"
                    pct={
                      running && post
                        ? postCount
                          ? Math.min(100, Math.floor((postCount.done / postCount.total) * 100))
                          : null
                        : allFinished
                          ? 100
                          : 0
                    }
                    idle={!(running && post)}
                    name={
                      running && post
                        ? `${post.name}${postQueue.length > 1 ? ` (+대기 ${postQueue.length - 1})` : ""}`
                        : allFinished
                          ? "모든 PDF 만들기 끝"
                          : running
                            ? "인쇄가 끝난 문서를 기다리는 중"
                            : "PDF 만들기 멈춤"
                    }
                    right={postRight}
                    reserve={postReserve}
                    below={
                      <StepDots
                        steps={POST_STEPS}
                        at={running && postStep ? stepIndex(postStep) : allFinished ? POST_STEPS.length : -1}
                        activeText="text-sky-300"
                        activeDot="bg-sky-400"
                        title={running && postStep ? POST_STEPS[stepIndex(postStep)].doing : undefined}
                      />
                    }
                  />
                </Lanes>
              </div>
            ) : (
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
                onClick={() => openFolder(outputDir)}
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
