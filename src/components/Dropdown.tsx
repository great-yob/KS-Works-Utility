import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Check, ChevronDown } from "lucide-react";

/**
 * 아이콘이 붙은 드롭다운(KS-AutoCover의 선택 줄 + 펼침 메뉴를 옮김).
 *  - 닫혀 있을 때: 아이콘 · 고른 값(옅은 보조 글) · 오른쪽 화살표
 *  - 펼치면: 항목마다 체크 표시 · 이름 · 옅은 보조 글 · 오른쪽 끝 힌트(그 항목을 고르면 어떻게 되는지)
 *  - 바깥을 누르거나 Esc로 닫고, ↑↓·Enter로도 고른다.
 */

export type DropdownOption = { label: string; note?: string; hint?: string };

export default function Dropdown({
  icon,
  options,
  value,
  onChange,
  disabled,
  title,
}: {
  /** 왼쪽 아이콘(이미지 주소) */
  icon: string;
  options: DropdownOption[];
  value: number;
  onChange: (index: number) => void;
  disabled?: boolean;
  title?: string;
}) {
  const [open, setOpen] = useState(false);
  const [hover, setHover] = useState(value);
  const boxRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const current = options[value];

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  // 펼칠 때 고른 항목이 보이게
  useEffect(() => {
    if (!open) return;
    const item = listRef.current?.children[hover] as HTMLElement | undefined;
    item?.scrollIntoView({ block: "nearest" });
  }, [open, hover]);

  const toggle = () => {
    if (disabled) return;
    setHover(value);
    setOpen((v) => !v);
  };

  const pick = (i: number) => {
    setOpen(false);
    if (i !== value) onChange(i);
  };

  const onKey = (e: KeyboardEvent) => {
    if (disabled) return;
    if (e.key === "Escape") {
      if (open) {
        e.preventDefault();
        setOpen(false);
      }
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : -1;
      if (!open) {
        setHover(value);
        setOpen(true);
      } else {
        setHover((h) => Math.min(options.length - 1, Math.max(0, h + step)));
      }
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (open) pick(hover);
      else toggle();
    }
  };

  return (
    <div ref={boxRef} className="relative" onKeyDown={onKey}>
      <button
        type="button"
        onClick={toggle}
        disabled={disabled}
        title={title}
        aria-haspopup="listbox"
        aria-expanded={open}
        className={`w-full h-11 px-3 flex items-center gap-2.5 rounded-xl border text-left transition-colors no-drag disabled:opacity-50 disabled:cursor-not-allowed ${
          open ? "bg-blue-400/15 border-blue-400/40" : "bg-white/5 border-white/5 hover:bg-white/10"
        }`}
      >
        <img src={icon} alt="" className="w-6 h-6 shrink-0" draggable={false} />
        <span className="min-w-0 flex-1 truncate">
          <span className="text-base font-semibold text-white">{current?.label ?? "—"}</span>
          {current?.note && <span className="ml-1.5 text-sm text-slate-400">{current.note}</span>}
        </span>
        <ChevronDown
          className={`w-4 h-4 shrink-0 transition-transform ${open ? "rotate-180 text-slate-200" : "text-slate-500"}`}
        />
      </button>

      {open && (
        <div
          ref={listRef}
          role="listbox"
          className="absolute z-40 left-0 right-0 top-full mt-1 p-1 max-h-72 overflow-auto terminal-scroll rounded-xl bg-[#151B27] border border-white/10 shadow-2xl shadow-black/60"
        >
          {options.map((o, i) => {
            const selected = i === value;
            return (
              <div
                key={`${o.label}-${o.note ?? ""}-${i}`}
                role="option"
                aria-selected={selected}
                onMouseEnter={() => setHover(i)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => pick(i)}
                className={`h-8 px-2 flex items-center gap-2 rounded-lg cursor-pointer text-sm no-drag ${
                  i === hover ? "bg-white/10" : ""
                }`}
              >
                <span className="w-4 shrink-0">{selected && <Check className="w-4 h-4 text-blue-300" strokeWidth={3} />}</span>
                <span className={`shrink-0 ${selected ? "text-white font-semibold" : "text-slate-200"}`}>{o.label}</span>
                {o.note && <span className="shrink-0 text-slate-500 text-[13px]">{o.note}</span>}
                {o.hint && <span className="ml-auto pl-3 truncate text-slate-500 text-[13px] tabular-nums">{o.hint}</span>}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
