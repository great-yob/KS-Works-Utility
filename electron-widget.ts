import { app, BrowserWindow, ipcMain, powerMonitor, screen, systemPreferences, type Rectangle } from 'electron';
import {
  DOCK,
  DOCK_LEAVE_MS,
  PANEL,
  PANEL_GAP,
  dockWindowSize,
  normalizeWidget,
  type WidgetConfig,
  type WidgetPanel,
  type WidgetState,
} from './src/widget/shared';

/**
 * 미니 위젯(맥 Dock 같은 아이콘 막대) — 창 두 개로 만든다. 설계: docs/modules/widget.md
 *  - 독 창(여기서 만든다): 작은 투명 창, 작업 표시줄 없음, 항상 위(설정). 막대 둘레의 투명 여백은
 *    마우스를 통과시키고(setIgnoreMouseEvents + forward), 화면이 막대 위에 올 때만 받는다(dock:interactive).
 *    parent = 본체 창 → 독이 늘 패널 위에 있다(툴팁·⚙ 메뉴가 패널에 가리지 않게).
 *  - 본체 창(앱 모드의 그 창)을 '패널'로 다시 쓴다: 헤더·사이드바를 숨긴 본문만, 독 막대 바로 위에.
 *    같은 창·같은 화면이라 앱으로 돌아가도 진행 중인 작업과 로그가 그대로다.
 * 상태(mode·panel)는 여기서 정하고 두 창에 'widget:state'로 알린다.
 */

type Deps = {
  /** 앱 창(= 패널) */
  main: BrowserWindow;
  /** 페이지 주소(http://localhost:port) */
  url: string;
  preload: string;
  /** 앱 모드의 크기·확대(작은 화면에서 줄인 값) */
  appSize: { width: number; height: number };
  appZoom: number;
  readSettings: () => Record<string, unknown>;
  writeSettings: (patch: Record<string, unknown>) => void;
  /** 설정이 바뀌었음을 모든 창에 알림 */
  broadcastSettings: () => void;
};

/**
 * Window placement that keeps the size it is given.
 *  - The app window (frameless, NOT transparent → it has the resize frame that gives the native
 *    shadow) has invisible 8px borders left/right/bottom: its page is 16×8 smaller than its window
 *    bounds. So the panel is placed by CONTENT bounds (= what the user sees).
 *  - On Windows, setBounds/setContentBounds on a NON-resizable window shrinks it by that frame
 *    (measured, Electron 42: 992×744 → page 976×736). Resizable for that one call, it is exact.
 * The dock (transparent, no frame) has page = window, so plain bounds are its content bounds too.
 */
function placeExact(win: BrowserWindow, b: Rectangle) {
  const fixed = !win.isResizable();
  if (fixed) win.setResizable(true);
  win.setContentBounds(b);
  if (fixed) win.setResizable(false);
}

export function setupWidget(d: Deps) {
  const { main } = d;
  let state: WidgetState = { mode: 'app', panel: null };
  let dock: BrowserWindow | null = null;
  let appPos: { x: number; y: number } | null = null;
  let busy: string[] = [];
  let quitting = false;
  let renderTimer: NodeJS.Timeout | undefined;
  let waitingRender = false;

  app.on('before-quit', () => { quitting = true; });
  // 위젯 모드에서 패널을 Alt+F4로 닫으면 창이 없어진다(독 아이콘을 다시 누를 창이 없다) — 접기로 바꾼다.
  // 앱 종료(/api/close → app.quit)는 그대로.
  main.on('close', (e) => {
    if (!quitting && state.mode === 'widget') {
      e.preventDefault();
      fold();
    }
  });

  const config = (): WidgetConfig => normalizeWidget(d.readSettings().widget);
  const saveWidget = (patch: Partial<WidgetConfig>) => d.writeSettings({ widget: { ...config(), ...patch } });

  const sendState = () => {
    for (const w of [main, dock]) if (w && !w.isDestroyed()) w.webContents.send('widget:state', state);
  };

  // ---- 화면 크기 지키기 ----------------------------------------------------------------------
  // 화면(페이지)은 설계 크기(앱 1200×800, 패널 1016×744 × 확대)에서만 줄바꿈이 맞다. 그런데 Windows는 이 창
  // (테두리 없음 + 불투명 → 보이지 않는 8px 크기 조절 테두리)을 여러 경로에서 창 크기 기준으로 다시 놓아
  // 화면이 16×8씩 줄어든다: 처음 만들 때, 최소화→복원(1200×800 → 1184×792 → 1168×784, 측정), 그리고
  // v1.4.9 설치본에서 경로를 모르는 또 하나(측정: 창 1200×800 · 화면 1184×792). 경로마다 막던 것을 그만두고
  // 크기가 바뀌거나 보일 때마다 같은 검사를 한다:
  //  1) 설계 크기가 아니면 제 크기로 다시 놓는다(자리는 그대로).
  //  2) 그래도 다르면 화면 확대를 실제 크기에 맞춘다 — 페이지는 늘 설계 크기로 그려져 글자가 밀리지 않는다.
  // 이 창은 사용자가 크기를 바꿀 수 없으니(resizable: false) 크기 변화는 모두 우리 것 아니면 Windows 것이다.
  const target = (): { bounds: Rectangle; zoom: number } | null => {
    const cb = main.getContentBounds();
    if (state.mode === 'app') return { bounds: { x: cb.x, y: cb.y, ...d.appSize }, zoom: d.appZoom };
    if (state.panel) return panelLayout(state.panel);
    return null;
  };
  // 배율 125·150%에서는 DIP 반올림으로 1px 어긋날 수 있다 — 1px까지는 맞은 것으로, 다시 놓기는 0.5초에 한 번
  // (놓기가 또 resize를 부르므로, 끝내 안 맞는 경우 끝없이 다시 놓지 않게).
  const off = (a: number, b: number) => Math.abs(a - b) > 1;
  let lastPlace = 0;
  const keepSize = () => {
    if (main.isDestroyed() || main.isMinimized() || !main.isVisible()) return;
    if (fx) return keepSizeSoon(); // 움직이는 중에는 자리를 건드리지 않고, 끝난 뒤에 본다
    const t = target();
    if (!t) return;
    let cb = main.getContentBounds();
    const wrong = () => off(cb.width, t.bounds.width) || off(cb.height, t.bounds.height);
    if (wrong() && Date.now() - lastPlace > 500) {
      lastPlace = Date.now();
      placeExact(main, t.bounds);
      cb = main.getContentBounds();
    }
    const zoom = wrong() ? t.zoom * Math.min(cb.width / t.bounds.width, cb.height / t.bounds.height) : t.zoom;
    if (Math.abs(main.webContents.getZoomFactor() - zoom) > 0.0005) main.webContents.setZoomFactor(zoom);
  };
  let keepTimer: NodeJS.Timeout | undefined;
  const keepSizeSoon = () => {
    clearTimeout(keepTimer);
    keepTimer = setTimeout(keepSize, 30);
  };
  main.on('restore', keepSize);
  main.on('show', keepSizeSoon);
  main.on('resize', keepSizeSoon);

  // ---- 독 위치 -----------------------------------------------------------------------
  const barRect = (b: Rectangle): Rectangle => ({
    x: b.x + DOCK.side, y: b.y + DOCK.head, width: b.width - DOCK.side * 2, height: DOCK.barH,
  });
  // 막대가 어느 모니터의 작업 영역 안에 충분히(40px) 보이는지 — 모니터를 뺐을 때 엉뚱한 곳에 남지 않게
  const barVisible = (b: Rectangle) => {
    const r = barRect(b);
    return screen.getAllDisplays().some(({ workArea: a }) =>
      Math.min(r.x + r.width, a.x + a.width) - Math.max(r.x, a.x) >= 40 &&
      Math.min(r.y + r.height, a.y + a.height) - Math.max(r.y, a.y) >= 20);
  };
  const defaultDockBounds = (n: number, display = screen.getPrimaryDisplay()): Rectangle => {
    const size = dockWindowSize(n);
    const a = display.workArea;
    // 막대 아래가 작업 영역 아래에서 DOCK.bottom 위 — 창의 아래 여백(foot)은 작업 표시줄 위·화면 밖으로 나간다
    const y = a.y + a.height - DOCK.bottom - DOCK.barH - DOCK.head;
    return { x: Math.round(a.x + (a.width - size.width) / 2), y, ...size };
  };
  const dockBounds = (cfg: WidgetConfig): Rectangle => {
    if (cfg.position) {
      const b = { ...cfg.position, ...dockWindowSize(cfg.modules.length) };
      if (barVisible(b)) return b;
    }
    return defaultDockBounds(cfg.modules.length);
  };

  // ---- 패널 위치·확대 ---------------------------------------------------------------------
  // 막대 위(자리가 모자라고 아래가 더 넓으면 아래)에, 막대 가운데에 맞춰. 높이가 모자라면 확대를 줄인다.
  const panelLayout = (panel: WidgetPanel) => {
    const base = panel === 'settings' ? PANEL.settings : PANEL.module;
    const db = dock && !dock.isDestroyed() ? dock.getBounds() : dockBounds(config());
    const bar = barRect(db);
    const a = screen.getDisplayMatching(bar).workArea;
    const above = bar.y - PANEL_GAP - a.y;
    const below = a.y + a.height - (bar.y + bar.height + PANEL_GAP);
    const useAbove = above >= base.height || above >= below;
    const space = Math.max(0, useAbove ? above : below);
    const zoom = Math.max(0.5, Math.min(1, space / base.height, (a.width - 16) / base.width));
    const width = Math.round(base.width * zoom);
    const height = Math.round(base.height * zoom);
    const cx = bar.x + bar.width / 2;
    const x = Math.round(Math.min(Math.max(cx - width / 2, a.x), a.x + a.width - width));
    const y = useAbove ? bar.y - PANEL_GAP - height : bar.y + bar.height + PANEL_GAP;
    return { bounds: { x, y, width, height }, zoom };
  };
  const placePanel = () => {
    const { bounds, zoom } = panelLayout(state.panel);
    const cb = main.getContentBounds();
    if (Math.abs(main.webContents.getZoomFactor() - zoom) > 0.001) main.webContents.setZoomFactor(zoom);
    else if (cb.width === bounds.width && cb.height === bounds.height) {
      // 크기가 그대로면 옮기기만(끄는 동안 초당 수십 번 — 그동안은 크기 고정이 풀려 있다, 아래 dock 'move')
      if (cb.x !== bounds.x || cb.y !== bounds.y) {
        const wb = main.getBounds();
        main.setPosition(bounds.x - (cb.x - wb.x), bounds.y - (cb.y - wb.y));
      }
      return;
    }
    placeExact(main, bounds);
  };

  // ---- 창이 나타나고 사라지는 효과 ------------------------------------------------------------
  // 창 자체의 투명도(setOpacity)와 세로 자리만 움직인다 — 크기를 움직이면 페이지가 매번 다시 배치된다.
  // 한 번에 하나만: 새 효과는 앞 효과를 지금 투명도에서 이어받는다(여는 중에 접어도 튀지 않게).
  let fx: { timer: NodeJS.Timeout; settle: () => void } | null = null;
  let level = 1; // 지금 투명도(0~1)
  const setLevel = (v: number) => {
    level = v;
    if (!main.isDestroyed()) main.setOpacity(v);
  };
  /** 도는 효과를 멈추고 창을 제자리에 둔다(투명도는 그대로). 뒤처리(done)는 부르지 않는다. */
  const stopFx = () => {
    if (!fx) return;
    clearInterval(fx.timer);
    fx.settle();
    fx = null;
  };
  /** 투명도를 to까지, 세로로 rise px 아래에서 올라오며(나타남) 또는 아래로 내려가며(사라짐 → 숨긴다). */
  const fade = (to: 0 | 1, ms: number, rise: number, done?: () => void) => {
    stopFx();
    const from = level;
    const home = main.getPosition();
    // 크기 고정(resizable: false) 창은 setPosition 한 번마다 테두리만큼(16×8) 줄어든다 — 효과가 도는 동안 창이 눈에
    // 보이게 작아지다 끝에 튀었다(화면을 찍어 확인). 도는 동안만 풀어 두면 크기가 그대로다(placeExact와 같은 까닭).
    main.setResizable(true);
    const settle = () => {
      if (main.isDestroyed()) return;
      main.setPosition(home[0], home[1]);
      main.setResizable(false);
    };
    if (!systemPreferences.getAnimationSettings().shouldRenderRichAnimation) ms = 0; // Windows의 '애니메이션 효과' 끔
    const t0 = Date.now();
    let lastDy = 0;
    const step = () => {
      if (main.isDestroyed()) { stopFx(); return; }
      const t = ms ? Math.min(1, (Date.now() - t0) / ms) : 1;
      const k = to ? 1 - (1 - t) ** 3 : t * t; // 나타날 때는 빠르게 와서 멎고, 사라질 때는 점점 빨리
      setLevel(from + (to - from) * k);
      const dy = Math.round(rise * (to ? 1 - k : k));
      if (dy !== lastDy) main.setPosition(home[0], home[1] + dy);
      lastDy = dy;
      if (t < 1) return;
      if (fx) clearInterval(fx.timer);
      fx = null;
      if (!to) main.hide();
      settle(); // done보다 먼저 — done이 창을 새 자리(설정 패널 등)에 놓으면 그 자리가 남아야 한다
      done?.();
    };
    fx = { timer: setInterval(step, 8), settle };
    step();
  };
  /** 옅어지며 숨는다. 안 보이면 바로 다음으로. */
  const vanish = (ms: number, then?: () => void) => {
    if (main.isVisible()) return fade(0, ms, 12, then);
    stopFx();
    then?.();
  };

  // 화면이 새 상태로 그려진 뒤에 보인다(앞 패널이 번쩍이지 않게) — 'widget:rendered'가 안 오면 0.4초 뒤에.
  const reveal = () => {
    waitingRender = false;
    clearTimeout(renderTimer);
    if (main.isDestroyed()) return;
    if (state.mode === 'app' || state.panel) {
      const appearing = !main.isVisible() || level < 1; // 모듈 → 모듈(이미 보임)은 페이지 안의 전환 효과만
      if (!main.isVisible()) setLevel(0);
      main.show();
      // 한 번도 보인 적 없는 창에 건 '항상 위'는 show에서 풀린다(측정: 위젯 모드로 시작한 뒤 첫 패널) — 보인 뒤에 다시.
      if (state.mode === 'widget') main.setAlwaysOnTop(config().pinned);
      main.focus();
      if (appearing) fade(1, state.mode === 'app' ? 240 : 210, 16);
    }
  };
  const showWhenRendered = () => {
    waitingRender = true;
    clearTimeout(renderTimer);
    renderTimer = setTimeout(reveal, 400);
  };

  // ---- 독 창 ------------------------------------------------------------------------------
  const createDock = () => {
    const cfg = config();
    const b = dockBounds(cfg);
    dock = new BrowserWindow({
      ...b,
      frame: false,
      transparent: true,
      resizable: false,
      maximizable: false,
      minimizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      hasShadow: false,
      show: false,
      parent: main,
      alwaysOnTop: cfg.pinned,
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        backgroundThrottling: false,
        preload: d.preload,
      },
    });
    dock.setIgnoreMouseEvents(true, { forward: true });
    interactive = false;
    // 127.0.0.1, not localhost: Chromium keeps the page zoom per HOST, so the panel's zoom (setZoomFactor on the
    // app window) would also shrink the dock page, which must stay at 1.
    dock.loadURL(`${d.url.replace('//localhost', '//127.0.0.1')}/?view=dock`);
    dock.webContents.on('did-finish-load', () => {
      dock?.webContents.send('widget:state', state);
      dock?.webContents.send('widget:busy', busy);
    });
    dock.once('ready-to-show', () => {
      if (state.mode === 'widget') dock?.showInactive();
    });
    // 마우스 이동 전달(forward)은 페이지가 붙고 창이 보인 뒤에 건 것만 듣는다 — 창을 만들 때 건 것은
    // 위젯 모드로 시작하면 독이 커서에 반응하지 않았다(측정). 보일 때마다 다시 건다.
    dock.on('show', () => {
      if (dock && !dock.isDestroyed() && !interactive) dock.setIgnoreMouseEvents(true, { forward: true });
    });
    // 끄는 동안 패널이 따라온다(자리는 dragEnd에서 기억).
    let moveTimer: NodeJS.Timeout | undefined;
    dock.on('move', () => {
      if (state.mode !== 'widget' || !state.panel || !main.isVisible()) return;
      stopFx();
      setLevel(1);
      // 크기 고정 창은 setPosition마다 16×8 줄고 keepSize가 되돌려, 끄는 내내 두 크기를 오가며 떨렸다
      // (측정: 1.5초에 183번) — 움직이는 동안만 풀어 둔다. 도는 효과가 있으면 그 settle이 다시 잠근다.
      main.setResizable(true);
      clearTimeout(moveTimer);
      moveTimer = setTimeout(() => {
        if (!fx && !main.isDestroyed()) main.setResizable(false);
      }, 150);
      placePanel();
    });
    dock.on('blur', () => dragEnd());
    // Alt+F4 등으로 독을 닫으면 앱을 끈다(위젯 모드에서 독이 곧 앱이므로).
    dock.on('closed', () => {
      dragEnd();
      dock = null;
      interactive = false;
      clearInterval(hitPoll);
      if (!quitting && state.mode === 'widget') app.quit();
    });
  };

  const showDock = () => {
    if (!dock || dock.isDestroyed()) {
      createDock();
      return; // ready-to-show에서 보인다
    }
    const cfg = config();
    placeExact(dock, dockBounds(cfg));
    dock.setAlwaysOnTop(cfg.pinned);
    dock.showInactive();
  };

  // ---- 마우스 받기/통과 -----------------------------------------------------------------------
  // 화면이 알려 주는 값(dock:interactive)을 바뀔 때만 적용한다. 받는 동안에는 커서가 독 창 밖으로
  // 나갔는지 0.25초마다 본다 — 화면이 mouseleave를 못 받은 채(독이 옮겨지는 등) 투명 여백이
  // 클릭을 막고 있는 일이 없게.
  let interactive = false;
  let hitPoll: NodeJS.Timeout | undefined;
  const setInteractive = (on: boolean) => {
    if (!dock || dock.isDestroyed() || on === interactive) return;
    interactive = on;
    if (on) dock.setIgnoreMouseEvents(false);
    else dock.setIgnoreMouseEvents(true, { forward: true });
    clearInterval(hitPoll);
    if (on) {
      hitPoll = setInterval(() => {
        if (!dock || dock.isDestroyed()) return clearInterval(hitPoll);
        const p = screen.getCursorScreenPoint();
        const b = dock.getBounds();
        if (p.x < b.x || p.y < b.y || p.x >= b.x + b.width || p.y >= b.y + b.height) setInteractive(false);
      }, 250);
    }
  };

  // ---- 독 끌기 ---------------------------------------------------------------------------------
  // 손잡이를 누르면(화면이 dock:drag-start) 놓을 때까지(dock:drag-end) 커서를 따라 독을 옮긴다.
  // -webkit-app-region: drag는 쓰지 않는다 — 마우스 통과(setIgnoreMouseEvents)를 켰다 끄는 투명 창에서는
  // 눌러도 창이 움직이지 않았다(측정, Electron 42).
  let drag: { dx: number; dy: number; timer: NodeJS.Timeout } | null = null;
  const dragStart = () => {
    if (!dock || dock.isDestroyed() || drag) return;
    const c = screen.getCursorScreenPoint();
    const b = dock.getBounds();
    drag = { dx: c.x - b.x, dy: c.y - b.y, timer: setInterval(dragStep, 8) };
  };
  const dragStep = () => {
    if (!drag || !dock || dock.isDestroyed()) return dragEnd();
    const c = screen.getCursorScreenPoint();
    const b = dock.getBounds();
    const x = c.x - drag.dx;
    const y = c.y - drag.dy;
    if (x !== b.x || y !== b.y) dock.setPosition(x, y); // → 'move' → 패널이 따라온다
  };
  function dragEnd() {
    if (!drag) return;
    clearInterval(drag.timer);
    drag = null;
    if (!dock || dock.isDestroyed()) return;
    let b = dock.getBounds();
    if (!barVisible(b)) {
      // 막대가 거의 화면 밖이면 중앙 하단으로
      placeExact(dock, defaultDockBounds(config().modules.length, screen.getDisplayNearestPoint(screen.getCursorScreenPoint())));
      b = dock.getBounds();
    }
    saveWidget({ position: { x: b.x, y: b.y } });
    d.broadcastSettings();
  }

  // ---- 모드 전환 ---------------------------------------------------------------------------
  const enterWidget = () => {
    if (state.mode === 'widget') return;
    // 자리만 기억한다 — 크기는 늘 appSize(재어 둔 크기가 어긋나 있으면 앱 모드로 돌아올 때 그대로 이어졌다)
    const cb = main.getContentBounds();
    appPos = { x: cb.x, y: cb.y };
    state = { mode: 'widget', panel: null };
    d.writeSettings({ mode: 'widget' });
    // 앱 창이 내려앉으며 사라진 뒤 독이 떠오른다. 페이지에는 숨긴 뒤에 알린다(헤더가 먼저 없어지지 않게).
    vanish(170, () => {
      if (state.mode !== 'widget') return;
      main.setSkipTaskbar(true); // 작업 표시줄 아이콘은 앱 모드에서만
      showDock();
      sendState();
    });
  };

  // 앱으로 돌아갈 때 앱 창은 독이 있는 모니터에 연다: 위젯으로 들어가기 전 자리가 같은 모니터면 그 자리,
  // 아니면(다른 모니터였거나, 위젯 모드로 시작해 자리가 없으면) 그 모니터 가운데. 예전에는 늘 주 모니터였다.
  const appBoundsNearDock = (): Rectangle => {
    const display = dock && !dock.isDestroyed()
      ? screen.getDisplayMatching(barRect(dock.getBounds()))
      : screen.getPrimaryDisplay();
    if (appPos) {
      const prev = { ...appPos, ...d.appSize };
      if (screen.getDisplayMatching(prev).id === display.id) return prev;
    }
    const a = display.workArea;
    // appSize는 주 모니터에 맞춘 크기 — 더 작은 모니터면 왼쪽·위가 잘리지 않게 작업 영역 안에서 시작
    return {
      x: Math.max(a.x, Math.round(a.x + (a.width - d.appSize.width) / 2)),
      y: Math.max(a.y, Math.round(a.y + (a.height - d.appSize.height) / 2)),
      ...d.appSize,
    };
  };

  const toApp = () => {
    if (state.mode === 'app') return;
    const appBounds = appBoundsNearDock(); // 독을 숨기기 전에(그 모니터 기준)
    state = { mode: 'app', panel: null };
    dragEnd();
    setInteractive(false);
    d.writeSettings({ mode: 'app' });
    // 독은 스스로 가라앉고(Dock.tsx) 패널은 옅어진다 → 그다음 앱 창이 떠오른다
    if (dock && !dock.isDestroyed()) dock.webContents.send('widget:state', state);
    const left = Date.now() + DOCK_LEAVE_MS;
    vanish(130, () => setTimeout(() => {
      if (state.mode !== 'app' || main.isDestroyed()) return;
      dock?.hide();
      main.setAlwaysOnTop(false);
      main.setSkipTaskbar(false);
      main.webContents.setZoomFactor(d.appZoom);
      placeExact(main, appBounds);
      sendState();
      showWhenRendered();
    }, Math.max(0, left - Date.now())));
  };

  const openPanel = (panel: WidgetPanel) => {
    if (state.mode !== 'widget' || !panel) return;
    if (state.panel === panel && main.isVisible()) return fold(); // 같은 아이콘을 다시 누르면 접는다
    const swap = main.isVisible() && !!state.panel && (state.panel === 'settings') !== (panel === 'settings');
    state = { mode: 'widget', panel };
    const show = () => {
      if (state.panel !== panel) return; // 그사이 다른 것을 눌렀다
      placePanel();
      main.setAlwaysOnTop(config().pinned);
      sendState();
      showWhenRendered();
    };
    // 모듈 ↔ 설정은 창 크기가 다르다 — 옅어진 사이에 크기를 바꾼다
    if (swap) vanish(90, show);
    else {
      stopFx(); // 접히는 중이었으면 멈추고 지금 투명도에서 다시 나타난다
      show();
    }
  };

  const fold = () => {
    if (state.mode !== 'widget') return;
    state = { mode: 'widget', panel: null };
    waitingRender = false;
    clearTimeout(renderTimer);
    vanish(140);
    sendState();
  };

  // ---- 설정 적용 ---------------------------------------------------------------------------
  const configure = (patch: unknown) => {
    const p = (patch && typeof patch === 'object' ? patch : {}) as Partial<WidgetConfig>;
    const prev = config();
    const next = normalizeWidget({
      ...prev,
      ...(typeof p.pinned === 'boolean' ? { pinned: p.pinned } : {}),
      ...(Array.isArray(p.modules) ? { modules: p.modules } : {}),
    });
    if (next.modules.length !== prev.modules.length && dock && !dock.isDestroyed()) {
      // 아이콘 수가 바뀌면 창 폭이 바뀐다 — 막대 가운데를 그 자리에 둔다.
      const b = dock.getBounds();
      const size = dockWindowSize(next.modules.length);
      const x = Math.round(b.x + (b.width - size.width) / 2);
      placeExact(dock, { x, y: b.y, ...size });
      if (next.position) next.position = { x, y: b.y };
    }
    d.writeSettings({ widget: next });
    dock?.setAlwaysOnTop(next.pinned);
    if (state.mode === 'widget') {
      main.setAlwaysOnTop(next.pinned);
      if (state.panel && main.isVisible()) placePanel();
    }
    d.broadcastSettings();
  };

  // 독이 있는 모니터의 중앙 하단으로. 주 모니터면 자리를 비워 둔다(해상도가 바뀌어도 늘 중앙 하단);
  // 보조 모니터면 그 자리를 기억한다 — 비워 두면 다음 시작·모니터 변경 때 주 모니터로 건너갔다.
  const resetPosition = () => {
    if (dock && !dock.isDestroyed()) {
      const n = config().modules.length;
      const display = screen.getDisplayMatching(barRect(dock.getBounds()));
      const b = defaultDockBounds(n, display);
      saveWidget({ position: display.id === screen.getPrimaryDisplay().id ? null : { x: b.x, y: b.y } });
      placeExact(dock, b);
      if (state.mode === 'widget' && state.panel && main.isVisible()) placePanel();
    } else {
      saveWidget({ position: null });
    }
    d.broadcastSettings();
  };

  // 모니터 구성이 바뀌면 독을 기억한 자리(dockBounds)에 다시 놓는다 — 그 자리가 안 보일 때만 중앙 하단.
  // 모니터 절전: Windows는 꺼진 모니터를 '빠짐'(display-removed)으로 알린다. 예전에는 그때 주 모니터로 옮기기만
  // 하고 모니터가 돌아와도(display-added) 그대로 두어, 보조 모니터에 둔 독이 절전 뒤 주 모니터에 남았다(재시작하면
  // 기억한 자리로 돌아옴 — 저장값은 그대로라서). 깨어날 때 알림이 몰려오고 Windows도 창을 옮기므로 잠시 기다렸다가
  // 놓고, 늦게 끝나는 재배치를 위해 한 번 더 본다.
  const fitDock = () => {
    if (!dock || dock.isDestroyed() || state.mode !== 'widget' || drag) return;
    const want = dockBounds(config());
    const b = dock.getBounds();
    if (off(b.x, want.x) || off(b.y, want.y) || off(b.width, want.width) || off(b.height, want.height)) {
      placeExact(dock, want);
      if (state.panel && main.isVisible()) placePanel();
    }
  };
  let fitTimers: NodeJS.Timeout[] = [];
  const recheckDisplays = () => {
    fitTimers.forEach(clearTimeout);
    fitTimers = [setTimeout(fitDock, 800), setTimeout(fitDock, 3000)];
  };
  screen.on('display-added', recheckDisplays);
  screen.on('display-removed', recheckDisplays);
  screen.on('display-metrics-changed', recheckDisplays);
  powerMonitor.on('resume', recheckDisplays);
  powerMonitor.on('unlock-screen', recheckDisplays);

  // ---- IPC --------------------------------------------------------------------------------
  ipcMain.handle('widget:get-state', () => state);
  ipcMain.on('widget:enter', () => enterWidget());
  ipcMain.on('widget:to-app', () => toApp());
  ipcMain.on('widget:open', (_e, panel: unknown) => {
    if (typeof panel === 'string') openPanel(panel);
  });
  ipcMain.on('widget:fold', () => fold());
  ipcMain.on('widget:rendered', (e) => {
    if (waitingRender && e.sender === main.webContents) reveal();
  });
  ipcMain.handle('widget:configure', (_e, patch) => configure(patch));
  ipcMain.handle('widget:reset-position', () => resetPosition());
  // 작업 중인 모듈(본체 화면이 알림) → 독 아이콘 아래 점
  ipcMain.on('widget:busy', (_e, ids: unknown) => {
    busy = Array.isArray(ids) ? ids.filter((i): i is string => typeof i === 'string') : [];
    if (dock && !dock.isDestroyed()) dock.webContents.send('widget:busy', busy);
  });
  ipcMain.handle('widget:get-busy', () => busy);
  // 독 화면: 커서가 막대·메뉴 위면 마우스를 받고, 투명 여백이면 아래 창으로 통과
  ipcMain.on('dock:interactive', (e, on: unknown) => {
    if (dock && !dock.isDestroyed() && e.sender === dock.webContents) setInteractive(!!on);
  });
  ipcMain.on('dock:drag-start', (e) => {
    if (dock && !dock.isDestroyed() && e.sender === dock.webContents) dragStart();
  });
  ipcMain.on('dock:drag-end', () => dragEnd());

  return {
    /** 지금 모드 — 첫 표시 판단용 */
    mode: () => state.mode,
    /** 실행 시 마지막 모드로 시작 */
    start(mode: 'app' | 'widget') {
      if (mode !== 'widget') return;
      state = { mode: 'widget', panel: null };
      main.setSkipTaskbar(true);
      showDock();
    },
    /** 켜져 있는데 또 실행했을 때 — 지금 모드 그대로 맨 앞으로. 안 보이는 창은 막 나타나는 중이니 둔다. */
    raise() {
      if (main.isDestroyed()) return;
      if (main.isMinimized()) main.restore();
      if (main.isVisible()) return main.focus(); // 앱, 또는 열린 패널(독은 늘 그 위에 따라온다)
      if (state.mode !== 'widget' || !dock || dock.isDestroyed() || !dock.isVisible()) return;
      fitDock(); // 독이 안 보여서 다시 실행했을 수도 있다
      dock.focus();
    },
  };
}
