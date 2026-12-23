import type { ReactNode } from "react";
import { CircleStop, FolderOpen } from "lucide-react";
import { openFolder } from "../api";

/**
 * 모든 모듈이 같이 쓰는 세 버튼(소유자, 2026-12-23: 모듈마다 다르지 않게).
 *  - StartButton: 화면에서 가장 눈에 띄는 버튼. 색은 src/index.css의 go · go-hover · on-go 한 곳.
 *  - CancelButton: 진행 및 결과 제목 줄, 초기화 왼쪽의 빨간 버튼(작업 중에만).
 *  - OpenFolderButton: 결과 패널 맨 아래. 꼭 눌러야 하는 버튼이 아니라서 옅게.
 * 새 화면에서 이 셋을 직접 만들지 말 것.
 */

export function StartButton({
  onClick,
  disabled,
  title,
  className = "",
  children,
}: {
  onClick: () => void;
  disabled?: boolean;
  title?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`${className} shrink-0 w-full py-2.5 rounded-xl font-bold bg-go hover:bg-go-hover text-on-go shadow-lg shadow-black/20 disabled:bg-fill-strong disabled:text-slate-500 disabled:shadow-none disabled:cursor-not-allowed transition-all active:scale-95 disabled:active:scale-100 no-drag`}
    >
      {children}
    </button>
  );
}

export function CancelButton({
  onClick,
  cancelling,
  title,
  children,
}: {
  onClick: () => void;
  /** 취소를 눌렀고 멈추기를 기다리는 중 */
  cancelling?: boolean;
  title?: string;
  /** 예: "변환 취소" */
  children: ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      disabled={cancelling}
      title={title}
      className="ml-auto shrink-0 flex items-center gap-1 px-3 py-1 rounded-lg bg-red-500 hover:bg-red-400 text-white text-[13px] font-bold tracking-normal shadow-md shadow-red-900/30 disabled:opacity-50 disabled:cursor-not-allowed transition-colors no-drag"
    >
      <CircleStop className="w-4 h-4" /> {cancelling ? "취소하는 중…" : children}
    </button>
  );
}

export function OpenFolderButton({ path }: { path: string }) {
  return (
    <button
      onClick={() => openFolder(path)}
      className="flex-1 py-2 rounded-lg bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/25 text-emerald-300 text-sm font-medium flex items-center justify-center gap-1.5 transition-colors no-drag"
    >
      <FolderOpen className="w-[18px] h-[18px]" /> 폴더 열기
    </button>
  );
}
