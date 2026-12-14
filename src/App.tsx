import { BrowserRouter, NavLink, useRoutes } from "react-router-dom";
import { X, Minus } from "lucide-react";
import { modules } from "./modules/registry";
import type { AccentColor } from "./modules/types";
import { useUpdate, UpdateModal, UpdatePill } from "./components/UpdateNotice";
import ThemeToggle from "./components/ThemeToggle";
import { useTheme } from "./theme";
import logo from "./assets/logo.png";
import logoLight from "./assets/logo-light.png"; // "KS Works" 글자만 진하게(라이트 바탕용)

// Routes derived from the registry. useRoutes (vs <Routes>) is the idiomatic way
// to drive routing from a data array and avoids per-<Route> key typing issues.
function PortalRoutes() {
  return useRoutes(
    modules.map((mod) => ({ path: mod.path, element: <mod.Component /> }))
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
  const update = useUpdate();
  const theme = useTheme();
  return (
    <BrowserRouter>
      <div className="h-screen bg-app text-slate-200 font-sans selection:bg-blue-500/30 overflow-hidden flex flex-row dark:brightness-125">
        {/* Dynamic Background — 라이트는 KS-Proof Reader처럼 번짐 없이 */}
        <div className="fixed inset-0 pointer-events-none light:hidden">
          <div className="absolute top-[-10%] left-[-10%] w-[40%] h-[40%] rounded-full bg-blue-600/10 blur-[120px]" />
          <div className="absolute bottom-[-10%] right-[-10%] w-[40%] h-[40%] rounded-full bg-indigo-600/10 blur-[120px]" />
        </div>

        {/* Sidebar (LNB) */}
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

        {/* Main Content Area */}
        <div className="flex-1 flex flex-col relative z-10 overflow-hidden">
          {/* Header (Window Controls) */}
          <div className="h-14 flex items-center justify-between px-6 draggable border-b border-line bg-header">
            <div className="flex-1"></div>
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

          {/* Page Routing — pages render their own 3-column grid */}
          <div className="flex-1 overflow-hidden p-4 flex flex-col">
            <PortalRoutes />
          </div>
        </div>

        {/* Auto-update dialog — inside the root so it gets its rounded corners and brightness */}
        <UpdateModal u={update} />
      </div>
    </BrowserRouter>
  );
}
