import { RotateCcw } from "lucide-react";

/** 패널 제목 오른쪽의 작은 초기화 버튼(패널마다 하나 — 아래쪽 전체 폭 버튼 대신 로그 자리를 넓힘). */
export default function ResetButton({
  onClick,
  disabled,
  title = "초기화",
  className = "ml-auto",
}: {
  onClick: () => void;
  disabled?: boolean;
  title?: string;
  className?: string;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`${className} shrink-0 flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/5 hover:bg-white/10 text-[13px] font-medium tracking-normal text-slate-400 hover:text-slate-200 disabled:opacity-40 disabled:cursor-not-allowed transition-colors no-drag`}
    >
      <RotateCcw className="w-4 h-4" /> 초기화
    </button>
  );
}
