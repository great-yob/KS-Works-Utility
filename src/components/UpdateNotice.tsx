import { useEffect, useState } from "react";
import { Download, RefreshCw, CheckCircle2, AlertTriangle, Loader2 } from "lucide-react";

/**
 * Auto-update UI. The main process downloads a new version by itself
 * (electron-updater, autoDownload) and pushes its state over `update:status`.
 *
 * - `UpdateModal` pops up as soon as a new version is found, shows the download
 *   gauge and, once downloaded, a 재시작 button. Staff kept using the old version
 *   when this was only a small sidebar button, so it is a modal now.
 * - Closing it ("나중에") is allowed — a conversion may be running. A modal closed
 *   during the download opens again when the download is done; after that the
 *   sidebar `UpdatePill` stays as a reminder (click → modal again), and the app
 *   installs the update by itself when it is closed (autoInstallOnAppQuit).
 *
 * Both render nothing in a plain browser (dev / no electronAPI).
 */

type Phase = "downloading" | "ready" | "error";

export interface UpdateState {
  phase: Phase | null;
  status: UpdateStatus | null;
  /** Version / notes of the update, kept across events. */
  info: UpdateInfo | null;
  open: boolean;
  setOpen: (open: boolean) => void;
}

export function useUpdate(): UpdateState {
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  const [phase, setPhase] = useState<Phase | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const api = window.electronAPI;
    if (!api?.onUpdateStatus) return;
    const apply = (s: UpdateStatus | null) => {
      if (!s) return;
      setStatus(s);
      if (s.state === "available" || s.state === "downloading") {
        setInfo({ version: s.version, current: s.current, notes: s.notes });
        setPhase((p) => {
          if (p === null || p === "error") setOpen(true); // first sight of this update
          return "downloading";
        });
      } else if (s.state === "downloaded") {
        setInfo({ version: s.version, current: s.current, notes: s.notes });
        setPhase((p) => {
          if (p !== "ready") setOpen(true); // done → always show it once
          return "ready";
        });
      } else if (s.state === "error") {
        // Only a failed download matters to staff; a failed check (offline) stays silent.
        setPhase((p) => (p === "downloading" ? "error" : p));
      }
    };
    const off = api.onUpdateStatus(apply);
    api.getUpdateStatus?.().then(apply).catch(() => {});
    return off;
  }, []);

  return { phase, status, info, open, setOpen };
}

const MB = 1024 * 1024;
const mb = (n: number) => (n / MB).toFixed(1);

export function UpdateModal({ u }: { u: UpdateState }) {
  const [restarting, setRestarting] = useState(false);
  if (!u.open || !u.phase || !u.info) return null;

  const { phase, status, info } = u;
  const dl = status?.state === "downloading" ? status : null;
  const pct = phase === "ready" ? 100 : dl ? Math.min(99, dl.percent) : 0;
  const notes = info.notes ? info.notes.split("\n") : [];

  const restart = () => {
    setRestarting(true);
    window.electronAPI?.installUpdate().catch(() => setRestarting(false));
  };

  return (
    <div className="ks-modal-bg fixed inset-0 z-[200] flex items-center justify-center bg-black/60 backdrop-blur-sm no-drag">
      <div className="ks-modal w-[440px] rounded-2xl border border-line-strong bg-raised p-6">
        {/* Title */}
        <div className="flex items-center gap-3 mb-4">
          <div
            className={`w-11 h-11 rounded-xl flex items-center justify-center shrink-0 ${
              phase === "ready"
                ? "bg-emerald-500/15 text-emerald-400"
                : phase === "error"
                ? "bg-amber-500/15 text-amber-400"
                : "bg-blue-500/15 text-blue-400"
            }`}
          >
            {phase === "ready" ? (
              <CheckCircle2 className="w-6 h-6" />
            ) : phase === "error" ? (
              <AlertTriangle className="w-6 h-6" />
            ) : (
              <Download className="w-6 h-6" />
            )}
          </div>
          <div className="min-w-0">
            <div className="text-[17px] font-bold text-slate-100">
              {phase === "ready"
                ? "업데이트 준비 완료"
                : phase === "error"
                ? "업데이트를 받지 못했습니다"
                : "새 버전 업데이트"}
            </div>
            <div className="text-sm text-slate-400 font-mono">
              v{info.current} → <span className="text-slate-200">v{info.version}</span>
            </div>
          </div>
        </div>

        {/* What's new */}
        {notes.length > 0 && phase !== "error" && (
          <ul className="mb-4 max-h-36 overflow-y-auto rounded-xl bg-ink/[0.03] border border-line px-4 py-3 space-y-1">
            {notes.map((n, i) => (
              <li key={i} className="text-sm text-slate-300 leading-snug flex gap-2">
                <span className="text-slate-500">•</span>
                <span>{n}</span>
              </li>
            ))}
          </ul>
        )}

        {/* Gauge */}
        {phase !== "error" ? (
          <div className="mb-5">
            <div className="flex items-baseline justify-between text-sm mb-1.5">
              <span className={phase === "ready" ? "text-emerald-300" : "text-slate-300"}>
                {phase === "ready" ? "다운로드 완료" : dl ? "다운로드 중" : "다운로드 준비 중"}
              </span>
              <span className="font-mono text-slate-200">{pct}%</span>
            </div>
            <div className="h-2.5 rounded-full bg-fill-strong overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-300 ${
                  phase === "ready" ? "bg-emerald-400" : dl ? "bg-blue-400" : "bg-blue-400/60 animate-pulse"
                }`}
                style={{ width: `${dl || phase === "ready" ? pct : 100}%` }}
              />
            </div>
            {phase !== "ready" && (
              <div className="mt-1.5 text-[13px] text-slate-500 font-mono h-5">
                {dl && dl.total > 0 && (
                  <>
                    {mb(dl.transferred)} / {mb(dl.total)} MB
                    {dl.bytesPerSecond > 0 && ` · ${mb(dl.bytesPerSecond)} MB/s`}
                  </>
                )}
              </div>
            )}
            <div className={`text-sm text-slate-400 ${phase === "ready" ? "mt-3" : "mt-1"}`}>
              {phase === "ready"
                ? "재시작하면 새 버전으로 바뀝니다. 진행 중인 작업이 있으면 끝난 뒤 재시작하세요."
                : "받는 동안 계속 작업할 수 있습니다. 다 받으면 재시작 버튼이 켜집니다."}
            </div>
          </div>
        ) : (
          <div className="mb-5 text-sm text-slate-400">
            인터넷 연결을 확인해 주세요. 앱을 다시 실행하면 다시 받습니다.
          </div>
        )}

        {/* Buttons */}
        <div className="flex items-center justify-end gap-2">
          <button
            onClick={() => u.setOpen(false)}
            disabled={restarting}
            className="px-4 py-2.5 rounded-xl text-sm text-slate-300 bg-fill hover:bg-fill-strong transition-colors disabled:opacity-40"
            title={phase === "ready" ? "앱을 닫을 때 자동으로 설치됩니다" : undefined}
          >
            {phase === "error" ? "닫기" : phase === "ready" ? "나중에" : "닫고 계속 받기"}
          </button>
          {phase !== "error" && (
            <button
              onClick={restart}
              disabled={phase !== "ready" || restarting}
              className="px-5 py-2.5 rounded-xl text-sm font-bold flex items-center gap-2 transition-colors bg-emerald-500 text-[#0d1a14] hover:bg-emerald-400 disabled:bg-fill-strong disabled:text-slate-500"
            >
              {restarting ? (
                <Loader2 className="w-[18px] h-[18px] animate-spin" />
              ) : (
                <RefreshCw className="w-[18px] h-[18px]" />
              )}
              {restarting ? "재시작 중…" : "지금 재시작"}
            </button>
          )}
        </div>
        {phase === "ready" && (
          <div className="mt-3 text-right text-[13px] text-slate-500">
            나중에 하면 앱을 닫을 때 자동으로 설치됩니다.
          </div>
        )}
      </div>
    </div>
  );
}

/** Sidebar reminder while the modal is closed: download progress or 재시작. */
export function UpdatePill({ u }: { u: UpdateState }) {
  if (u.open || !u.phase || u.phase === "error" || !u.info) return null;
  const dl = u.status?.state === "downloading" ? u.status : null;
  const ready = u.phase === "ready";
  return (
    <button
      onClick={() => u.setOpen(true)}
      className={`mt-2 mb-3 mx-3 px-3 py-2.5 rounded-xl border text-left transition-colors no-drag ${
        ready
          ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-300 hover:bg-emerald-500/20"
          : "bg-ink/[0.03] border-line text-slate-400 hover:bg-ink/[0.06]"
      }`}
      title={`v${u.info.version}`}
    >
      <div className="flex items-center gap-2 text-sm font-medium">
        {ready ? <RefreshCw className="w-4 h-4 shrink-0" /> : <Download className="w-4 h-4 shrink-0 animate-pulse" />}
        <span className="whitespace-nowrap">{ready ? "업데이트 재시작" : `업데이트 ${dl ? dl.percent : 0}%`}</span>
      </div>
      {!ready && (
        <div className="h-1 mt-1.5 rounded-full bg-fill-strong overflow-hidden">
          <div className="h-full bg-blue-400 transition-all duration-300" style={{ width: `${dl ? dl.percent : 0}%` }} />
        </div>
      )}
    </button>
  );
}
