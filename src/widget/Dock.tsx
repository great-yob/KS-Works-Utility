import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { AppWindow, Download, GripVertical, Power, RefreshCw, Settings, Settings2 } from "lucide-react";
import { modules } from "../modules/registry";
import { useUpdate } from "../components/UpdateNotice";
import { bounce } from "../fx";
import ThemeToggle from "../components/ThemeToggle";
import { DOCK } from "./shared";
import { useDockBusy, useWidgetConfig, useWidgetState, widgetApi } from "./useWidget";

/**
 * 미니 위젯의 독 화면(?view=dock) — 투명 창 아래쪽의 아이콘 막대. 창 구성은 electron-widget.ts.
 *  - 막대 자리(창의 x = side, y = head)는 메인 프로세스의 계산과 같아야 한다(shared.ts의 DOCK).
 *  - 투명 여백은 마우스가 아래 창으로 통과한다: 커서가 [data-hit] 위일 때만 setInteractive(true).
 *  - 아이콘에 커서를 대면 맥 Dock처럼 커지고(이웃도 조금) 위에 모듈 이름이 뜬다.
 *  - 작업 중인 모듈은 아이콘 아래 점. 열린 패널의 아이콘은 강조색 바탕.
 *  - 위젯으로 들어오면 막대가 아래에서 떠오르고 아이콘이 차례로 튀어나온다. 앱으로 가면 거꾸로 — 메인 프로세스가
 *    그동안(DOCK_LEAVE_MS) 창을 숨기지 않고 기다린다.
 *  - ⚙ = 메뉴(설정 · 앱으로 전환 · [업데이트] · 종료).
 */

// 열린 패널의 아이콘 바탕 — 단추의 data-accent(모듈 색)를 따른다
const ACTIVE_TINT = "bg-mod-500/15 ring-1 ring-mod-500/30";

/** 커서 거리 → 배율(가운데 magnify, range 밖 1) */
const scaleAt = (d: number) =>
  d >= DOCK.range ? 1 : 1 + (DOCK.magnify - 1) * Math.cos(((d / DOCK.range) * Math.PI) / 2);

/** 막대 둘레의 '마우스를 받는' 여백 — 막대 가장자리에서 통과/받음이 깜박이지 않게 */
const HIT_PAD = 10;

/** 툴팁 — KS-Proof Reader의 툴팁 색(두 테마 모두 어두운 칩). 다크 값은 brightness-125를 거쳐 원본이 되게 ÷1.25 */
const TOOLTIP_BASE =
  "pointer-events-none absolute left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md px-2.5 py-1 text-[13px] font-medium border " +
  "bg-[#16181D] text-[#C2C4C7] border-[#2E353E] light:bg-[#1B1E24] light:text-[#F2F5F9] light:border-[#3A424E] shadow-lg shadow-black/30";
const ARROW_BASE =
  "absolute left-1/2 -translate-x-1/2 w-2 h-2 rotate-45 bg-[#16181D] border-[#2E353E] light:bg-[#1B1E24] light:border-[#3A424E]";
/** 막대 위(보통) · 아래(막대가 화면 위쪽일 때) */
const TOOLTIP = {
  up: `${TOOLTIP_BASE} bottom-full mb-3`,
  down: `${TOOLTIP_BASE} top-full mt-3`,
};
const TOOLTIP_ARROW = {
  up: `${ARROW_BASE} top-full -mt-[5px] border-r border-b`,
  down: `${ARROW_BASE} bottom-full -mb-[5px] border-l border-t`,
};
/** 막대 위로 이만큼(px) 화면이 없으면 아래로 연다 */
const MENU_ROOM = 235;
const TIP_ROOM = 70;

const closeApp = () => fetch("/api/close", { method: "POST" }).catch(() => {});

export default function DockApp() {
  const state = useWidgetState();
  const cfg = useWidgetConfig();
  const busy = useDockBusy();
  const update = useUpdate();

  const items = cfg.modules
    .map((id) => modules.find((m) => m.id === id))
    .filter((m): m is (typeof modules)[number] => !!m);
  const shown = state.mode === "widget";
  const count = items.length; // 확대되는 것은 모듈 아이콘뿐(손잡이 · ⚙는 제 크기)

  const [scales, setScales] = useState<number[]>(() => Array(count).fill(1));
  const [hover, setHover] = useState<number | null>(null);
  const [menu, setMenu] = useState(false);
  const tileRefs = useRef<(HTMLDivElement | null)[]>([]);
  const lastSent = useRef<{ on: boolean; at: number }>({ on: false, at: 0 });
  const frame = useRef(0);
  const dragging = useRef(false);
  const endDrag = () => {
    if (!dragging.current) return;
    dragging.current = false;
    widgetApi()?.dragEnd();
  };

  useLayoutEffect(() => setScales(Array(count).fill(1)), [count]);

  // 마우스 받기/통과 — 메인 프로세스가 같은 값은 무시하므로, 바뀔 때와 0.3초마다 다시 보낸다
  // (메인의 안전장치가 통과로 되돌렸어도 커서가 막대 위면 곧 다시 받게).
  const setInteractive = useCallback((on: boolean) => {
    const now = performance.now();
    if (lastSent.current.on === on && now - lastSent.current.at < 300) return;
    lastSent.current = { on, at: now };
    widgetApi()?.setInteractive(on);
  }, []);

  const rest = useCallback(() => {
    cancelAnimationFrame(frame.current);
    setScales((s) => (s.every((v) => v === 1) ? s : s.map(() => 1)));
  }, []);

  const onMove = (e: ReactMouseEvent) => {
    const hit = !!(e.target as Element).closest?.("[data-hit]");
    setInteractive(hit);
    if (!hit || menu || dragging.current) {
      rest();
      if (!hit) setHover(null);
      return;
    }
    const x = e.clientX;
    // 모듈 아이콘 줄 위에서만 커진다 — 손잡이·⚙ 위에서 커지면 막대가 넓어지며 버튼이 커서 밑에서
    // 빠져나가 누를 수 없었다(측정).
    const first = tileRefs.current[0]?.getBoundingClientRect();
    const last = tileRefs.current[count - 1]?.getBoundingClientRect();
    if (!first || !last || x < first.left - DOCK.gap || x > last.right) {
      rest();
      return;
    }
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => {
      setScales(
        tileRefs.current.slice(0, count).map((el) => {
          if (!el) return 1;
          const r = el.getBoundingClientRect();
          return scaleAt(Math.abs(x - (r.left + r.width / 2)));
        })
      );
    });
  };

  const onLeave = () => {
    setInteractive(false);
    setHover(null);
    rest();
  };

  // 메뉴는 다른 곳을 누르면(창이 포커스를 잃으면) · Esc · 상태가 바뀌면 닫는다
  useEffect(() => {
    const close = () => setMenu(false);
    const key = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("blur", close);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("blur", close);
      window.removeEventListener("keydown", key);
    };
  }, []);
  useEffect(() => setMenu(false), [state.mode, state.panel]);
  // 메뉴가 열리면 아이콘은 제 크기로
  useEffect(() => {
    if (menu) {
      rest();
      setHover(null);
    }
  }, [menu, rest]);

  // 막대 위로 화면이 얼마나 남았나 — 모자라면 메뉴·툴팁을 막대 아래로(창의 아래 여백에) 연다
  const roomAbove = window.screenY + DOCK.head - ((window.screen as Screen & { availTop?: number }).availTop ?? 0);
  const tipDir = roomAbove < TIP_ROOM ? "down" : "up";
  const menuDown = roomAbove < MENU_ROOM;

  const updateReady = update.phase === "ready";
  const dl = update.status?.state === "downloading" ? update.status : null;

  const tileStyle = (i: number): CSSProperties => {
    const s = Math.round(DOCK.tile * (scales[i] ?? 1));
    return { width: s, height: s };
  };

  return (
    <div className="fixed inset-0 select-none dark:brightness-125" onMouseMove={onMove} onMouseLeave={onLeave}>
      {/* 막대는 창의 (side, head)에 — electron-widget.ts의 barRect와 같은 자리 */}
      <div className="absolute inset-x-0 flex justify-center" style={{ top: DOCK.head - HIT_PAD }}>
        <div data-hit style={{ padding: HIT_PAD }}>
          <div
            data-in={shown}
            className="ks-dock flex items-end rounded-[19px] ring-1 ring-line-strong"
            style={{ height: DOCK.barH, padding: DOCK.pad }}
          >
            {/* 손잡이 — 누른 채 끌면 메인 프로세스가 커서를 따라 독을 옮긴다(dock:drag-start/end) */}
            <div
              className="h-12 flex items-center justify-center rounded-md text-slate-500 hover:text-slate-300 hover:bg-ink/[0.06] cursor-grab active:cursor-grabbing touch-none"
              style={{ width: DOCK.grip }}
              onPointerDown={(e) => {
                if (e.button !== 0) return;
                e.currentTarget.setPointerCapture(e.pointerId);
                dragging.current = true;
                setMenu(false);
                widgetApi()?.dragStart();
              }}
              onPointerUp={endDrag}
              onPointerCancel={endDrag}
              onLostPointerCapture={endDrag}
            >
              <GripVertical className="w-[18px] h-[18px]" />
            </div>
            {/* ⚙ 메뉴 — 손잡이 옆. 손잡이처럼 커지지 않는 작은 버튼 */}
            <div
              className="relative shrink-0"
              style={{ width: DOCK.gear }}
              onMouseEnter={() => setHover(-1)}
              onMouseLeave={() => setHover((h) => (h === -1 ? null : h))}
            >
              <button
                onClick={() => setMenu((v) => !v)}
                className={`w-full h-12 rounded-md flex items-center justify-center transition-colors ${
                  menu || state.panel === "settings"
                    ? "bg-fill-strong text-slate-200"
                    : "text-slate-500 hover:text-slate-300 hover:bg-ink/[0.06]"
                }`}
                aria-label="메뉴"
              >
                <Settings className="w-[18px] h-[18px]" />
              </button>
              {updateReady && (
                <span className="pointer-events-none absolute top-1 right-0.5 w-2.5 h-2.5 rounded-full bg-blue-400 ring-2 ring-raised" />
              )}
              {hover === -1 && !menu && (
                <span className={`${TOOLTIP[tipDir]} !left-0 !translate-x-0`}>
                  설정
                  <span className={`${TOOLTIP_ARROW[tipDir]} !left-3`} />
                </span>
              )}
              {menu && (
                <div className={`absolute left-0 ${menuDown ? "top-full mt-5" : "bottom-full mb-3"} w-[212px] ks-menu-in rounded-xl bg-raised ring-1 ring-line-strong shadow-[0_6px_20px_rgba(0,0,0,0.35)] light:shadow-[0_6px_20px_rgba(15,23,42,0.16)] p-1.5`}>
                  <MenuItem
                    icon={<Settings2 className="w-[18px] h-[18px]" />}
                    label="설정"
                    onClick={() => {
                      setMenu(false);
                      widgetApi()?.open("settings");
                    }}
                  />
                  <MenuItem
                    icon={<AppWindow className="w-[18px] h-[18px]" />}
                    label="앱으로 전환"
                    onClick={() => {
                      setMenu(false);
                      widgetApi()?.toApp();
                    }}
                  />
                  {/* 다크 / 라이트 — 눌러도 메뉴는 그대로 */}
                  <div className="flex items-center justify-between gap-2 px-3 py-1.5 text-sm text-slate-200">
                    <span>화면 모드</span>
                    <ThemeToggle />
                  </div>
                  {updateReady ? (
                    <MenuItem
                      icon={<RefreshCw className="w-[18px] h-[18px]" />}
                      label="업데이트 — 재시작"
                      tone="update"
                      onClick={() => {
                        setMenu(false);
                        window.electronAPI?.installUpdate().catch(() => {});
                      }}
                    />
                  ) : update.phase === "downloading" ? (
                    <MenuItem
                      icon={<Download className="w-[18px] h-[18px] animate-pulse" />}
                      label={`업데이트 받는 중 ${dl ? dl.percent : 0}%`}
                      disabled
                    />
                  ) : null}
                  <div className="my-1 mx-2 h-px bg-line-strong" />
                  <MenuItem
                    icon={<Power className="w-[18px] h-[18px]" />}
                    label="종료"
                    tone="danger"
                    onClick={() => {
                      setMenu(false);
                      closeApp();
                    }}
                  />
                </div>
              )}
            </div>
            <Separator />

            <div className="flex items-end" style={{ gap: DOCK.gap }}>
              {items.map((m, i) => {
                const Icon = m.icon;
                const active = state.panel === m.id;
                return (
                  <div
                    key={m.id}
                    ref={(el) => {
                      tileRefs.current[i] = el;
                    }}
                    className="relative shrink-0 transition-[width,height] duration-100 ease-out"
                    style={tileStyle(i)}
                    onMouseEnter={() => setHover(i)}
                    onMouseLeave={() => setHover((h) => (h === i ? null : h))}
                  >
                    <button
                      data-accent={m.accent}
                      onClick={(e) => {
                        if (!active) bounce(e.currentTarget.firstElementChild);
                        widgetApi()?.open(m.id);
                      }}
                      style={{ transitionDelay: shown ? `${90 + i * 28}ms` : "0ms" }}
                      className={`ks-dock-tile w-full h-full rounded-[22%] flex items-center justify-center ${
                        active ? ACTIVE_TINT : "hover:bg-ink/[0.06]"
                      }`}
                      aria-label={m.label}
                    >
                      <Icon className="w-[80%] h-[80%]" />
                    </button>
                    {busy.includes(m.id) && (
                      <span className="pointer-events-none absolute -bottom-[6px] left-1/2 -translate-x-1/2 w-1 h-1 rounded-full bg-ink/80 animate-pulse" />
                    )}
                    {hover === i && !menu && (
                      <span className={TOOLTIP[tipDir]}>
                        {m.label}
                        <span className={TOOLTIP_ARROW[tipDir]} />
                      </span>
                    )}
                  </div>
                );
              })}
            </div>

          </div>
        </div>
      </div>
    </div>
  );
}

function Separator() {
  return (
    <div className="h-12 flex items-center justify-center shrink-0" style={{ width: DOCK.sep }}>
      <div className="w-px h-8 bg-line-strong" />
    </div>
  );
}

function MenuItem({
  icon,
  label,
  onClick,
  disabled,
  tone,
}: {
  icon: ReactNode;
  label: string;
  onClick?: () => void;
  disabled?: boolean;
  tone?: "danger" | "update";
}) {
  const color =
    tone === "danger"
      ? "text-slate-300 hover:bg-red-500/15 hover:text-red-400"
      : tone === "update"
      ? "text-blue-300 hover:bg-blue-500/15"
      : "text-slate-200 hover:bg-fill-strong";
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm text-left transition-colors disabled:text-slate-500 disabled:hover:bg-transparent ${color}`}
    >
      <span className="shrink-0 opacity-90">{icon}</span>
      <span className="truncate">{label}</span>
    </button>
  );
}
