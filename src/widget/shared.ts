/**
 * 미니 위젯 — Electron 메인 프로세스(electron-widget.ts)와 화면(Dock · WidgetSettings · App)이 함께 쓰는 값.
 * React를 import하지 않는다(메인 프로세스 번들에 들어간다). 자세한 설계: docs/modules/widget.md
 */

/** 위젯에 넣을 수 있는 모듈 — src/modules/registry.tsx의 id, 사이드바 순서. 모듈을 더하면 여기에도. */
export const MODULE_IDS = [
  "hwp-image-converter",
  "hwp-merger",
  "cover-maker",
  "hwp-pdf",
  "toc-check",
  "pdf-compressor",
  "image-converter",
] as const;

export type WidgetConfig = {
  /** 항상 위(독과 열린 패널) */
  pinned: boolean;
  /** 독에 놓을 모듈과 그 순서(1개 이상) */
  modules: string[];
  /** 독 창의 왼쪽 위(화면 좌표, DIP). null = 모니터 중앙 하단 */
  position: { x: number; y: number } | null;
};

export const DEFAULT_WIDGET: WidgetConfig = { pinned: true, modules: [...MODULE_IDS], position: null };

/** settings.json의 widget 값을 믿을 수 있는 모양으로(모르는 id·중복 제거, 비면 전부). */
export function normalizeWidget(raw: unknown): WidgetConfig {
  const r = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  const known = new Set<string>(MODULE_IDS);
  const modules = Array.isArray(r.modules)
    ? r.modules.filter((m, i, a): m is string => typeof m === "string" && known.has(m) && a.indexOf(m) === i)
    : [];
  const p = r.position as { x?: unknown; y?: unknown } | null | undefined;
  const position =
    p && typeof p.x === "number" && typeof p.y === "number" && Number.isFinite(p.x) && Number.isFinite(p.y)
      ? { x: Math.round(p.x), y: Math.round(p.y) }
      : null;
  return {
    pinned: typeof r.pinned === "boolean" ? r.pinned : DEFAULT_WIDGET.pinned,
    modules: modules.length ? modules : [...MODULE_IDS],
    position,
  };
}

/** 지금 화면 상태 — 메인 프로세스가 정하고 두 창에 알린다. */
export type WidgetMode = "app" | "widget";
/** 독 위에 열린 것: 모듈 id · 설정 · 없음 */
export type WidgetPanel = string | "settings" | null;
export type WidgetState = { mode: WidgetMode; panel: WidgetPanel };

/**
 * 독 창 치수(px, DIP). 막대(bar) 둘레의 투명 여백은 커진 아이콘·툴팁·⚙ 메뉴가 그려질 자리 —
 * 창 밖에는 그릴 수 없다. 여백은 마우스를 통과시킨다(setIgnoreMouseEvents). 아래 여백(foot)은
 * 화면 아래(작업 표시줄 위·화면 밖)로 나가도 된다 — 보이지 않고 클릭도 통과한다.
 */
export const DOCK = {
  /** 아이콘 칸 */
  tile: 48,
  /** 칸 사이 */
  gap: 6,
  /** 막대 안쪽 여백 */
  pad: 8,
  /** 왼쪽 손잡이(여기를 끌어 옮긴다) */
  grip: 20,
  /** 구분선 한 칸(좌우 여백 포함) */
  sep: 13,
  /** 손잡이 옆 ⚙ 버튼 폭(커지지 않는다) */
  gear: 28,
  /** 막대 높이 = tile + 2 × pad */
  barH: 64,
  /** 막대 위 투명 여백 — ⚙ 메뉴(항목 4~5개)까지 들어가게 */
  head: 240,
  /** 막대 아래 투명 여백 — 막대가 화면 위쪽에 있으면 메뉴·툴팁을 아래로 연다(같은 크기) */
  foot: 240,
  /** 좌우 투명 여백 — 아이콘이 커지며 막대가 넓어질 자리 */
  side: 48,
  /** 처음 자리: 막대와 작업 표시줄 사이 */
  bottom: 12,
  /** 커서 바로 밑 아이콘 배율 */
  magnify: 1.5,
  /** 이 거리(px)까지 이웃 아이콘이 함께 커진다 */
  range: 120,
} as const;

/** 아이콘 n개일 때 쉬는 상태의 막대 폭: 여백 · 손잡이 · ⚙ · 구분선 · 아이콘들 · 여백 */
export function dockBarWidth(n: number) {
  return DOCK.pad * 2 + DOCK.grip + DOCK.gear + DOCK.sep + n * DOCK.tile + (n - 1) * DOCK.gap;
}

export function dockWindowSize(n: number) {
  return {
    width: dockBarWidth(n) + DOCK.side * 2,
    height: DOCK.head + DOCK.barH + DOCK.foot,
  };
}

/** 패널 크기(확대 1 기준). 모듈 = 앱 모드의 본문 영역 그대로(1200×800에서 사이드바 184 · 헤더 56을 뺀 것). */
export const PANEL = {
  module: { width: 1016, height: 744 },
  settings: { width: 480, height: 740 },
} as const;

/** 앱으로 돌아갈 때 막대가 가라앉는 시간(index.css .ks-dock) — 메인 프로세스가 이만큼 기다렸다 독 창을 숨긴다 */
export const DOCK_LEAVE_MS = 180;

/** 막대와 패널 사이 */
export const PANEL_GAP = 8;
