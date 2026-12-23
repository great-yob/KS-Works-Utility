import React from "react";
import { Check } from "lucide-react";

/**
 * 진행 및 결과 패널 위쪽의 진행 표시(PDF 변환 · 삽입그림 정리 · 한글 합본 · 목차 검토 공용).
 * 왼쪽 원형(전체 %, 끝난 문서 / 문서 수) │ 오른쪽 막대 줄(Lanes > Lane) — 막대 오른쪽 n / N, 아래 단계 체크 상자.
 * 작업이 끝나도 사라지지 않고 마지막 상태(100%)로 남는다 — 결과는 로그의 [완료] 줄로(사용자 의견 2026-12-16).
 */

/** 전체 진행 원형. color = 진행 호의 stroke 클래스(페이지 accent) */
export function ProgressRing({
  pct,
  size = 80,
  stroke = 7,
  color = "stroke-rose-400",
}: {
  pct: number;
  size?: number;
  stroke?: number;
  color?: string;
}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} className="stroke-fill-strong" />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={c}
        strokeDashoffset={c * (1 - Math.max(0, Math.min(100, pct)) / 100)}
        className={`${color} transition-[stroke-dashoffset] duration-300`}
      />
    </svg>
  );
}

/** 원형 + 안쪽 글자(위 %, 아래 끝난 문서 / 문서 수) */
export function RunRing({
  pct,
  done,
  total,
  ring,
  text,
  title,
}: {
  pct: number;
  done: number;
  total: number;
  ring: string; // stroke 클래스
  text: string; // % 글자색 클래스
  title?: string;
}) {
  return (
    <div className="shrink-0 relative" title={title}>
      <ProgressRing pct={pct} color={ring} />
      <div className="absolute inset-0 flex flex-col items-center justify-center leading-tight tabular-nums">
        <span className={`text-[15px] font-bold ${text}`}>{pct}%</span>
        <span className="text-[13px] font-medium text-slate-400">
          {done} / {total}
        </span>
      </div>
    </div>
  );
}

/** 막대 줄들을 담는 격자. 오른쪽 숫자 칸은 고정 폭이 아니라 줄들 가운데 가장 긴 숫자에 맞춘다(auto) —
 *  막대 끝은 줄마다 같은 x로 맞으면서, 짧은 숫자일 때 막대와 숫자 사이가 휑하지 않게(사용자 의견 2026-12-16).
 *  각 Lane은 subgrid로 이 두 칸을 나눠 쓴다. */
export function Lanes({ children }: { children: React.ReactNode }) {
  return <div className="flex-1 min-w-0 grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-2">{children}</div>;
}

/** 진행 막대 한 줄(Lanes 안에): 위에 문서 이름, 막대 오른쪽(세로 가운데)에 n / N, 막대 아래 가운데에 단계 체크 상자.
 *  pct가 null이면 잴 수 없는 단계(흐르는 줄무늬), idle이면 흐리게. 줄 이름(인쇄/PDF)은 두지 않는다 —
 *  색과 문서 이름으로 구분(사용자 의견).
 *  reserve = 이 줄에 나올 가장 긴 숫자(예: "172 / 172쪽") — 보이지 않게 자리만 잡아, 숫자가 자랄 때마다
 *  칸 폭이 바뀌어 막대가 움찔거리지 않게 한다. */
export function Lane({
  color,
  pct,
  idle,
  name,
  right,
  reserve,
  below,
}: {
  color: string;
  pct: number | null;
  idle?: boolean;
  name: React.ReactNode;
  right: React.ReactNode;
  reserve?: string;
  below?: React.ReactNode;
}) {
  return (
    <div className="col-span-2 grid grid-cols-subgrid items-center min-w-0">
      <span className={`col-start-1 truncate min-w-0 mb-1 text-[13px] text-slate-300 ${idle ? "opacity-60" : ""}`}>
        {name}
      </span>
      <div className={`col-start-1 relative h-2 rounded-full bg-fill-strong overflow-hidden ${idle ? "opacity-60" : ""}`}>
        {pct === null ? (
          <div className={`progress-indeterminate rounded-full ${color}`} />
        ) : (
          <div className={`h-full rounded-full ${color} transition-all duration-200`} style={{ width: `${pct}%` }} />
        )}
      </div>
      <span className="col-start-2 grid text-left text-[13px] font-semibold tabular-nums text-slate-200 whitespace-nowrap">
        <span className="col-start-1 row-start-1">{right}</span>
        {reserve && (
          <span className="col-start-1 row-start-1 invisible" aria-hidden>
            {reserve}
          </span>
        )}
      </span>
      {below && <div className="col-start-1 mt-1 flex justify-center text-[13px]">{below}</div>}
    </div>
  );
}

/** 막대 아래 단계 체크 상자(사용자 의견 2026-12-23, 전에는 점) — 처음부터 다 보이고, 끝난 단계는 ✓,
 *  지금 단계는 테두리만 색. at = 지금 단계(-1 = 아직, steps.length = 모두 끝). */
export function StepChecks({
  steps,
  at,
  activeText,
  activeBorder,
  doneBox,
  title,
}: {
  steps: { id: string; dot: string }[];
  at: number;
  activeText: string; // 예: "text-mod-300"
  activeBorder: string; // 예: "border-mod-400"
  doneBox: string; // 예: "bg-mod-500 border-mod-500"
  title?: string;
}) {
  return (
    <span className="flex items-center gap-4" title={title}>
      {steps.map((s, i) => (
        <span
          key={s.id}
          className={`flex items-center gap-1.5 ${
            i === at ? `${activeText} font-semibold` : i < at ? "text-slate-300" : "text-slate-500"
          }`}
        >
          <span
            className={`w-4 h-4 rounded-[4px] border-[1.5px] flex items-center justify-center ${
              i < at ? doneBox : i === at ? `${activeBorder} animate-pulse` : "border-slate-600"
            }`}
          >
            {i < at && <Check className="w-3 h-3 text-white" strokeWidth={3.5} />}
          </span>
          {s.dot}
        </span>
      ))}
    </span>
  );
}
