/**
 * 화면 효과 — CSS만으로 안 되는 것(모듈 전환 · 새 줄 등장 · 튀기). 나머지는 src/index.css의 ks-*.
 * keep-alive 화면은 숨겼다 다시 보일 때 CSS 애니메이션이 처음부터 다시 돈다 — 한 번만 나와야 하는 등장 효과는
 * 여기처럼 element.animate로 한다.
 */

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ── 모듈 전환 ── */

let arrived: (() => void) | null = null;
/** 새 화면이 그려졌음(App이 주소가 바뀐 뒤 부른다). */
export const pageArrived = () => {
  arrived?.();
  arrived = null;
};

/** navigate를 화면 전환 효과로 감싼다. 라우터가 나중에(React transition) 그리므로 pageArrived를 기다린다. */
export function withPageTransition(navigate: () => void) {
  if (!document.startViewTransition || calm()) return navigate();
  const vt = document.startViewTransition(
    () =>
      new Promise<void>((done) => {
        arrived = done;
        window.setTimeout(done, 300); // 못 그려도 화면을 붙들지 않게
        navigate();
      })
  );
  // 전환 중에 또 누르면 앞 전환은 건너뛴다 — 정상
  vt.ready.catch(() => {});
  vt.finished.catch(() => {});
}

/* ── 새로 첨부된 줄 ── */

const seen = new WeakSet<Element>();
let batch = 0;

/** 첨부된 파일 줄의 ref — 처음 나타날 때 한 번, 위에서부터 차례로 내려앉고 모듈 색이 스친다. */
export function rowIn(el: HTMLElement | null) {
  if (!el || seen.has(el)) return;
  seen.add(el);
  if (calm()) return;
  if (batch === 0) requestAnimationFrame(() => (batch = 0));
  const delay = Math.min(batch++, 10) * 38;
  const tint = "color-mix(in srgb, var(--mod-500) 38%, transparent)";
  el.animate(
    [
      { opacity: 0, transform: "translateY(-10px)", easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
      { opacity: 1, transform: "none" },
    ],
    { duration: 300, delay, fill: "backwards" }
  );
  el.animate([{ backgroundColor: tint }, { backgroundColor: tint, offset: 0.35 }, {}], { duration: 1100, delay });
}

/** 한 개짜리 첨부 카드 · 폴더 열기의 ref — 조금 크게 나타나 제자리에 내려앉는다(패널 여백 14px 안에서). */
export function tileIn(el: HTMLElement | null) {
  if (!el || seen.has(el)) return;
  seen.add(el);
  if (calm()) return;
  const scale = 1 + Math.min(0.05, 20 / (el.offsetWidth || 400));
  el.animate(
    [
      { opacity: 0, transform: `translateY(-12px) scale(${scale})` },
      { opacity: 1, transform: "none" },
    ],
    { duration: 420, easing: "cubic-bezier(0.3, 1.45, 0.45, 1)" }
  );
}

/** 독 아이콘을 눌렀을 때 — 맥 Dock처럼 통통 튄다. */
export function bounce(el: Element | null | undefined) {
  if (!el || calm()) return;
  el.animate(
    [
      { transform: "none", easing: "cubic-bezier(0.2, 0.7, 0.4, 1)" },
      { transform: "translateY(-13px)", offset: 0.28, easing: "cubic-bezier(0.6, 0, 0.8, 0.4)" },
      { transform: "none", offset: 0.55, easing: "cubic-bezier(0.2, 0.7, 0.4, 1)" },
      { transform: "translateY(-4px)", offset: 0.74, easing: "cubic-bezier(0.6, 0, 0.8, 0.4)" },
      { transform: "none" },
    ],
    { duration: 560 }
  );
}

/** 시작 버튼이 켜지는 순간 한 번 튀어나온다. */
export function wake(el: Element | null) {
  if (!el || calm()) return;
  el.animate([{ transform: "scale(0.965)" }, { transform: "scale(1.022)", offset: 0.45 }, { transform: "none" }], {
    duration: 520,
    easing: "cubic-bezier(0.22, 1, 0.36, 1)",
  });
}
