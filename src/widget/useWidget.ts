import { createContext, useContext, useEffect, useState } from "react";
import { normalizeWidget, type WidgetConfig, type WidgetState } from "./shared";

/** 위젯은 Electron 안에서만(브라우저 개발 화면에는 버튼도 숨긴다). */
export const widgetApi = () => window.electronAPI?.widget;
export const hasWidget = () => !!window.electronAPI?.widget;

/** 지금 모드(앱/위젯)와 열린 패널 — 메인 프로세스가 정한다(electron-widget.ts). */
export function useWidgetState(): WidgetState {
  const [state, setState] = useState<WidgetState>({ mode: "app", panel: null });
  useEffect(() => {
    const api = widgetApi();
    if (!api) return;
    const off = api.onState(setState);
    api.getState().then(setState).catch(() => {});
    return off;
  }, []);
  return state;
}

const readConfig = () => normalizeWidget(window.electronAPI?.getSettings?.().widget);

/** 위젯 설정(항상 위 · 모듈과 순서 · 위치) — 어느 창에서 바꾸든 따라온다. */
export function useWidgetConfig(): WidgetConfig {
  const [cfg, setCfg] = useState<WidgetConfig>(readConfig);
  useEffect(() => window.electronAPI?.onSettingsChanged?.((s) => setCfg(normalizeWidget(s?.widget))), []);
  return cfg;
}

// ---- 작업 중인 모듈(독 아이콘 아래 점) -------------------------------------------------------
// 페이지는 자기 id를 모른다 — App이 페이지마다 ModuleIdContext로 감싸 주고, 페이지는 useReportBusy(busy)만 부른다.
export const ModuleIdContext = createContext<string | null>(null);

const busyIds = new Set<string>();
const sendBusy = () => widgetApi()?.setBusy([...busyIds]);

/** 이 모듈이 지금 작업 중인지 알린다(변환·합본·인쇄 등이 도는 동안 true). */
export function useReportBusy(busy: boolean) {
  const id = useContext(ModuleIdContext);
  useEffect(() => {
    if (!id || busy === busyIds.has(id)) return;
    if (busy) busyIds.add(id);
    else busyIds.delete(id);
    sendBusy();
  }, [id, busy]);
  useEffect(
    () => () => {
      if (id && busyIds.delete(id)) sendBusy();
    },
    [id]
  );
}

/** 독 화면: 작업 중인 모듈 id들 */
export function useDockBusy(): string[] {
  const [ids, setIds] = useState<string[]>([]);
  useEffect(() => {
    const api = widgetApi();
    if (!api) return;
    const off = api.onBusy(setIds);
    api.getBusy().then(setIds).catch(() => {});
    return off;
  }, []);
  return ids;
}
