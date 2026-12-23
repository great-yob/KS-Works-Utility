import { useEffect, useRef, useState, type CSSProperties, type DragEvent, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { FileIcon } from "./AppIcons";

/**
 * 모든 모듈의 네모 칸(옵션 · 파일 · 진행 및 결과)과 드롭 영역. 색 · 그림자는 src/index.css의 ks-*.
 *  - slot = 화면에서의 자리. 모듈을 바꾸면 같은 자리의 패널끼리 이어진다(view-transition-name).
 *  - drop을 주면 파일을 받는 패널: 끌어오는 동안 테두리가 켜지고, 놓은 자리에서 물결이 퍼진다.
 *  - attached가 늘면(개수) 또는 바뀌면(파일 이름) 패널이 한 번 빛나고 제목 옆에 '✓ N개 첨부됨'이 뜬다.
 */

type DropProps = {
  active: boolean;
  onOver: (e: DragEvent) => void;
  onLeave: () => void;
  onDrop: (e: DragEvent) => void;
};

export function Panel({
  slot,
  icon: Icon,
  title,
  right,
  drop,
  attached,
  short,
  className = "",
  children,
}: {
  slot: "options" | "files" | "pages" | "result";
  icon: LucideIcon;
  title: ReactNode;
  /** 제목 줄 오른쪽(개수 · 취소 · 초기화) */
  right?: ReactNode;
  drop?: DropProps;
  attached?: number | string;
  /** 좁은 패널 — 개수 없이 '첨부됨'만(초기화 버튼이 밀리지 않게) */
  short?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const [ripple, setRipple] = useState<{ x: number; y: number; id: number } | null>(null);
  const [added, setAdded] = useState<{ text: string; id: number } | null>(null);
  const last = useRef(attached);
  const box = useRef<HTMLElement>(null);

  useEffect(() => {
    const prev = last.current;
    last.current = attached;
    let text = "";
    if (typeof attached === "number" && typeof prev === "number" && attached > prev) text = short ? "첨부됨" : `${attached - prev}개 첨부됨`;
    else if (typeof attached === "string" && attached && attached !== prev) text = "첨부됨";
    if (text) setAdded({ text, id: Date.now() });
    else if (!attached) setAdded(null);
  }, [attached]);
  useEffect(() => {
    if (!added) return;
    const t = window.setTimeout(() => setAdded(null), 2400);
    return () => window.clearTimeout(t);
  }, [added]);

  const dropEvents = drop && {
    onDragOver: drop.onOver,
    onDragLeave: (e: DragEvent) => {
      // 안쪽 요소를 지날 때마다 꺼졌다 켜지지 않게 — 패널 밖으로 나갈 때만
      if (!(e.currentTarget as Element).contains(e.relatedTarget as Node | null)) drop.onLeave();
    },
    onDrop: (e: DragEvent) => {
      if (drop.active && box.current) {
        const b = box.current.getBoundingClientRect();
        setRipple({ x: e.clientX - b.x, y: e.clientY - b.y, id: Date.now() });
      }
      drop.onDrop(e);
    },
  };

  return (
    <section
      ref={box}
      className={`ks-panel ${className}`}
      style={{ viewTransitionName: `ks-${slot}` } as CSSProperties}
      data-over={!!drop?.active}
      {...dropEvents}
    >
      {(ripple || added) && (
        <div className="ks-fx">
          {ripple && <span key={ripple.id} className="ks-ripple" style={{ left: ripple.x, top: ripple.y }} onAnimationEnd={() => setRipple(null)} />}
          {added && <span key={added.id} className="ks-flash" />}
        </div>
      )}
      <header className="ks-panel-head">
        <Icon className="w-[18px] h-[18px] shrink-0 text-mod-400" />
        <h3 className="text-slate-200 text-[15px] font-bold whitespace-nowrap">{title}</h3>
        {added && (
          <span key={added.id} className="ks-added">
            <svg viewBox="0 0 16 16" className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth={2.4} strokeLinecap="round" strokeLinejoin="round">
              <path d="M3.5 8.5 6.6 11.5 12.5 5" />
            </svg>
            {added.text}
          </span>
        )}
        <div className="ml-auto flex items-center gap-2 min-w-0">{right}</div>
      </header>
      <div className="ks-panel-body">{children}</div>
    </section>
  );
}

/** 옵션 패널 안의 작은 제목(추가 기능 · 저장 형식 …) — 위에 가는 선으로 묶음을 나눈다. */
export function GroupTitle({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <h3 className="mt-3 mb-2 pt-3 border-t border-line text-slate-200 text-[15px] font-bold flex items-center gap-2">
      <Icon className="w-[18px] h-[18px] text-mod-400" /> {children}
    </h3>
  );
}

/** 아직 첨부 전의 드롭 영역. 끌어오면 점선이 흐르고 문서가 펼쳐지며 커서 둘레가 밝아진다. */
export function DropZone({
  kinds,
  title,
  sub,
  active,
  busy,
  disabled,
  many = true,
  row,
  onClick,
  marks,
  className = "flex-1 min-h-[70px]",
}: {
  kinds: ("hwp" | "pdf" | "pic")[];
  title: ReactNode;
  sub?: ReactNode;
  active: boolean;
  /** 첨부한 파일을 확인하는 중 */
  busy?: boolean;
  disabled?: boolean;
  /** 여러 개를 받는 곳 — 끌어오면 문서가 여러 장으로 펼쳐진다 */
  many?: boolean;
  /** 낮은 칸: 아이콘 왼쪽, 글 오른쪽 */
  row?: boolean;
  onClick: () => void;
  /** 칸마다 이미 첨부됐는지(목차 검토) */
  marks?: boolean[];
  className?: string;
}) {
  const size = row ? "w-11 h-11" : "w-12 h-12";
  return (
    <div
      onClick={() => !disabled && onClick()}
      onDragOver={(e) => {
        const b = e.currentTarget.getBoundingClientRect();
        e.currentTarget.style.setProperty("--x", `${e.clientX - b.x}px`);
        e.currentTarget.style.setProperty("--y", `${e.clientY - b.y}px`);
      }}
      data-over={active}
      data-busy={!!disabled}
      className={`ks-drop no-drag flex items-center justify-center ${row ? "gap-3.5 px-4 !justify-start" : "flex-col gap-2 px-3 text-center"} ${className}`}
    >
      <svg className="ks-drop-dash" aria-hidden>
        <rect />
      </svg>
      <span className="relative flex items-center gap-5 shrink-0">
        {kinds.map((k, i) => (
          <span key={k} className="ks-drop-icon">
            {many && <FileIcon kind={k} className={`ghost ${size}`} />}
            {many && <FileIcon kind={k} className={`ghost ${size}`} />}
            <FileIcon kind={k} className={`relative ${size} transition-opacity ${marks?.some(Boolean) && !marks[i] ? "opacity-35" : ""}`} />
            {marks?.[i] && (
              <span ref={popMark} className="absolute -right-1 -bottom-0.5 w-5 h-5 rounded-full bg-emerald-500 flex items-center justify-center">
                <svg viewBox="0 0 16 16" className="w-3.5 h-3.5" fill="none" stroke="#fff" strokeWidth={2.8} strokeLinecap="round" strokeLinejoin="round">
                  <path d="M3.5 8.5 6.6 11.5 12.5 5" />
                </svg>
              </span>
            )}
          </span>
        ))}
      </span>
      <span className="relative min-w-0">
        <span className="block text-ink text-sm font-semibold leading-6 break-keep">{active ? "여기에 놓으면 첨부됩니다" : title}</span>
        {sub && !active && <span className="block text-slate-500 text-[13px] truncate">{sub}</span>}
      </span>
      {busy && (
        <span className="absolute left-0 right-0 bottom-0 h-[3px] overflow-hidden">
          <span className="progress-indeterminate bg-mod-400" />
        </span>
      )}
    </div>
  );
}

const popped = new WeakSet<Element>();
function popMark(el: HTMLElement | null) {
  if (!el || popped.has(el)) return;
  popped.add(el);
  el.animate([{ transform: "scale(0)" }, { transform: "scale(1)" }], { duration: 380, easing: "cubic-bezier(0.3, 1.6, 0.45, 1)" });
}
