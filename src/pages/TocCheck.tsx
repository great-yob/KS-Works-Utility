import React, { useRef, useState, DragEvent } from "react";
import {
  ListChecks,
  UploadCloud,
  Terminal,
  X,
  AlertCircle,
  AlertTriangle,
  CheckCircle,
  Check,
  ChevronDown,
  ChevronUp,
} from "lucide-react";
import { CancelButton, StartButton } from "../components/ActionButtons";
import ResetButton from "../components/ResetButton";
import { FileIcon } from "../components/AppIcons";
import { Lane, Lanes, StepChecks } from "../components/RunProgress";
import { useReportBusy } from "../widget/useWidget";
import { readNdjson } from "../api";
import { type Bit, type Finding, isLoud, isWhole, row, why } from "./tocTable";

/**
 * 목차 검토 — 인쇄 전 책자의 목차·표목차·그림목차를 본문 제목·캡션과 대조하고, 간지 목록과
 * 머리말·꼬리말·바탕쪽의 장 제목도 본다. HWP와 PDF를 **모두** 첨부해야 시작한다(사용자 결정 2026-12-23).
 *
 * 소유자 규칙: **의심 지점만**, 정오표(위치 · 오류 · 정정 · 사유)로 — 글은 짧게, 긴 설명은 화면에 쓰지 않는다.
 * 판정은 워커(toc_check.py)가 하고 이 화면은 보여 주기만 한다. 표의 칸 글은 tocTable.ts.
 * 규칙: docs/modules/toc-check.md
 */

type Slot = { path: string; name: string } | null;
type Kind = "hwp" | "pdf";
type Summary = { entries?: number; clean?: number; seconds?: number };
type Result = { summary: Summary; findings: Finding[]; requests: { want: Kind; reason: string }[]; notes: string[] };

/** 워커의 진행 단계 → 막대 아래 체크 상자 */
const STEPS = [
  { id: "pdf", dot: "PDF 읽기" },
  { id: "read", dot: "HWP 읽기" },
  { id: "pages", dot: "쪽 확인" },
  { id: "check", dot: "대조" },
];

const ORDER = { error: 0, check: 1, blocked: 2 } as const;
const SEV = {
  error: { band: "border-red-500", text: "text-red-300" },
  check: { band: "border-amber-400", text: "text-amber-300" },
  blocked: { band: "border-slate-500", text: "text-slate-300" },
} as const;

const extOf = (p: string) => (p.match(/\.[^.\\/]+$/)?.[0] || "").toLowerCase();
const kindOf = (p: string): Kind | null =>
  extOf(p) === ".pdf" ? "pdf" : extOf(p) === ".hwp" || extOf(p) === ".hwpx" ? "hwp" : null;
const baseName = (p: string) => p.split(/[\\/]/).pop() || p;

/** 사용자 영역(기호 글꼴) 문자 — 화면에서는 보이지 않으니 코드로 보여 준다. */
const isPua = (c: string) => {
  const n = c.codePointAt(0) || 0;
  return n >= 0xe000 && n <= 0xf8ff;
};

function Chars({ text, marked }: { text: string; marked?: boolean }) {
  const out: React.ReactNode[] = [];
  let plain = "";
  const flush = () => {
    if (plain) out.push(plain);
    plain = "";
  };
  Array.from(text).forEach((c, i) => {
    if (isPua(c)) {
      flush();
      out.push(
        <span
          key={i}
          className="mx-0.5 px-1 rounded bg-mod-400/25 ring-1 ring-mod-400/40 text-[13px] font-mono text-ink"
          title="기호 글꼴 문자 — 인쇄 모양은 글꼴에 따라 다름"
        >
          U+{(c.codePointAt(0) || 0).toString(16).toUpperCase().padStart(4, "0")}
        </span>
      );
    } else if (marked && c === " ") {
      plain += "␣";
    } else {
      plain += c;
    }
  });
  flush();
  return <>{out}</>;
}

/** 오류 · 정정 칸. 다른 글자만 칠한다(오류 = 붉은색, 정정 = 초록색), 글자가 빠진 자리는 막대. */
function Cell({ bits, tag, side }: { bits: Bit[]; tag: string; side: "wrong" | "right" }) {
  if (!bits.length) return <span className="text-slate-600">—</span>;
  const mark = side === "wrong" ? "bg-red-500/35" : "bg-emerald-500/35";
  const gap = side === "wrong" ? "bg-red-400" : "bg-emerald-400";
  return (
    <>
      {tag && <span className="mr-1.5 text-[13px] text-slate-500">{tag}</span>}
      {bits.map((b, i) =>
        b.gap ? (
          <span key={i} className={`inline-block w-[2px] h-[1.05em] align-[-0.15em] mx-[1px] ${gap}`} title="이 자리에 글자가 없음" />
        ) : b.mark ? (
          <mark key={i} className={`rounded px-[1px] text-ink font-semibold ${mark}`}>
            <Chars text={b.t} marked />
          </mark>
        ) : (
          <span key={i} className={b.dim ? "text-slate-500" : ""}>
            <Chars text={b.t} />
          </span>
        )
      )}
    </>
  );
}

/** 위치 칸 — 한글 쪽과 PDF 쪽을 한 줄씩(사용자 결정 2026-12-23). */
function Where({ at, from }: { at: string[]; from: string }) {
  if (!at.length) return <span className="text-slate-600">—</span>;
  return (
    <>
      {at.map((t, i) => (
        <span key={i} className="block whitespace-nowrap">
          {i === 0 && from && <span className="mr-1 text-slate-500">{from}</span>}
          {t}
        </span>
      ))}
    </>
  );
}

/** 정오표 한 줄. 누르면 자르지 않은 글과 같은 경우의 나머지 줄이 펴진다. 워커의 설명(reason)은 사유 칸의 툴팁으로만. */
function TableRow({ f }: { f: Finding }) {
  const [open, setOpen] = useState(false);
  const s = SEV[f.sev];
  const more = f.more || [];
  const r = row(f, f, open);
  const td = "py-2 px-2 align-top break-words";
  // 누를 일이 있는 줄만 눌린다: 같은 경우가 더 있거나, 잘린 글이 있을 때
  const cut = JSON.stringify(row(f, f, false)) !== JSON.stringify(row(f, f, true));
  const can = more.length > 0 || cut;
  return (
    <tbody className={`border-b border-line ${open ? "bg-ink/[0.04]" : ""}`}>
      <tr onClick={can ? () => setOpen((v) => !v) : undefined} className={can ? "cursor-pointer hover:bg-ink/[0.04] no-drag" : ""} data-sev={f.sev}>
        <td className={`${td} border-l-[3px] ${s.band} text-[13px] leading-6 text-slate-300 tabular-nums`}>
          <Where at={r.place} from={r.from} />
        </td>
        <td className={`${td} leading-6 text-ink`}>
          <Cell bits={r.wrong} tag={r.wrongTag} side="wrong" />
        </td>
        <td className={`${td} leading-6 text-ink`}>
          <Cell bits={r.right} tag={r.rightTag} side="right" />
        </td>
        <td className={`${td} text-[13px] leading-6 font-semibold ${s.text}`} title={f.reason}>
          {why(f.title)}
          {more.length > 0 && (
            <span className="flex items-center gap-0.5 font-medium text-slate-400">
              외 {more.length}곳 {open ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            </span>
          )}
        </td>
      </tr>
      {open &&
        more.map((m, i) => {
          const x = row(f, m, true);
          return (
            <tr key={i} className="border-t border-line/60">
              <td className={`${td} border-l-[3px] ${s.band} text-[13px] leading-6 text-slate-300 tabular-nums`}>
                <Where at={x.place} from={x.from} />
              </td>
              <td className={`${td} leading-6 text-ink`}>
                <Cell bits={x.wrong} tag={x.wrongTag} side="wrong" />
              </td>
              <td className={`${td} leading-6 text-ink`} colSpan={2}>
                <Cell bits={x.right} tag={x.rightTag} side="right" />
              </td>
            </tr>
          );
        })}
    </tbody>
  );
}

export default function TocCheck() {
  const [hwp, setHwp] = useState<Slot>(null);
  const [pdf, setPdf] = useState<Slot>(null);
  const [pair, setPair] = useState<{ kind: Kind; path: string } | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [running, setRunning] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [stage, setStage] = useState<{ id: string; text: string; pct: number | null } | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [fileError, setFileError] = useState("");
  const [cancelled, setCancelled] = useState(false);
  const [filter, setFilter] = useState<"all" | Finding["sev"]>("all");
  const [showNotes, setShowNotes] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const pairAsk = useRef(0);

  useReportBusy(running);

  const resetResult = () => {
    setResult(null);
    setError("");
    setStage(null);
    setCancelled(false);
    setFilter("all");
    setShowNotes(false);
  };

  /** 파일이 바뀌면 지난 결과를 지운다 — 다른 파일의 결과(특히 '의심 지점 없음')가 새 파일 옆에 남지 않게. */
  const setSlots = (nh: Slot, np: Slot) => {
    if (nh?.path !== hwp?.path || np?.path !== pdf?.path) resetResult();
    setHwp(nh);
    setPdf(np);
    setFileError("");
    setPair(null);
    pairAsk.current++;
  };

  const pathOf = (file: File): string =>
    (window as any).electronAPI ? (window as any).electronAPI.getPathForFile(file) : (file as any).path;

  /** 첨부: 확장자로 칸을 고른다. 한쪽만 있으면 같은 폴더의 같은 이름 짝(HWP↔PDF)을 찾아 권한다. */
  const attach = async (paths: string[]) => {
    const hs = paths.filter((p) => kindOf(p) === "hwp");
    const ps = paths.filter((p) => kindOf(p) === "pdf");
    if (!hs.length && !ps.length) {
      if (paths.length) setFileError("HWP · HWPX · PDF 파일만 첨부할 수 있습니다");
      return;
    }
    if (hs.length > 1 || ps.length > 1) {
      setFileError("한 권의 HWP와 PDF를 하나씩만 첨부해주세요");
      return;
    }
    const nh: Slot = hs[0] ? { path: hs[0], name: baseName(hs[0]) } : hwp;
    const np: Slot = ps[0] ? { path: ps[0], name: baseName(ps[0]) } : pdf;
    setSlots(nh, np);
    const only = nh && !np ? nh : np && !nh ? np : null;
    if (!only) return;
    const ask = pairAsk.current;
    try {
      const r = await fetch("/api/toc-check/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: only.path }),
      });
      const d = await r.json();
      if (d.pair && ask === pairAsk.current) setPair({ kind: kindOf(d.pair) as Kind, path: d.pair });
    } catch {
      // 짝 찾기는 권유일 뿐 — 실패해도 그만
    }
  };

  const isFileDrag = (e: DragEvent) => Array.from(e.dataTransfer.types || []).includes("Files");
  const onDragOver = (e: DragEvent) => {
    if (!isFileDrag(e) || running) return;
    e.preventDefault();
    if (!dragActive) setDragActive(true);
  };
  const onDrop = (e: DragEvent) => {
    setDragActive(false);
    if (!isFileDrag(e) || running) return;
    e.preventDefault();
    attach(Array.from(e.dataTransfer.files).map(pathOf).filter(Boolean));
  };
  const onPick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const paths = Array.from(e.target.files || []).map(pathOf).filter(Boolean);
    e.target.value = "";
    attach(paths);
  };

  const start = async () => {
    if (!hwp || !pdf) return;
    resetResult();
    setRunning(true);
    setCancelling(false);
    try {
      const response = await fetch("/api/toc-check/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hwp: hwp.path, pdf: pdf.path }),
      });
      if (!response.ok || !response.body) {
        const d = await response.json().catch(() => ({}));
        throw new Error(d.error || "검토를 시작하지 못했습니다.");
      }
      await readNdjson(response, (d) => {
        if (d.event === "progress") setStage({ id: d.stage, text: d.text, pct: typeof d.pct === "number" ? d.pct : null });
        else if (d.event === "result") setResult({ summary: d.summary, findings: d.findings || [], requests: d.requests || [], notes: d.notes || [] });
        else if (d.event === "error") setError(d.error || "검토 중 오류가 났습니다.");
        else if (d.event === "complete" && d.cancelled) setCancelled(true);
      });
    } catch (e: any) {
      setError(e?.message || "서버 통신 중 오류가 났습니다.");
    } finally {
      setRunning(false);
      setCancelling(false);
    }
  };

  const cancel = async () => {
    setCancelling(true);
    try {
      await fetch("/api/toc-check/cancel", { method: "POST" });
    } catch {
      // 다음 complete 이벤트가 정리한다
    }
  };

  // 정오표: 오류 → 확인 → 검토 불가 순서. 자리가 없는 줄(목차를 찾지 못함 …)은 표 위 한 줄로.
  const all = result?.findings || [];
  const rows = all.filter((f) => !isWhole(f)).sort((a, b) => ORDER[a.sev] - ORDER[b.sev]);
  const count = (s: Finding["sev"]) => rows.filter((f) => f.sev === s).length;
  const shown = filter === "all" ? rows : rows.filter((f) => f.sev === filter);
  const notes = result?.notes || [];
  const loud = notes.filter(isLoud);
  const banners = [
    ...all.filter(isWhole).map((f) => ({ text: `${f.title} — 직접 확인해 주세요`, title: f.reason })),
    ...loud.map((n) => ({ text: n.replace(/^.* — /, ""), title: n })),
    // 다른 형식 요청은 둘 다 첨부했으니 드물다 — 위 줄이 같은 말을 하면 뺀다
    ...(loud.length ? [] : result?.requests || []).map((r) => ({ text: r.reason, title: "" })),
  ];
  const quiet = notes.filter((n) => !isLoud(n));
  const stepAt = running ? STEPS.findIndex((s) => s.id === stage?.id) : result ? STEPS.length : -1;
  const ready = !!hwp && !!pdf;
  const { entries = 0, clean, seconds } = result?.summary || {};

  const slot = (kind: Kind) => {
    const v = kind === "hwp" ? hwp : pdf;
    const name = kind === "hwp" ? "HWP" : "PDF";
    const suggest = !v && pair?.kind === kind ? pair.path : "";
    return (
      <div className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 min-h-0 min-w-0 overflow-hidden ${v ? "bg-fill" : "border border-dashed border-line-strong"}`}>
        <span className={`shrink-0 w-9 text-[13px] font-bold ${v ? (kind === "hwp" ? "text-blue-400" : "text-red-400") : "text-slate-500"}`}>{name}</span>
        {v ? (
          <>
            <span className="min-w-0 flex-1 line-clamp-3 break-all text-sm leading-5 text-ink" title={v.path}>
              {v.name}
            </span>
            <button
              onClick={() => (kind === "hwp" ? setSlots(null, pdf) : setSlots(hwp, null))}
              disabled={running}
              className="shrink-0 p-1 -mr-1 rounded hover:bg-red-500/20 hover:text-red-300 text-slate-400 disabled:opacity-30 no-drag"
              title="빼기"
            >
              <X className="w-4 h-4" />
            </button>
          </>
        ) : suggest ? (
          <button
            onClick={() => attach([suggest])}
            disabled={running}
            title={suggest}
            className="ml-auto shrink-0 px-2.5 py-0.5 rounded-md bg-sky-500 hover:bg-sky-400 text-white text-[13px] font-semibold no-drag disabled:opacity-50"
          >
            같은 이름의 {name} 첨부
          </button>
        ) : (
          <span className="text-[13px] text-slate-500">첨부 전</span>
        )}
      </div>
    );
  };

  /** 드롭 영역의 문서 아이콘 — 첨부하면 제 색과 ✓. */
  const bigIcon = (kind: Kind) => {
    const on = !!(kind === "hwp" ? hwp : pdf);
    return (
      <span className="relative">
        <FileIcon kind={kind} className={`w-14 h-14 transition-opacity ${on || (!hwp && !pdf) ? "" : "opacity-35"}`} />
        {on && (
          <span className="absolute -right-0.5 -bottom-0.5 w-5 h-5 rounded-full bg-emerald-500 flex items-center justify-center">
            <Check className="w-3.5 h-3.5 text-white" strokeWidth={3.5} />
          </span>
        )}
      </span>
    );
  };

  const pill = (id: "all" | Finding["sev"], text: string, on: string, off: string) => (
    <button
      key={id}
      onClick={() => setFilter(id)}
      className={`px-2.5 py-0.5 rounded-full text-[13px] font-semibold ring-1 transition-colors no-drag ${filter === id ? on : off}`}
    >
      {text}
    </button>
  );

  return (
    <div className="grid grid-cols-[264px_minmax(0,1fr)] gap-4 flex-1 min-h-0 relative z-10">
      {/* ===== 왼쪽: 검토 방식 / 파일 첨부 ===== */}
      <div className="grid grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] gap-4 min-h-0 min-w-0">
        <section className="bg-well border border-line rounded-2xl p-4">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-3 flex items-center gap-2">
            <ListChecks className="w-[18px] h-[18px] text-mod-400" /> 검토 방식
          </h3>
          <div className="rounded-xl border px-3 py-2.5 bg-mod-500/20 border-mod-400/30 text-mod-300 shadow-md shadow-mod-500/15">
            <span className="block text-base font-semibold">HWP + PDF</span>
            <span className="text-[13px] opacity-75">글자는 HWP로, 쪽번호는 PDF로</span>
          </div>
          <div className="mt-2 flex items-start gap-2 rounded-xl bg-amber-400/10 border border-amber-400/30 px-3 py-2 text-[13px] leading-5 text-amber-100">
            <AlertTriangle className="w-4 h-4 mt-[2px] shrink-0 text-amber-400" />
            <span>
              1. 의심지점 확인용도로 쓰세요
              <br />
              2. 100% 정확할 수 없습니다
            </span>
          </div>
        </section>

        <section
          onDragOver={onDragOver}
          onDragLeave={() => setDragActive(false)}
          onDrop={onDrop}
          className={`bg-panel border rounded-2xl p-4 flex flex-col min-h-0 transition-colors ${
            dragActive ? "border-mod-400/60 bg-mod-500/[0.06]" : "border-line"
          }`}
        >
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-3 flex items-center gap-2 shrink-0">
            <UploadCloud className="w-[18px] h-[18px] text-mod-400" /> 파일 첨부
            <ResetButton
              onClick={() => setSlots(null, null)}
              disabled={running}
              title="파일 초기화"
            />
          </h3>
          <input type="file" ref={input} onChange={onPick} accept=".hwp,.hwpx,.pdf" multiple className="hidden" />
          <div
            onClick={() => !running && input.current?.click()}
            className={`shrink-0 h-[164px] border-2 border-dashed rounded-xl flex flex-col items-center justify-center gap-3 px-4 text-center transition-all no-drag ${
              running ? "opacity-60" : "cursor-pointer"
            } ${dragActive ? "border-mod-400 bg-mod-500/10" : "border-line-strong hover:border-ink/20 hover:bg-ink/[0.03]"}`}
          >
            <span className="flex items-center gap-4">
              {bigIcon("hwp")}
              {bigIcon("pdf")}
            </span>
            <p className="text-ink text-sm font-medium leading-6 break-keep">
              인쇄 전 최종 hwp/pdf 파일을 <br />
              모두 첨부해주세요
            </p>
          </div>
          {fileError && <p className="mt-2 shrink-0 text-[13px] text-red-300 break-keep">{fileError}</p>}
          <div className="mt-2 flex-1 min-h-0 grid grid-rows-2 gap-2">
            {slot("hwp")}
            {slot("pdf")}
          </div>
          <StartButton
            onClick={start}
            disabled={running || !ready}
            className="mt-2"
          >
            {running ? "검토하는 중…" : ready ? (result ? "다시 검토" : "검토 시작") : hwp ? "PDF도 첨부해주세요" : pdf ? "HWP도 첨부해주세요" : "검토 시작"}
          </StartButton>
        </section>
      </div>

      {/* ===== 오른쪽: 진행 및 결과 ===== */}
      <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0 min-w-0">
        <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
          <Terminal className="w-[18px] h-[18px] text-mod-400" /> 진행 및 결과
          {running && (
            <CancelButton
              onClick={cancel}
              cancelling={cancelling}
            >
              검토 취소
            </CancelButton>
          )}
          <ResetButton onClick={resetResult} disabled={running} title="결과 초기화" className={running ? "" : "ml-auto"} />
        </h3>

        {/* 진행 */}
        <div className="shrink-0 mb-3">
          <Lanes>
            <Lane
              color="bg-mod-400"
              pct={running ? stage?.pct ?? null : result ? 100 : 0}
              idle={!running}
              name={running ? stage?.text || "준비 중…" : result ? "검토 끝" : cancelled ? "검토를 취소했습니다" : ready ? "검토를 시작할 수 있습니다" : "파일을 첨부해주세요"}
              right={running && stage?.pct != null ? `${stage.pct}%` : result && seconds != null ? `${Math.round(seconds)}초` : ""}
              reserve="100%"
              below={
                <StepChecks
                  steps={STEPS}
                  at={stepAt}
                  activeText="text-mod-300"
                  activeBorder="border-mod-400"
                  doneBox="bg-mod-500 border-mod-500"
                />
              }
            />
          </Lanes>
        </div>

        {error && (
          <div className="shrink-0 mb-2 flex items-start gap-2 rounded-lg bg-red-500/15 border-l-[3px] border-red-500 px-3 py-2 text-sm text-red-100">
            <AlertCircle className="w-4 h-4 mt-[3px] shrink-0 text-red-400" />
            <span className="whitespace-pre-wrap break-words">{error}</span>
          </div>
        )}
        {banners.map((b, i) => (
          <div key={i} title={b.title} className="shrink-0 mb-2 flex items-start gap-2 rounded-lg bg-amber-400/10 border-l-[3px] border-amber-400 px-3 py-1.5 text-sm text-amber-100">
            <AlertTriangle className="w-4 h-4 mt-[3px] shrink-0 text-amber-400" />
            <span className="break-words">{b.text}</span>
          </div>
        ))}

        {/* 정오표 */}
        <div className="flex-1 min-h-0 flex flex-col bg-shade/30 border border-line rounded-xl overflow-hidden">
          {result && (rows.length > 0 || quiet.length > 0) && (
            <div className="shrink-0 px-3 py-1.5 border-b border-line bg-ink/[0.02]">
              <div className="flex items-center gap-2">
                {rows.length > 0 && pill("all", `전체 ${rows.length}`, "bg-ink/20 text-ink ring-ink/20", "bg-fill text-slate-300 ring-transparent hover:bg-fill-strong")}
                {count("error") > 0 &&
                  pill("error", `오류 ${count("error")}`, "bg-red-500 text-white ring-red-400", "bg-red-500/20 text-red-200 ring-red-400/50 hover:bg-red-500/30")}
                {count("check") > 0 &&
                  pill("check", `확인 ${count("check")}`, "bg-amber-400 text-slate-900 ring-amber-300", "bg-amber-400/15 text-amber-200 ring-amber-400/40 hover:bg-amber-400/25")}
                {count("blocked") > 0 &&
                  pill("blocked", `검토 불가 ${count("blocked")}`, "bg-ink/20 text-ink ring-ink/30", "bg-ink/[0.06] text-slate-200 ring-ink/15 hover:bg-ink/10")}
                <span className="ml-auto text-[13px] text-slate-500 tabular-nums">
                  {entries > 0 && typeof clean === "number" && `${entries}개 항목 중 ${clean}개 이상 없음`}
                </span>
                {quiet.length > 0 && (
                  <button
                    onClick={() => setShowNotes((v) => !v)}
                    className="flex items-center gap-0.5 text-[13px] text-slate-400 hover:text-slate-200 no-drag"
                  >
                    참고 {quiet.length} {showNotes ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                  </button>
                )}
              </div>
              {showNotes && (
                <ul className="mt-1.5 mb-0.5 space-y-0.5 text-[13px] text-slate-400">
                  {quiet.map((n, i) => (
                    <li key={i}>· {n}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          <div className="flex-1 min-h-0 overflow-auto terminal-scroll">
            {shown.length ? (
              <table className="w-full table-fixed border-collapse text-sm">
                <colgroup>
                  <col className="w-[122px]" />
                  <col />
                  <col />
                  <col className="w-[118px]" />
                </colgroup>
                <thead className="sticky top-0 z-10 bg-panel text-[13px] text-slate-400 text-left">
                  <tr className="border-b border-line">
                    <th className="px-2 py-1.5 pl-[11px] font-semibold">위치</th>
                    <th className="px-2 py-1.5 font-semibold">
                      오류 <span className="font-normal text-slate-500">(목차)</span>
                    </th>
                    <th className="px-2 py-1.5 font-semibold">
                      정정 <span className="font-normal text-slate-500">(본문)</span>
                    </th>
                    <th className="px-2 py-1.5 font-semibold">사유</th>
                  </tr>
                </thead>
                {shown.map((f, i) => (
                  <React.Fragment key={`${filter}-${i}`}>
                    <TableRow f={f} />
                  </React.Fragment>
                ))}
              </table>
            ) : (
              <div className="min-h-full flex items-center justify-center text-sm text-slate-500 px-4 py-6 text-center">
                {result && !all.length ? (
                  <span className="flex flex-col items-center gap-2 text-emerald-400 text-base font-bold">
                    <CheckCircle className="w-9 h-9" /> 의심 지점 없음
                  </span>
                ) : result ? (
                  "표시할 항목이 없습니다"
                ) : (
                  "의심 지점이 정오표로 표시됩니다"
                )}
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
