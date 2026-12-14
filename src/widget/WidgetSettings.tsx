import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { Check, Dock, GripVertical, MapPin, RotateCcw, X } from "lucide-react";
import { modules } from "../modules/registry";
import { MODULE_IDS, type WidgetConfig } from "./shared";
import { useWidgetConfig, widgetApi } from "./useWidget";

/**
 * 미니 위젯 설정 — 앱 모드에서는 헤더 ⚙의 모달(WidgetSettingsModal), 위젯 모드에서는 독 ⚙ 메뉴 '설정'의
 * 패널(WidgetSettingsPanel). 값은 바로 저장되고(widget.configure) 두 창이 함께 따라간다.
 */

type Row = { id: string; on: boolean };
const ROW_H = 40;
const ROW_GAP = 4;
const PITCH = ROW_H + ROW_GAP;

const rowsOf = (cfg: WidgetConfig): Row[] => [
  ...cfg.modules.map((id) => ({ id, on: true })),
  ...MODULE_IDS.filter((id) => !cfg.modules.includes(id)).map((id) => ({ id, on: false })),
];
const sameList = (a: string[], b: string[]) => a.length === b.length && a.every((v, i) => v === b[i]);

function SettingsBody() {
  const cfg = useWidgetConfig();
  const [rows, setRows] = useState<Row[]>(() => rowsOf(cfg));
  const [drag, setDrag] = useState<{ id: string; dy: number } | null>(null);
  const dragStart = useRef<{ id: string; y: number; from: number; base: Row[] } | null>(null);

  // 다른 창에서 바뀌었으면(기본값으로 등) 목록을 다시 — 체크 안 된 것의 순서는 이 화면 것을 둔다
  useEffect(() => {
    if (dragStart.current) return;
    setRows((r) => (sameList(r.filter((x) => x.on).map((x) => x.id), cfg.modules) ? r : rowsOf(cfg)));
  }, [cfg]);

  const commit = (next: Row[]) => {
    const on = next.filter((r) => r.on).map((r) => r.id);
    if (!sameList(on, cfg.modules)) widgetApi()?.configure({ modules: on });
  };

  const checkedCount = rows.filter((r) => r.on).length;
  const toggle = (id: string) => {
    const next = rows.map((r) => (r.id === id ? { ...r, on: !r.on } : r));
    if (!next.some((r) => r.on)) return; // 하나는 남긴다
    setRows(next);
    commit(next);
  };

  // 손잡이를 끌어 순서 바꾸기(포인터 캡처 — 창 밖으로 나가도 놓을 때까지 따라온다)
  const onGripDown = (e: ReactPointerEvent, id: string) => {
    e.preventDefault();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    dragStart.current = { id, y: e.clientY, from: rows.findIndex((r) => r.id === id), base: rows };
    setDrag({ id, dy: 0 });
  };
  const onGripMove = (e: ReactPointerEvent) => {
    const s = dragStart.current;
    if (!s) return;
    const dy = e.clientY - s.y;
    const to = Math.max(0, Math.min(s.base.length - 1, s.from + Math.round(dy / PITCH)));
    const next = [...s.base];
    const [moved] = next.splice(s.from, 1);
    next.splice(to, 0, moved);
    setRows(next);
    setDrag({ id: s.id, dy: dy - (to - s.from) * PITCH });
  };
  const onGripUp = () => {
    if (!dragStart.current) return;
    dragStart.current = null;
    setDrag(null);
    commit(rows);
  };

  return (
    <div className="space-y-5">
      {/* 1. 위치 */}
      <section>
        <div className="text-[15px] font-bold text-slate-100 mb-1.5">위치</div>
        <p className="text-sm text-slate-400 leading-relaxed">
          처음에는 모니터 <b className="text-slate-300 font-semibold">중앙 하단</b>에 놓입니다. 독 왼쪽 손잡이(
          <GripVertical className="inline w-4 h-4 -mt-0.5 text-slate-500" />)를 끌면 어디로든 옮길 수 있고, 그 자리를 기억합니다.
        </p>
        <div className="mt-2.5 flex items-center justify-between gap-3 rounded-xl bg-fill border border-line px-3.5 py-2.5">
          <div className="flex items-center gap-2 text-sm text-slate-300 min-w-0">
            <MapPin className="w-4 h-4 text-slate-500 shrink-0" />
            <span className="truncate">{cfg.position ? "옮긴 자리" : "모니터 중앙 하단"}</span>
          </div>
          <button
            onClick={() => widgetApi()?.resetPosition()}
            disabled={!cfg.position}
            className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm text-slate-200 bg-fill-strong hover:bg-ink/[0.14] transition-colors disabled:opacity-40 disabled:hover:bg-fill-strong"
          >
            <RotateCcw className="w-4 h-4" />
            중앙 하단으로 되돌리기
          </button>
        </div>
      </section>

      {/* 2. 항상 위 */}
      <section className="flex items-center justify-between gap-4">
        <div>
          <div className="text-[15px] font-bold text-slate-100">항상 위</div>
          <p className="text-sm text-slate-400 mt-0.5">독과 열린 화면을 다른 창보다 위에 둡니다.</p>
        </div>
        <button
          role="switch"
          aria-checked={cfg.pinned}
          onClick={() => widgetApi()?.configure({ pinned: !cfg.pinned })}
          className={`w-12 h-6 rounded-full p-1 transition-colors shrink-0 ${cfg.pinned ? "bg-blue-500" : "bg-slate-700 light:bg-line-strong"}`}
        >
          <div className={`w-4 h-4 bg-white rounded-full shadow-md transition-transform ${cfg.pinned ? "translate-x-6" : "translate-x-0"}`} />
        </button>
      </section>

      {/* 3. 모듈과 순서 */}
      <section>
        <div className="flex items-baseline justify-between mb-1.5">
          <div className="text-[15px] font-bold text-slate-100">독에 놓을 모듈</div>
          <div className="text-[13px] text-slate-500">{checkedCount}개</div>
        </div>
        <p className="text-sm text-slate-400 mb-2.5">체크한 모듈이 이 순서로 놓입니다. 손잡이를 끌어 순서를 바꾸세요.</p>
        <div className="relative" style={{ height: rows.length * PITCH - ROW_GAP }}>
          {rows.map((r, i) => {
            const m = modules.find((x) => x.id === r.id);
            if (!m) return null;
            const Icon = m.icon;
            const dragging = drag?.id === r.id;
            const last = r.on && checkedCount === 1;
            return (
              <div
                key={r.id}
                className={`absolute inset-x-0 flex items-center gap-2 rounded-xl border pr-3 ${
                  dragging
                    ? "z-10 bg-raised border-line-strong shadow-lg shadow-black/30"
                    : "bg-fill border-line transition-[top] duration-150"
                }`}
                style={{ height: ROW_H, top: i * PITCH + (dragging ? drag.dy : 0) }}
              >
                <div
                  className="h-full pl-2 pr-1 flex items-center text-slate-500 hover:text-slate-300 cursor-grab active:cursor-grabbing touch-none"
                  onPointerDown={(e) => onGripDown(e, r.id)}
                  onPointerMove={onGripMove}
                  onPointerUp={onGripUp}
                  onPointerCancel={onGripUp}
                  title="끌어서 순서 바꾸기"
                >
                  <GripVertical className="w-[18px] h-[18px]" />
                </div>
                <button
                  onClick={() => toggle(r.id)}
                  disabled={last}
                  title={last ? "모듈이 하나는 있어야 합니다" : undefined}
                  className="flex-1 min-w-0 h-full flex items-center gap-2.5 text-left disabled:cursor-not-allowed"
                >
                  <span
                    className={`w-5 h-5 rounded-md flex items-center justify-center shrink-0 transition-colors ${
                      r.on ? "bg-blue-500 text-white" : "border border-line-strong"
                    } ${last ? "opacity-60" : ""}`}
                  >
                    {r.on && <Check className="w-3.5 h-3.5" strokeWidth={3} />}
                  </span>
                  <Icon className="w-[26px] h-[26px] shrink-0" />
                  <span className={`text-sm truncate ${r.on ? "text-slate-200" : "text-slate-500"}`}>{m.label}</span>
                </button>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}

const resetAll = async () => {
  const api = widgetApi();
  if (!api) return;
  await api.configure({ pinned: true, modules: [...MODULE_IDS] });
  await api.resetPosition();
};

const DefaultsButton = () => (
  <button
    onClick={resetAll}
    className="px-3 py-2.5 rounded-xl text-sm text-slate-400 hover:text-slate-200 hover:bg-fill transition-colors"
  >
    기본값으로
  </button>
);

/** 앱 모드: 헤더 ⚙ → 모달 */
export function WidgetSettingsModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) onClose();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center bg-black/60 backdrop-blur-sm no-drag"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="w-[480px] rounded-2xl border border-line-strong bg-raised shadow-2xl shadow-black/50">
        <div className="flex items-center justify-between px-6 pt-5 pb-4">
          <div className="flex items-center gap-2.5">
            <Dock className="w-5 h-5 text-blue-400" />
            <span className="text-[17px] font-bold text-slate-100">미니 위젯 설정</span>
          </div>
          <button
            onClick={onClose}
            className="w-7 h-7 rounded-full flex items-center justify-center bg-fill hover:bg-fill-strong text-slate-400 transition-colors"
            title="닫기"
          >
            <X className="w-[18px] h-[18px]" />
          </button>
        </div>
        <div className="px-6">
          <SettingsBody />
        </div>
        <div className="flex items-center justify-between gap-2 px-6 pt-5 pb-5">
          <DefaultsButton />
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-4 py-2.5 rounded-xl text-sm text-slate-300 bg-fill hover:bg-fill-strong transition-colors"
            >
              닫기
            </button>
            <button
              onClick={() => {
                onClose();
                widgetApi()?.enter();
              }}
              className="px-5 py-2.5 rounded-xl text-sm font-bold flex items-center gap-2 bg-blue-500 text-white hover:bg-blue-400 transition-colors"
            >
              <Dock className="w-[18px] h-[18px]" />
              미니 위젯으로 전환
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/** 위젯 모드: 독 ⚙ 메뉴 '설정' → 독 위의 패널(창 전체) */
export function WidgetSettingsPanel() {
  return (
    <div className="h-full flex flex-col bg-raised">
      <div className="flex items-center justify-between px-6 pt-5 pb-4 shrink-0">
        <div className="flex items-center gap-2.5">
          <Dock className="w-5 h-5 text-blue-400" />
          <span className="text-[17px] font-bold text-slate-100">미니 위젯 설정</span>
        </div>
        <button
          onClick={() => widgetApi()?.fold()}
          className="w-7 h-7 rounded-full flex items-center justify-center bg-fill hover:bg-fill-strong text-slate-400 transition-colors"
          title="닫기 (Esc)"
        >
          <X className="w-[18px] h-[18px]" />
        </button>
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto px-6">
        <SettingsBody />
      </div>
      <div className="flex items-center justify-between gap-2 px-6 pt-4 pb-5 shrink-0">
        <DefaultsButton />
        <button
          onClick={() => widgetApi()?.fold()}
          className="px-4 py-2.5 rounded-xl text-sm text-slate-300 bg-fill hover:bg-fill-strong transition-colors"
        >
          닫기
        </button>
      </div>
    </div>
  );
}
