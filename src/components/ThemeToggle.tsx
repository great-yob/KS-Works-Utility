import { useEffect, useId, useRef, useState } from "react";
import { setTheme, useTheme, type Theme } from "../theme";

/**
 * 다크/라이트 전환 스위치 — KS-Proof Reader의 ThemeToggleButton(ui/widgets/theme_toggle.py)을 옮김.
 *  - 60×32 트랙 안에서 26px 손잡이가 미끄러지고, 손잡이 속 해가 180° 돌며 달로 바뀐다(0.8초, InOutQuart).
 *  - 트랙: 라이트 쪽 border(마우스를 올리면 border_strong) → 다크 쪽 accent(accent_hover)로 섞인다.
 *    손잡이는 흰색 → #2A2F38, 아이콘은 text_sub → text. 원본처럼 '지금 테마'의 팔레트에서 고른다
 *    (누르는 순간 테마가 바뀌고 애니메이션은 새 팔레트로 돈다).
 *  - 다크 값은 1.25로 나눈 값: 다크에만 걸리는 앱 전체 brightness-125를 거쳐 원본 색으로 보인다.
 */

type Palette = {
  track: string;
  trackHover: string;
  accent: string;
  accentHover: string;
  thumbLight: string;
  thumbDark: string;
  iconSub: string;
  icon: string;
};

const PALETTE: Record<Theme, Palette> = {
  // KS-Proof Reader LIGHT: border · border_strong · accent · accent_hover · text_sub · text
  light: {
    track: "#E3E7EC",
    trackHover: "#CBD2DA",
    accent: "#5E6AD2",
    accentHover: "#4E5AC0",
    thumbLight: "#FFFFFF",
    thumbDark: "#2A2F38",
    iconSub: "#586172",
    icon: "#1A1D23",
  },
  // KS-Proof Reader DARK ÷ 1.25: #2E343D · #3C434E · #7682FF · #8893FF · #FFFFFF · #2A2F38 · #A6AFBC · #E7EAEE
  dark: {
    track: "#252A31",
    trackHover: "#30363E",
    accent: "#5E68CC",
    accentHover: "#6D76CC",
    thumbLight: "#CCCCCC",
    thumbDark: "#22262D",
    iconSub: "#858C96",
    icon: "#B9BBBE",
  },
};

const DURATION = 800;
const easeInOutQuart = (t: number) => (t < 0.5 ? 8 * t ** 4 : 1 - (-2 * t + 2) ** 4 / 2);

function mix(a: string, b: string, t: number) {
  const pa = [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map((i) => parseInt(b.slice(i, i + 2), 16));
  return `rgb(${pa.map((v, i) => Math.round(v * (1 - t) + pb[i] * t)).join(",")})`;
}

// 해의 햇살 8개(원본 좌표 그대로)
const BEAMS: [number, number, number, number][] = [
  [0, -11, 0, -9],
  [0, 9, 0, 11],
  [-11, 0, -9, 0],
  [9, 0, 11, 0],
  [-7.78, -7.78, -6.36, -6.36],
  [6.36, 6.36, 7.78, 7.78],
  [-7.78, 7.78, -6.36, 6.36],
  [6.36, -6.36, 7.78, -7.78],
];

export default function ThemeToggle() {
  const theme = useTheme();
  const target = theme === "dark" ? 1 : 0;
  const [p, setP] = useState(target);
  const [hover, setHover] = useState(false);
  const pRef = useRef(target);
  const frame = useRef(0);
  const maskId = `theme-moon-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;

  // 테마가 바뀌면(이 스위치든 다른 곳이든) 지금 위치에서 목표까지 0.8초 동안 움직인다.
  useEffect(() => {
    const from = pRef.current;
    if (from === target) return;
    const start = performance.now();
    cancelAnimationFrame(frame.current);
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / DURATION);
      const v = from + (target - from) * easeInOutQuart(t);
      pRef.current = v;
      setP(v);
      if (t < 1) frame.current = requestAnimationFrame(step);
    };
    frame.current = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame.current);
  }, [target]);

  const pal = PALETTE[theme];
  const track = mix(hover ? pal.trackHover : pal.track, hover ? pal.accentHover : pal.accent, p);
  const thumb = p < 0.5 ? pal.thumbLight : pal.thumbDark;
  const icon = p < 0.5 ? pal.iconSub : pal.icon;

  const cx = 16 + 28 * p; // 손잡이 중심: 왼쪽 16 → 오른쪽 44
  const moonR = 6 * (1 + 0.6 * p); // 달일 때 본체를 키움
  const maskXY = 20 - 15 * p; // 가림 원: 멀리 바깥 → 가운데 침범
  const beamsOpacity = 1 - p;

  return (
    <button
      type="button"
      onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      title="다크/라이트 전환"
      aria-label={theme === "dark" ? "라이트 모드로 전환" : "다크 모드로 전환"}
      className="theme-toggle shrink-0 w-[60px] h-8 rounded-full no-drag cursor-pointer"
      style={{ backgroundColor: track }}
    >
      <svg width={60} height={32} viewBox="0 0 60 32" className="block" aria-hidden>
        {/* 손잡이 그림자 + 본체 */}
        <circle cx={cx} cy={17} r={13} fill="rgba(0,0,0,0.12)" />
        <circle cx={cx} cy={16} r={13} fill={thumb} />
        <g transform={`translate(${cx} 16) scale(0.65) rotate(${180 * p})`}>
          <mask id={maskId} maskUnits="userSpaceOnUse" x={-20} y={-20} width={40} height={40}>
            <rect x={-20} y={-20} width={40} height={40} fill="white" />
            <circle cx={maskXY} cy={maskXY} r={9} fill="black" />
          </mask>
          <circle r={moonR} fill={icon} mask={`url(#${maskId})`} />
          {beamsOpacity > 0.01 && (
            <g
              transform={`rotate(${-90 * p})`}
              stroke={icon}
              strokeWidth={2}
              strokeLinecap="round"
              opacity={beamsOpacity}
            >
              {BEAMS.map(([x1, y1, x2, y2], i) => (
                <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} />
              ))}
            </g>
          )}
        </g>
      </svg>
    </button>
  );
}
