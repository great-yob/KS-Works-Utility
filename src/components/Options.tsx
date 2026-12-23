import type { ReactNode } from "react";
import { Check } from "lucide-react";

/** 옵션 패널의 누르는 것들 — 모든 모듈이 같은 모양(색은 모듈 색). 새 화면에서 옵션 카드를 직접 만들지 말 것. */

/** 켜짐 표시: round = 하나 고르기(원), 아니면 켜고 끄기(네모) */
export function Mark({ on, round }: { on: boolean; round?: boolean }) {
  return (
    <span className="ks-mark" data-on={on} data-round={!!round}>
      <Check className="w-3.5 h-3.5" strokeWidth={3.5} />
    </span>
  );
}

export function OptionCard({
  on,
  onClick,
  disabled,
  title,
  label,
  desc,
  check,
  line,
  id,
}: {
  on: boolean;
  onClick: () => void;
  disabled?: boolean;
  title?: string;
  label: ReactNode;
  desc?: ReactNode;
  /** 켜고 끄는 카드(네모 표시). 없으면 하나 고르기(원) */
  check?: boolean;
  /** 한 줄 카드 — 설명이 오른쪽 끝에 */
  line?: boolean;
  id?: string;
  key?: string | number; // React 타입 패키지가 없어 직접 적는다
}) {
  return (
    <button
      id={id}
      role={check ? "checkbox" : "radio"}
      aria-checked={on}
      onClick={onClick}
      disabled={disabled}
      title={title}
      data-on={on}
      className={`ks-opt w-full shrink-0 px-3 flex items-center gap-2.5 text-left no-drag disabled:opacity-45 disabled:cursor-not-allowed ${line ? "h-11" : "py-2.5"}`}
    >
      <Mark on={on} round={!check} />
      {line ? (
        <>
          <span className="text-base truncate">{label}</span>
          {desc && <span className="ml-auto shrink-0 text-[13px] opacity-70">{desc}</span>}
        </>
      ) : (
        <span className="min-w-0">
          <span className="block text-base leading-6">{label}</span>
          {desc && <span className="block text-[13px] opacity-70">{desc}</span>}
        </span>
      )}
    </button>
  );
}

/** 두세 갈래 선택 — 고른 칸이 미끄러진다. */
export function Segmented<T extends string | number | boolean>({
  options,
  value,
  onChange,
  disabled,
  title,
}: {
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  disabled?: boolean;
  title?: string;
}) {
  const at = Math.max(0, options.findIndex((o) => o.value === value));
  return (
    <div className={`ks-well ks-seg h-11 shrink-0 ${disabled ? "opacity-50" : ""}`} role="radiogroup" title={title}>
      <span className="ks-opt ks-seg-thumb" data-on="true" style={{ width: `calc((100% - 6px) / ${options.length})`, transform: `translateX(${at * 100}%)` }} />
      {options.map((o, i) => (
        <button
          key={o.label}
          role="radio"
          aria-checked={i === at}
          onClick={() => onChange(o.value)}
          disabled={disabled}
          className={`relative rounded-lg text-base transition-colors no-drag disabled:cursor-not-allowed ${
            i === at ? "text-ink font-semibold" : "text-slate-400 hover:text-slate-200 font-medium"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
