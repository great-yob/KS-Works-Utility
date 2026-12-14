import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, NavLink, useLocation, useNavigate } from "react-router-dom";
import { X, Minus, Dock, Settings } from "lucide-react";
import { modules } from "./modules/registry";
import type { AccentColor } from "./modules/types";
import { useUpdate, UpdateModal, UpdatePill } from "./components/UpdateNotice";
import ThemeToggle from "./components/ThemeToggle";
import { useTheme } from "./theme";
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
          <div key={m.id} className={m.id === activeId ? "flex-1 min-h-0 flex flex-col" : "hidden"}>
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

// Active-state classes per accent. Full literal strings so Tailwind keeps them.
const ACCENT_ACTIVE: Record<AccentColor, string> = {
  blue: "bg-blue-500/10 text-blue-400 font-bold border border-blue-500/20 shadow-[0_0_15px_rgba(59,130,246,0.15)]",
  indigo: "bg-indigo-500/10 text-indigo-400 font-bold border border-indigo-500/20 shadow-[0_0_15px_rgba(99,102,241,0.15)]",
  emerald: "bg-emerald-500/10 text-emerald-400 font-bold border border-emerald-500/20 shadow-[0_0_15px_rgba(16,185,129,0.15)]",
  teal: "bg-teal-500/10 text-teal-400 font-bold border border-teal-500/20 shadow-[0_0_15px_rgba(45,212,191,0.18)]",
  amber: "bg-amber-500/10 text-amber-400 font-bold border border-amber-500/20 shadow-[0_0_15px_rgba(245,158,11,0.15)]",
  rose: "bg-rose-500/10 text-rose-400 font-bold border border-rose-500/20 shadow-[0_0_15px_rgba(244,63,94,0.15)]",
};

const INACTIVE = "text-slate-400 hover:text-slate-200 hover:bg-ink/[0.04]";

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
  const showSettingsPanel = panel && ws.panel === "settings";

  // 독에서 고른 모듈로 이동
  useEffect(() => {
    if (panelModule && pathname !== panelModule.path) navigate(panelModule.path);
  }, [panelModule, pathname, navigate]);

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
    <div className="h-screen bg-app text-slate-200 font-sans selection:bg-blue-500/30 overflow-hidden flex flex-row dark:brightness-125">
      {/* Dynamic Background — 라이트는 KS-Proof Reader처럼 번짐 없이 */}
      {!panel && (
        <div className="fixed inset-0 pointer-events-none light:hidden">
          <div className="absolute top-[-10%] left-[-10%] w-[40%] h-[40%] rounded-full bg-blue-600/10 blur-[120px]" />
          <div className="absolute bottom-[-10%] right-[-10%] w-[40%] h-[40%] rounded-full bg-indigo-600/10 blur-[120px]" />
        </div>
      )}

      {/* Sidebar (LNB) */}
      {!panel && (
        <div className="w-52 bg-sidebar border-r border-line backdrop-blur-3xl flex flex-col pt-8 pb-4 relative z-50">
          <div className="px-4 mb-8 draggable">
            <img
              src={theme === "light" ? logoLight : logo}
              alt="utility"
              draggable={false}
              className="w-32 select-none pointer-events-none"
            />
          </div>

          {/* Navigation — driven entirely by the module registry */}
          <div className="flex-1 flex flex-col gap-2 px-3">
            {modules.map((mod) => {
              const Icon = mod.icon;
              return (
                <NavLink
                  key={mod.id}
                  to={mod.path}
                  end={mod.path === "/"}
                  className={({ isActive }) =>
                    `flex items-center gap-2.5 px-3 py-2.5 rounded-xl transition-all duration-300 text-base ${
                      isActive ? ACCENT_ACTIVE[mod.accent] : INACTIVE
                    }`
                  }
                >
                  <Icon className="w-[30px] h-[30px] shrink-0" />
                  <span>{mod.label}</span>
                </NavLink>
              );
            })}
          </div>

          {/* Auto-update reminder while the update dialog is closed */}
          <UpdatePill u={update} />

          <div className="px-4 mt-auto">
            <div className="text-[13px] text-slate-500">© kim daekyung</div>
            <div className="text-[13px] text-slate-600 font-mono mt-1">version {__APP_VERSION__}</div>
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col relative z-10 overflow-hidden">
        {/* Header (Window Controls) */}
        {!panel && (
          <div className="h-14 flex items-center justify-between px-6 draggable border-b border-line bg-header">
            <div className="flex-1 flex items-center">
              {hasWidget() && <WidgetButtons onSettings={() => setSettingsOpen(true)} />}
            </div>
            <div className="flex items-center gap-3 no-drag">
              {/* KS-Proof Reader처럼 창 버튼 왼쪽, 24px 띄워서 */}
              <div className="mr-3 flex">
                <ThemeToggle />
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
        <div className={showSettingsPanel ? "hidden" : "flex-1 overflow-hidden p-4 flex flex-col"}>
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

/** 헤더 왼쪽: [미니 위젯 | ⚙] — 위젯으로 전환 · 위젯 설정 */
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
