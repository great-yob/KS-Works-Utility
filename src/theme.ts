import { useSyncExternalStore } from "react";

/**
 * 라이트/다크 테마 — <html data-theme="dark|light">에 붙이고, 색은 src/index.css가 바꾼다.
 *
 * 저장: Electron에서는 userData의 settings.json(electronAPI.getSettings/setSettings). localStorage는 못 쓴다 —
 * 배포판 서버가 실행마다 무작위 포트로 떠서 페이지의 origin(= localStorage)이 매번 바뀌기 때문.
 * 브라우저 개발(npm run dev, 포트 3000 고정)에서는 localStorage로 대신한다.
 * 주소의 ?theme=light|dark는 저장하지 않고 그 화면에만 적용된다(화면 캡처 검증용).
 */
export type Theme = "dark" | "light";

const DEFAULT_THEME: Theme = "dark";
const LOCAL_KEY = "ksworks-theme";
const isTheme = (v: unknown): v is Theme => v === "dark" || v === "light";

function initialTheme(): Theme {
  try {
    const q = new URLSearchParams(window.location.search).get("theme");
    if (isTheme(q)) return q;
  } catch {
    /* 주소를 못 읽어도 저장값으로 */
  }
  const api = window.electronAPI;
  if (api?.getSettings) {
    try {
      const t = api.getSettings().theme;
      return isTheme(t) ? t : DEFAULT_THEME;
    } catch {
      return DEFAULT_THEME;
    }
  }
  try {
    const t = window.localStorage.getItem(LOCAL_KEY);
    if (isTheme(t)) return t;
  } catch {
    /* 저장소를 못 쓰는 환경 */
  }
  return DEFAULT_THEME;
}

let current: Theme = initialTheme();
let switchTimer = 0;
const listeners = new Set<() => void>();

/** 첫 그리기 전에 한 번(main.tsx) — 테마가 바뀌며 번쩍이지 않게. */
export function applyInitialTheme() {
  document.documentElement.dataset.theme = current;
}

export function getTheme(): Theme {
  return current;
}

export function setTheme(next: Theme) {
  apply(next, true);
}

function apply(next: Theme, persist: boolean) {
  if (next === current) return;
  current = next;
  const html = document.documentElement;
  // 바꾸는 순간만 색 전환 애니메이션(index.css의 .theme-switching)
  html.classList.add("theme-switching");
  html.dataset.theme = next;
  window.clearTimeout(switchTimer);
  switchTimer = window.setTimeout(() => html.classList.remove("theme-switching"), 450);

  const api = window.electronAPI;
  if (!persist) {
    /* 다른 창이 이미 저장함 */
  } else if (api?.setSettings) {
    api.setSettings({ theme: next }).catch((e) => console.error("테마 저장 실패", e));
  } else {
    try {
      window.localStorage.setItem(LOCAL_KEY, next);
    } catch {
      /* 저장 못 해도 이번 실행에는 적용됨 */
    }
  }
  listeners.forEach((l) => l());
}

// 다른 창(앱 ↔ 위젯의 독)에서 바꾼 테마를 따라간다.
window.electronAPI?.onSettingsChanged?.((s) => {
  if (isTheme(s?.theme)) apply(s.theme, false);
});

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, getTheme);
}
