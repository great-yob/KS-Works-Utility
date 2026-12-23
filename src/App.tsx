import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { BrowserRouter, NavLink, useLocation, useNavigate } from "react-router-dom";
import { X, Minus, Dock, Settings } from "lucide-react";
import { modules } from "./modules/registry";
import { useUpdate, UpdateModal, UpdatePill } from "./components/UpdateNotice";
import ThemeToggle from "./components/ThemeToggle";
import { useTheme } from "./theme";
import { pageArrived, withPageTransition } from "./fx";
import { hasWidget, ModuleIdContext, useWidgetState, widgetApi } from "./widget/useWidget";
import { WidgetSettingsModal, WidgetSettingsPanel } from "./widget/WidgetSettings";
import logo from "./assets/logo.png";
import logoLight from "./assets/logo-light.png"; // "KS Works" 글자만 진하게(라이트 바탕용)

/**
 * 한 번 연 모듈 화면은 내리지 않고 숨겨 둔다(keep-alive) — 다른 모듈로 갔다 와도(앱의 사이드바 ·
 * 위젯의 독) 첨부한 파일 · 진행 중인 작업 · 로그가 그대로다. 라우팅은 registry에서 나온다.
 */
function KeepAliveRoutes() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const active = modules.find((m) => m.path === pathname);
  const activeId = (active ?? modules[0]).id;
  const [visited, setVisited] = useState<string[]>(() => [activeId]);
  const shown = visited.includes(activeId) ? visited : [...visited, activeId];

  useEffect(() => {
    if (!active) navigate(modules[0].path, { replace: true }); // 모르는 주소 → 첫 모듈
  }, [active, navigate]);
  useEffect(() => {
    setVisited((v) => (v.includes(activeId) ? v : [...v, activeId]));
  }, [activeId]);

  return (
    <>
      {modules
        .filter((m) => shown.includes(m.id))
        .map((m) => (
          <div key={m.id} data-accent={m.accent} className={m.id === activeId ? "flex-1 min-h-0 flex flex-col" : "hidden"}>
            <ModuleIdContext.Provider value={m.id}>
              <m.Component />
            </ModuleIdContext.Provider>
          </div>
        ))}
    </>
  );
}

const closeApp = async () => {
  try {
    await fetch("/api/close", { method: "POST" });
  } catch (e) {
    console.error(e);
  }
};

const minimizeApp = async () => {
  try {
    await fetch("/api/minimize", { method: "POST" });
  } catch (e) {
    console.error(e);
  }
};

export default function App() {
  return (
    <BrowserRouter>
      <Shell />
    </BrowserRouter>
  );
}

function Shell() {
  const update = useUpdate();
  const theme = useTheme();
  const ws = useWidgetState();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const closeSettings = useCallback(() => setSettingsOpen(false), []);

  // 위젯 모드에서 이 창은 독 위의 '패널' — 헤더 · 사이드바 없이 본문만
  const panel = ws.mode === "widget";
  const panelModule = panel && ws.panel && ws.panel !== "settings" ? modules.find((m) => m.id === ws.panel) : undefined;
  // 접히는 동안(panel = null) 창은 아직 보인다 — 옅어지는 화면이 다른 화면으로 바뀌지 않게 마지막 것을 그대로 둔다
  const lastPanel = useRef(ws.panel);
  if (ws.panel) lastPanel.current = ws.panel;
  const showSettingsPanel = panel && (ws.panel ?? lastPanel.current) === "settings";

  // 독에서 고른 모듈로 이동 — 모듈이 열려 있었으면(모듈 → 모듈) 앱과 같은 전환 효과로
  const prevPanel = useRef(ws.panel);
  useEffect(() => {
    const from = prevPanel.current;
    prevPanel.current = ws.panel;
    if (!panelModule || pathname === panelModule.path) return;
    const go = () => navigate(panelModule.path);
    if (from && from !== "settings") withPageTransition(go);
    else go();
  }, [ws.panel, panelModule, pathname, navigate]);
  useLayoutEffect(pageArrived, [pathname]);

  // 새 상태가 그려졌다고 메인 프로세스에 알린다 → 그때 창을 보인다(앞 화면이 번쩍이지 않게)
  const ready = !panelModule || pathname === panelModule.path;
  useEffect(() => {
    if (!ready) return;
    const t = window.setTimeout(() => widgetApi()?.rendered(), 16);
    return () => window.clearTimeout(t);
  }, [ready, ws.mode, ws.panel]);

  // 패널에서 Esc = 접기(드롭다운 등이 먼저 쓴 Esc는 그대로 둔다)
  useEffect(() => {
    if (!panel) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) widgetApi()?.fold();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [panel]);

  // 위젯으로 가면 앱 모드의 설정 모달은 닫는다
  useEffect(() => {
    if (panel) setSettingsOpen(false);
  }, [panel]);

  return (
    <div className={`h-screen ${panel ? "bg-app" : "bg-chrome"} text-slate-200 font-sans selection:bg-blue-500/30 overflow-hidden flex flex-row dark:brightness-125`}>
      {/* Sidebar (LNB) */}
      {!panel && (
        <div className="w-46 shrink-0 flex flex-col pt-7 pb-4 relative z-50">
          <div className="px-5 mb-7 draggable">
            <img
              src={theme === "light" ? logoLight : logo}
              alt="utility"
              draggable={false}
              className="w-27 select-none pointer-events-none"
            />
          </div>

          {/* Navigation — driven entirely by the module registry */}
          <Nav pathname={pathname} />

          {/* Auto-update reminder while the update dialog is closed */}
          <UpdatePill u={update} />

          <div className="px-5 mt-auto">
            <div className="text-[13px] text-slate-500">© kim daekyung</div>
            <div className="text-[13px] text-slate-600 font-mono mt-1">version {__APP_VERSION__}</div>
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col relative z-10 overflow-hidden">
        {/* Header (Window Controls) */}
        {!panel && (
          <div className="h-14 shrink-0 flex items-center justify-end pl-4 pr-5 draggable">
            <div className="flex items-center gap-3 no-drag">
              {/* [테마][미니 위젯 | ⚙] — 창 버튼과는 24px 띄워서 */}
              <div className="mr-3 flex items-center gap-3">
                <ThemeToggle />
                {hasWidget() && <WidgetButtons onSettings={() => setSettingsOpen(true)} />}
              </div>
              <button
                onClick={minimizeApp}
                className="w-7 h-7 rounded-full flex items-center justify-center bg-fill hover:bg-fill-strong text-slate-400 transition-colors"
                title="최소화"
              >
                <Minus className="w-[18px] h-[18px]" />
              </button>
              <button
                onClick={closeApp}
                className="w-7 h-7 rounded-full flex items-center justify-center bg-fill hover:bg-red-500/20 text-slate-400 hover:text-red-400 transition-colors"
                title="닫기"
              >
                <X className="w-[18px] h-[18px]" />
              </button>
            </div>
          </div>
        )}

        {/* Page Routing — pages render their own 3-column grid. 위젯 설정 패널일 때는 숨겨 둔다(작업은 계속). */}
        <div className={showSettingsPanel ? "hidden" : `flex-1 overflow-hidden flex flex-col ${panel ? "p-4" : "ks-canvas p-4"}`}>
          <KeepAliveRoutes />
        </div>
        {showSettingsPanel && (
          <div className="flex-1 min-h-0">
            <WidgetSettingsPanel />
          </div>
        )}
      </div>

      {/* Auto-update dialog — inside the root so it gets its brightness. 위젯에서는 독의 ⚙가 알린다. */}
      {!panel && <UpdateModal u={update} />}
      {!panel && <WidgetSettingsModal open={settingsOpen} onClose={closeSettings} />}
    </div>
  );
}

/** 사이드바 메뉴 — 고른 표시(뒤판)는 하나뿐이고, 모듈을 바꾸면 새 자리로 미끄러지며 그 모듈 색으로 바뀐다. */
function Nav({ pathname }: { pathname: string }) {
  const navigate = useNavigate();
  const list = useRef<HTMLDivElement>(null);
  const active = modules.find((m) => m.path === pathname) ?? modules[0];
  const [at, setAt] = useState<{ y: number; h: number } | null>(null);
  useLayoutEffect(() => {
    const el = list.current?.querySelector<HTMLElement>(`[data-id="${active.id}"]`);
    if (el) setAt({ y: el.offsetTop, h: el.offsetHeight });
  }, [active.id]);
  return (
    <div ref={list} className="relative flex-1 flex flex-col gap-1 px-3">
      {at && (
        <span
          data-accent={active.accent}
          className="ks-opt absolute left-3 right-3 top-0 !transition-all !duration-[320ms] ease-[var(--ease-out)]"
          data-on="true"
          style={{ height: at.h, transform: `translateY(${at.y}px)` }}
        />
      )}
      {modules.map((mod) => {
        const Icon = mod.icon;
        return (
          <NavLink
            key={mod.id}
            data-id={mod.id}
            data-accent={mod.accent}
            to={mod.path}
            end={mod.path === "/"}
            draggable={false}
            onClick={(e) => {
              e.preventDefault();
              if (mod.path !== pathname) withPageTransition(() => navigate(mod.path));
            }}
            className={({ isActive }) =>
              `group relative h-[50px] shrink-0 flex items-center gap-2.5 px-3 rounded-[11px] transition-colors duration-200 text-base ${
                isActive ? "text-mod-label font-bold" : "text-slate-400 hover:text-slate-200 hover:bg-ink/[0.05]"
              }`
            }
          >
            <Icon className="w-[30px] h-[30px] shrink-0 transition-transform duration-300 ease-[var(--ease-spring)] group-hover:scale-110" />
            <span>{mod.label}</span>
          </NavLink>
        );
      })}
    </div>
  );
}

/** 헤더 오른쪽, 테마 스위치 옆: [미니 위젯 | ⚙] — 위젯으로 전환 · 위젯 설정 */
function WidgetButtons({ onSettings }: { onSettings: () => void }) {
  return (
    <div className="no-drag flex items-center h-8 rounded-full bg-fill border border-line overflow-hidden">
      <button
        onClick={() => widgetApi()?.enter()}
        className="h-full flex items-center gap-1.5 pl-3 pr-2.5 text-sm text-slate-300 hover:text-slate-100 hover:bg-fill-strong transition-colors"
        title="독처럼 작은 아이콘 막대로 바꿉니다"
      >
        <Dock className="w-4 h-4" />
        미니 위젯
      </button>
      <div className="w-px h-4 bg-line-strong" />
      <button
        onClick={onSettings}
        className="h-full flex items-center justify-center pl-2 pr-2.5 text-slate-400 hover:text-slate-100 hover:bg-fill-strong transition-colors"
        title="미니 위젯 설정"
      >
        <Settings className="w-4 h-4" />
      </button>
    </div>
  );
}
