import { useEffect, useRef, type ReactNode } from "react";
import { CircleStop, FolderOpen, Play } from "lucide-react";
import { openFolder } from "../api";
import { tileIn, wake } from "../fx";

/**
 * 모든 모듈이 같이 쓰는 세 버튼(소유자, 2026-12-23: 모듈마다 다르지 않게).
 *  - StartButton: 화면에서 가장 눈에 띄는 버튼. 색은 src/index.css의 go · go-hover · on-go 한 곳.
 *    누를 준비가 되면 눈을 끈다: 켜지는 순간 다른 패널이 잠깐 어두워지고, 누를 때까지 버튼 둘레가 숨 쉬듯 빛난다.
 *    calm(다시 변환 등)이면 켜져 있어도 가만히.
 *  - CancelButton: 진행 및 결과 제목 줄, 초기화 왼쪽의 빨간 버튼(작업 중에만).
 *  - OpenFolderButton: 결과 패널 맨 아래. 꼭 눌러야 하는 버튼이 아니라서 옅게.
 * 새 화면에서 이 셋을 직접 만들지 말 것.
 */

export function StartButton({
  onClick,
  disabled,
  title,
  className = "",
  calm,
  children,
}: {
  onClick: () => void;
  disabled?: boolean;
  title?: string;
  className?: string;
  /** 켜져 있어도 눈을 끌지 않는다 — 이미 한 번 끝낸 작업의 '다시', 버튼이 둘일 때 덜 중요한 쪽 */
  calm?: boolean;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const call = !disabled && !calm;
  useEffect(() => {
    const el = box.current;
    if (!call || !el?.offsetParent) return; // 숨은 화면(keep-alive)에서는 하지 않는다
    wake(el);
    const page = el.closest(".ks-page");
    const panel = el.closest(".ks-panel");
    if (!page || !panel) return;
    const off = () => {
      page.removeAttribute("data-spot");
      panel.removeAttribute("data-spot-target");
    };
    panel.setAttribute("data-spot-target", "");
    page.setAttribute("data-spot", "true");
    const t = window.setTimeout(off, 900);
    return () => {
      window.clearTimeout(t);
      off();
    };
  }, [call]);
  return (
    <div ref={box} className={`ks-go ${className}`} data-call={call}>
      <span className="ks-go-halo" />
      <button onClick={onClick} disabled={disabled} title={title} className="ks-go-btn no-drag">
        <span className="ks-go-sheen" />
        {!disabled && <Play className="ks-go-play relative w-[15px] h-[15px] fill-current" />}
        <span className="relative">{children}</span>
      </button>
    </div>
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
      className="shrink-0 flex items-center gap-1 px-3 py-1 rounded-lg bg-red-500 hover:bg-red-400 text-white text-[13px] font-bold tracking-normal shadow-md shadow-red-900/30 disabled:opacity-50 disabled:cursor-not-allowed transition-colors no-drag"
    >
      <CircleStop className="w-4 h-4" /> {cancelling ? "취소하는 중…" : children}
    </button>
  );
}

export function OpenFolderButton({ path }: { path: string }) {
  return (
    <button
      onClick={() => openFolder(path)}
      ref={tileIn}
      className="flex-1 h-10 rounded-[11px] bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/25 text-emerald-300 text-sm font-medium flex items-center justify-center gap-1.5 transition-colors no-drag"
    >
      <FolderOpen className="w-[18px] h-[18px]" /> 폴더 열기
    </button>
  );
}
