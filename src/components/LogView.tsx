import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { AlertCircle, AlertTriangle, ListFilter } from "lucide-react";

/**
 * 모든 유틸리티가 함께 쓰는 로그 창.
 *
 *  - 오류·실패(fail)는 붉은 바탕 + 굵은 왼쪽 띠 + 아이콘, 주의(warn)는 노란 띠로 한눈에 띄게 하고,
 *    위쪽 막대의 '오류 N' / '주의 N' 배지를 누르면 문제 줄만 남겨 바로 찾아볼 수 있다.
 *  - detail 줄(그림마다의 성공 줄 등)은 기본으로 접어 두고 '자세히'로 펼친다 — 로그가 수백 줄로
 *    길어져 정작 중요한 줄이 묻히지 않게.
 *  - 새 줄이 오면 맨 아래를 보고 있던 경우에만 따라 내려간다(위로 올려 읽는 중이면 그대로).
 */

export type LogTone = "info" | "success" | "warn" | "fail" | "rotate" | "size" | "layout";

export type LogEntry = {
  tag: string;
  text: string;
  tone: LogTone;
  /** 줄 앞의 알약 모양 표시(쪽 번호 등) */
  chip?: string;
  /** 칩 위에 마우스를 올렸을 때 보일 설명 */
  chipTitle?: string;
  /** 칩 색을 줄 색과 다르게 할 때(예: 쪽을 못 매기는 쓰임새는 하늘색) */
  chipTone?: LogTone;
  /** '자세히'를 켰을 때만 보이는 줄 */
  detail?: boolean;
};

export const log = (tag: string, text: string, tone: LogTone = "info", extra: Partial<LogEntry> = {}): LogEntry => ({
  tag,
  text,
  tone,
  ...extra,
});

/** "[태그] 내용" 형식의 문자열 로그를 줄로 바꾼다(서버가 문자열로 주는 로그용). */
export function fromText(line: string, toneOf: (tag: string) => LogTone = () => "info"): LogEntry {
  const m = /^\[([^\]]+)\]\s*(.*)$/s.exec(line);
  return m ? log(m[1], m[2], toneOf(m[1])) : log("", line);
}

export type Accent = "teal" | "emerald" | "indigo" | "blue" | "amber" | "rose";

const SUCCESS: Record<Accent, { tag: string; chip: string }> = {
  teal: { tag: "text-teal-300", chip: "bg-teal-400/20 ring-teal-400/30" },
  emerald: { tag: "text-emerald-300", chip: "bg-emerald-400/20 ring-emerald-400/30" },
  indigo: { tag: "text-indigo-300", chip: "bg-indigo-400/20 ring-indigo-400/30" },
  blue: { tag: "text-blue-300", chip: "bg-blue-400/20 ring-blue-400/30" },
  amber: { tag: "text-amber-300", chip: "bg-amber-400/20 ring-amber-400/30" },
  rose: { tag: "text-rose-300", chip: "bg-rose-400/20 ring-rose-400/30" },
};

const STYLES: Record<Exclude<LogTone, "success">, { row: string; tag: string; chip: string }> = {
  info: { row: "text-slate-200", tag: "text-slate-400", chip: "bg-fill-strong ring-ink/15" },
  size: { row: "text-slate-200", tag: "text-amber-300", chip: "bg-amber-400/20 ring-amber-400/30" },
  rotate: { row: "text-slate-200", tag: "text-violet-300", chip: "bg-violet-400/20 ring-violet-400/30" },
  layout: { row: "text-slate-200", tag: "text-sky-300", chip: "bg-sky-400/20 ring-sky-400/30" },
  warn: {
    row: "text-amber-100 bg-amber-400/10 border-l-[3px] border-amber-400 rounded-r-md py-1 pr-2",
    tag: "text-amber-300 font-bold",
    chip: "bg-amber-400/25 ring-amber-400/40",
  },
  fail: {
    row: "text-red-100 bg-red-500/15 border-l-[3px] border-red-500 rounded-r-md py-1 pr-2",
    tag: "text-red-300 font-bold",
    chip: "bg-red-500/35 ring-red-400/50",
  },
};

const style = (tone: LogTone, accent: Accent) =>
  tone === "success" ? { row: "text-slate-200", ...SUCCESS[accent] } : STYLES[tone];

export const CHIP_BASE =
  "shrink-0 inline-block px-2 rounded-full ring-1 text-xs leading-[20px] tabular-nums text-ink whitespace-nowrap";

const isProblem = (e: LogEntry) => e.tone === "fail" || e.tone === "warn";

export default function LogView({
  entries,
  accent,
  placeholder = "로그가 여기에 표시됩니다…",
}: {
  entries: LogEntry[];
  accent: Accent;
  placeholder?: string;
}) {
  const [problemsOnly, setProblemsOnly] = useState(false);
  const [showDetail, setShowDetail] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);

  const fails = entries.filter((e) => e.tone === "fail").length;
  const warns = entries.filter((e) => e.tone === "warn").length;
  const details = entries.filter((e) => e.detail).length;
  const visible = entries.filter((e) => (problemsOnly ? isProblem(e) : showDetail || !e.detail || isProblem(e)));

  // 문제가 없어지면(결과 초기화 등) 필터도 푼다.
  useEffect(() => {
    if (problemsOnly && fails + warns === 0) setProblemsOnly(false);
  }, [fails, warns, problemsOnly]);

  // 맨 아래를 보고 있었다면 새 줄을 따라 내려간다.
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (box && atBottom.current) box.scrollTop = box.scrollHeight;
  }, [visible.length, problemsOnly, showDetail]);

  // 숨겨진 동안(다른 모듈을 보는 중 · 접힌 위젯 패널) 쌓인 줄도: 다시 보일 때(크기가 생길 때) 맨 아래로.
  useEffect(() => {
    const box = boxRef.current;
    if (!box || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (atBottom.current && box.clientHeight > 0) box.scrollTop = box.scrollHeight;
    });
    ro.observe(box);
    return () => ro.disconnect();
  }, []);

  const onScroll = () => {
    const box = boxRef.current;
    if (box) atBottom.current = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
  };

  const pill = (on: boolean) =>
    `flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[13px] font-semibold ring-1 transition-colors no-drag`;

  return (
    <div className="flex-1 min-h-0 flex flex-col bg-shade/30 border border-line rounded-xl overflow-hidden">
      {entries.length > 0 && (
        <div className="shrink-0 flex items-center gap-2 px-3 py-1.5 border-b border-line bg-ink/[0.02]">
          {fails > 0 && (
            <button
              onClick={() => setProblemsOnly((v) => !v)}
              title="오류·주의 줄만 보기"
              className={`${pill(problemsOnly)} ${
                problemsOnly ? "bg-red-500 text-white ring-red-400" : "bg-red-500/20 text-red-200 ring-red-400/50 hover:bg-red-500/30"
              }`}
            >
              <AlertCircle className="w-4 h-4" /> 오류 {fails}
            </button>
          )}
          {warns > 0 && (
            <button
              onClick={() => setProblemsOnly((v) => !v)}
              title="오류·주의 줄만 보기"
              className={`${pill(problemsOnly)} ${
                problemsOnly
                  ? "bg-amber-400 text-slate-900 ring-amber-300"
                  : "bg-amber-400/15 text-amber-200 ring-amber-400/40 hover:bg-amber-400/25"
              }`}
            >
              <AlertTriangle className="w-4 h-4" /> 주의 {warns}
            </button>
          )}
          {problemsOnly ? (
            <span className="text-[13px] text-slate-400">문제 줄만 보는 중</span>
          ) : (
            fails + warns === 0 && <span className="text-[13px] text-slate-500">오류 없음</span>
          )}
          <span className="ml-auto flex items-center gap-2">
            {problemsOnly && (
              <button
                onClick={() => setProblemsOnly(false)}
                className="px-2.5 py-0.5 rounded-full text-[13px] bg-fill-strong hover:bg-ink/15 text-slate-200 no-drag"
              >
                전체 보기
              </button>
            )}
            {!problemsOnly && details > 0 && (
              <button
                onClick={() => setShowDetail((v) => !v)}
                title="그림마다의 처리 내역 등 세부 줄"
                className={`flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[13px] no-drag transition-colors ${
                  showDetail ? "bg-ink/20 text-ink" : "bg-fill hover:bg-fill-strong text-slate-300"
                }`}
              >
                <ListFilter className="w-4 h-4" />
                {showDetail ? "자세히 숨기기" : `자세히 (${details}줄)`}
              </button>
            )}
          </span>
        </div>
      )}

      <div
        ref={boxRef}
        onScroll={onScroll}
        className="flex-1 min-h-0 overflow-auto terminal-scroll px-3 py-2 text-[13.5px] leading-6 space-y-1"
      >
        {visible.length ? (
          visible.map((l, i) => {
            const s = style(l.tone, accent);
            const chipStyle = l.chipTone ? style(l.chipTone, accent).chip : s.chip;
            return (
              <div key={i} className={`flex items-baseline gap-2 ${s.row} ${isProblem(l) ? "pl-2 -ml-1" : ""}`}>
                {l.tone === "fail" && <AlertCircle className="w-4 h-4 shrink-0 self-center text-red-400" />}
                {l.tone === "warn" && <AlertTriangle className="w-4 h-4 shrink-0 self-center text-amber-400" />}
                {l.tag && <span className={`shrink-0 ${s.tag}`}>[{l.tag}]</span>}
                {l.chip && (
                  <span className={`${CHIP_BASE} ${chipStyle}`} title={l.chipTitle}>
                    {l.chip}
                  </span>
                )}
                <span className="whitespace-pre-wrap break-all">{l.text}</span>
              </div>
            );
          })
        ) : (
          <span className="text-slate-500">{entries.length ? "표시할 줄이 없습니다" : placeholder}</span>
        )}
      </div>
    </div>
  );
}
