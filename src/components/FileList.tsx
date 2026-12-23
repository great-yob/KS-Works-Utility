import type { ReactNode } from "react";
import { ArrowDownAZ, Plus } from "lucide-react";

/** 첨부된 파일 목록의 틀 — 위에 도구 줄(모두 선택 · 이름순 · 추가), 아래에 줄들(줄은 ks-row + ref={rowIn}). */
export default function FileList({
  allChecked,
  onToggleAll,
  onSort,
  onAdd,
  busy,
  hint,
  children,
}: {
  allChecked: boolean;
  onToggleAll: () => void;
  onSort: () => void;
  onAdd: () => void;
  busy: boolean;
  hint: string;
  children: ReactNode;
}) {
  return (
    <div className="ks-well flex-1 min-h-0 flex flex-col overflow-hidden">
      <div className="shrink-0 h-8 px-1 flex items-center gap-0.5 text-[13px] border-b border-line bg-ink/[0.025]">
        <button onClick={onToggleAll} disabled={busy} className="ks-tool no-drag">
          {allChecked ? "모두 해제" : "모두 선택"}
        </button>
        <button onClick={onSort} disabled={busy} className="ks-tool no-drag">
          <ArrowDownAZ className="w-4 h-4" /> 이름순
        </button>
        <button onClick={onAdd} disabled={busy} className="ks-tool no-drag">
          <Plus className="w-4 h-4" /> 추가
        </button>
        <span className="ml-auto pr-2 min-w-0 truncate text-slate-500">{hint}</span>
      </div>
      <div className="flex-1 min-h-0 overflow-auto terminal-scroll p-1">{children}</div>
    </div>
  );
}
