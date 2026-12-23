import { useId, type ReactNode, type SVGProps } from "react";

/**
 * 사이드바·위젯 독 아이콘 — 6개가 한 규칙으로 그려진다(2026-12-15, 소유자 시안 A안 + 라임 배지).
 *  - 24 격자, 채운 컬러 도형 + **각 색의 짙은 톤 테두리**(1.0): 라이트(흰 바탕)에서도 흰 부분의 경계가 보이고,
 *    다크에서는 예전 느낌 그대로.
 *  - 문서는 한 모양(접힌 모서리 16×20): 한글 = 파란 문서 + 흰 ㅎ/ㄴ, PDF = 붉은 문서 + 흰 Acrobat 소용돌이.
 *    두 장을 쓰는 아이콘(합본, PDF 변환)은 같은 크기로 겹친다.
 *  - 그림은 한 모양(16×15, 민트 하늘 · 흰 산 · 노란 해).
 *  - '하는 일'은 **라임 하나**: 오른쪽 아래 둥근 배지(합본 +, 이미지 변환 →) 또는 화살표(PDF 변환, PDF 압축).
 *    배지와 화살표의 테두리는 검정 — 라임이 흰 바탕에서도 서고, 다크에서는 배경에 묻혀 도려낸 듯 보인다.
 *  - 목차 검토는 흰 편집용지 한 장(짙은 시안 제목 줄, 시안 항목 줄 · 점선 · 쪽번호) + 라임 ✓ 배지.
 *  - 표지 제작만 아이소메트릭 책(주황 책등 · 흰 앞표지 + 빨강 제목 띠 · 종이 단면, 파란 테두리, 둥근 외곽).
 * 규칙과 결정 과정은 docs/modules/theme.md "Sidebar icons".
 */

type IconProps = SVGProps<SVGSVGElement> & { className?: string };

const SW = 1.0; // 테두리 굵기(24 격자) — 30px에서 1.25px
const WHITE = "#F7F8FA";
const BLACK = "#0B0E14";
const LIME = "#C5EB3B";

/** [채움, 테두리(짙은 톤)] */
const C = {
  hwp: ["#0088FF", "#005FB3"],
  hwpBack: ["#5AAEFF", "#2C78C8"],
  pdf: ["#EF5350", "#B42A27"],
  pic: ["#5CC0B1", "#2A8577"],
  spine: ["#FFA000", "#B36B00"],
  toc: ["#06A6C9", "#046A82"],
} as const;
type Hue = keyof typeof C;

/** 한/글 기호(원래 32×36 격자의 ㅎ + ㄴ)를 16×20 문서 가운데로. */
function HwpGlyph() {
  return (
    <g transform="translate(8 11.3) scale(0.5) translate(-16 -18)" fill={WHITE}>
      <path d="M14.81 7.2H17.19V9.6H23.11V12H8.89V9.6H14.81Z" />
      <path fillRule="evenodd" d="M16 12.66A4.44 4.44 0 1 1 16 21.54A4.44 4.44 0 1 1 16 12.66ZM16 15.03A2.07 2.07 0 1 0 16 19.17A2.07 2.07 0 1 0 16 15.03Z" />
      <circle cx="16" cy="24" r="1.78" />
      <path d="M8.89 22.8H11.26V26.4H23.11V28.8H8.89Z" />
    </g>
  );
}

/** Acrobat 소용돌이(예전 PDF 아이콘에서 구멍이던 부분만, 원래 4..20 × 2..22 격자) — evenodd로 흰 기호. */
const SWIRL =
  "M17.41 16.25C17.59 16.07 17.68 15.84 17.69 15.59C17.72 15.39 17.67 15.2 17.57 15.04C17.28 14.57 16.53 14.35 15.29 14.35L14 14.42L13.13 13.84C12.5 13.32 11.93 12.41 11.53 11.28L11.57 11.14C11.9 9.81 12.21 8.2 11.55 7.54C11.4693 7.46161 11.3738 7.40003 11.2691 7.35883C11.1644 7.31763 11.0525 7.29764 10.94 7.3H10.7C10.33 7.3 10 7.69 9.91 8.07C9.54 9.4 9.76 10.13 10.13 11.34V11.35C9.88 12.23 9.56 13.25 9.05 14.28L8.09 16.08L7.2 16.57C6 17.32 5.43 18.16 5.32 18.69C5.28 18.88 5.3 19.05 5.37 19.23L5.4 19.28L5.88 19.59L6.32 19.7C7.13 19.7 8.05 18.75 9.29 16.63L9.47 16.56C10.5 16.23 11.78 16 13.5 15.81C14.53 16.32 15.74 16.55 16.5 16.55C16.94 16.55 17.24 16.44 17.41 16.25Z" +
  "M10.93 12.44C11.34 13.34 11.86 14.08 12.46 14.59L12.87 14.91C12 15.07 10.8 15.35 9.53 15.84L9.42 15.88L9.92 14.84C10.37 13.97 10.7 13.18 10.93 12.44Z" +
  "M17 15.54L17.09 15.65C17.08 15.75 17.05 15.76 17 15.78H16.96L16.77 15.8C16.31 15.8 15.6 15.61 14.87 15.29C14.96 15.19 15 15.19 15.1 15.19C16.5 15.19 16.9 15.44 17 15.54Z" +
  "M7.83 17C7.18 18.19 6.59 18.85 6.14 19C6.19 18.62 6.64 17.96 7.35 17.31L7.83 17Z" +
  "M10.85 10.09C10.62 9.19 10.61 8.46 10.78 8.04L10.85 7.92L11 7.97C11.17 8.21 11.19 8.53 11.09 9.07L11.06 9.23L10.9 10.05L10.85 10.09Z";

function PdfGlyph() {
  return <path d={SWIRL} transform="translate(8 11.6) scale(1.02) translate(-11.5 -13.5)" fill={WHITE} fillRule="evenodd" />;
}

/** 접힌 모서리 문서 외곽(폭 w, 높이 h, 접힘 f, 모서리 r). */
function pagePath(w: number, h: number, f: number, r = 1.2) {
  return `M${r} 0H${w - f}L${w} ${f}V${h - r}A${r} ${r} 0 0 1 ${w - r} ${h}H${r}A${r} ${r} 0 0 1 0 ${h - r}V${r}A${r} ${r} 0 0 1 ${r} 0Z`;
}

/**
 * 문서 한 장(로컬 16×20)을 (x, y)에 배율 k로. squash < 1이면 세로로 눌린 문서(PDF 압축) — 외곽은 눌린 크기로
 * 다시 그리고 기호만 세로로 줄여, 테두리 굵기는 그대로.
 */
function Doc({ x, y, k, kind, hue, squash = 1 }: { x: number; y: number; k: number; kind: "hwp" | "pdf"; hue?: Hue; squash?: number }) {
  const h: Hue = hue ?? (kind === "hwp" ? "hwp" : "pdf");
  const f = 5 * Math.min(1, squash * 1.3);
  const outline = pagePath(16, 20 * squash, f);
  const fold = `M${16 - f} 0V${f - 0.8}A0.8 0.8 0 0 0 ${16 - f + 0.8} ${f}H16Z`;
  const glyphShift = squash < 1 ? 10 * squash - 11.3 * squash - 1 : 0;
  return (
    <g transform={`translate(${x} ${y}) scale(${k})`}>
      <path d={outline} fill={C[h][0]} />
      <path d={fold} fill={WHITE} fillOpacity={0.55} />
      <g transform={`translate(0 ${glyphShift}) scale(1 ${squash})`}>{kind === "hwp" ? <HwpGlyph /> : <PdfGlyph />}</g>
      <g stroke={C[h][1]} strokeWidth={SW / k} strokeLinejoin="round">
        <path d={outline} />
        <path d={fold} />
      </g>
    </g>
  );
}

/** 그림 한 장(로컬 16×15): 민트 하늘, 흰 산, 노란 해. */
function Pic({ x, y, k }: { x: number; y: number; k: number }) {
  const id = useId();
  const card = "M1.6 0H14.4A1.6 1.6 0 0 1 16 1.6V13.4A1.6 1.6 0 0 1 14.4 15H1.6A1.6 1.6 0 0 1 0 13.4V1.6A1.6 1.6 0 0 1 1.6 0Z";
  return (
    <g transform={`translate(${x} ${y}) scale(${k})`}>
      <clipPath id={id}>
        <path d={card} />
      </clipPath>
      <path d={card} fill={C.pic[0]} />
      <path d="M0 11.2L5.2 6.2L9 10L11 8.1L16 12.6V15H0Z" fill={WHITE} clipPath={`url(#${id})`} />
      <circle cx="11.4" cy="4.4" r="1.8" fill="#FACC15" />
      <path d={card} stroke={C.pic[1]} strokeWidth={SW / k} />
    </g>
  );
}

/** 오른쪽 아래 행동 배지: 라임 원 + 검은 테두리 + 검은 기호(중심 기준 좌표). */
function Badge({ children }: { children: ReactNode }) {
  return (
    <g>
      <circle cx={18.5} cy={18.5} r={4.9} fill={LIME} stroke={BLACK} strokeWidth={SW} />
      <g transform="translate(18.5 18.5)" stroke={BLACK} strokeWidth={1.45} strokeLinecap="round" strokeLinejoin="round" fill="none">
        {children}
      </g>
    </g>
  );
}

/**
 * 라임 화살표: 줄기(선) + 채운 삼각 머리, 둘 다 검은 테두리. 검은 층을 먼저 다 깔고 라임을 얹어
 * 줄기와 머리가 만나는 곳에 이음선이 생기지 않게 한다.
 */
function Arrow({ d, head, w = 1.4 }: { d: string; head: string; w?: number }) {
  return (
    <g strokeLinecap="round" strokeLinejoin="round">
      <path d={d} stroke={BLACK} strokeWidth={w + 1.8} fill="none" />
      <path d={head} stroke={BLACK} strokeWidth={1.8} fill={BLACK} />
      <path d={d} stroke={LIME} strokeWidth={w} fill="none" />
      <path d={head} fill={LIME} />
    </g>
  );
}

function Svg({ children, ...props }: IconProps & { children: ReactNode }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      {children}
    </svg>
  );
}

/** 첨부 영역의 파일 아이콘 — 그 모듈이 받는 파일: 사이드바와 같은 한글 / PDF 문서 한 장, 또는 그림 한 장. */
export function FileIcon({ kind, ...props }: IconProps & { kind: "hwp" | "pdf" | "pic" }) {
  return (
    <Svg {...props}>
      {kind === "pic" ? <Pic x={2} y={2.6} k={1.25} /> : <Doc x={3.2} y={1} k={1.1} kind={kind} />}
    </Svg>
  );
}

/** 삽입그림 정리 — 뒤에 작은 한글 문서, 앞에 큰 그림(그림이 주인공). */
export function HwpImageIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <Doc x={1} y={0.8} k={0.72} kind="hwp" />
      <Pic x={7.6} y={9.2} k={0.94} />
    </Svg>
  );
}

/** 한글 합본 — 같은 크기 한글 문서 두 장 + 라임 '+' 배지. */
export function HwpMergeIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <Doc x={1.5} y={1} k={0.74} kind="hwp" hue="hwpBack" />
      <Doc x={6.2} y={5.2} k={0.74} kind="hwp" />
      <Badge>
        <path d="M0 -2.5V2.5M-2.5 0H2.5" strokeWidth={1.7} />
      </Badge>
    </Svg>
  );
}

type Pt = readonly [number, number];
const add = (p: Pt, q: Pt): Pt => [p[0] + q[0], p[1] + q[1]];
const poly = (...ps: Pt[]) => "M" + ps.map((p) => p.join(" ")).join("L") + "Z";

/** 꼭짓점마다 r만큼 둥글린 다각형(각 변에서 r 물러난 두 점을 꼭짓점 기준 곡선으로 잇는다). */
function roundPoly(ps: Pt[], r: number) {
  const n = ps.length;
  const toward = (a: Pt, b: Pt): Pt => {
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const t = Math.min(r / Math.hypot(dx, dy), 0.5);
    return [a[0] + dx * t, a[1] + dy * t];
  };
  let d = "";
  ps.forEach((p, i) => {
    const a = toward(p, ps[(i + n - 1) % n]);
    const b = toward(p, ps[(i + 1) % n]);
    d += `${i ? "L" : "M"}${a.join(" ")}Q${p.join(" ")} ${b.join(" ")}`;
  });
  return d + "Z";
}

/**
 * 표지 제작 — 아이소메트릭 책: 왼쪽 주황 책등, 오른쪽 흰 앞표지(빨강 제목 띠), 위 종이 단면, 파란 테두리.
 * 다른 아이콘처럼 바깥 모서리는 둥글게(둥근 외곽으로 면들을 잘라낸다).
 */
export function CoverIcon(props: IconProps) {
  const id = useId();
  // 앞표지 네 점: D(왼위) · Cp(오른위) · Bp(오른아래) · A(왼아래). 책등 두께 T = 30° 뒤쪽.
  const D: Pt = [9.2, 9.9], Cp: Pt = [20.2, 3.55], Bp: Pt = [20.2, 16.25], A: Pt = [9.2, 22.6];
  const T: Pt = [-5.0, -2.9];
  const A2 = add(A, T), D2 = add(D, T), C2 = add(Cp, T);
  const outline = roundPoly([A, Bp, Cp, C2, D2, A2], 1.1);
  const ol = C.hwp[1];
  return (
    <Svg {...props}>
      <clipPath id={id}>
        <path d={outline} />
      </clipPath>
      <g clipPath={`url(#${id})`} strokeLinejoin="round">
        <path d={poly(D, Cp, C2, D2)} fill="#E6E9EE" />
        <path d={poly(A, D, D2, A2)} fill={C.spine[0]} />
        <path d={poly(A, Bp, Cp, D)} fill={WHITE} />
        {/* 앞표지 로컬 좌표(가로 = 표지 폭 방향, 세로 = 아래) */}
        <g transform={`matrix(0.866 -0.5 0 1 ${D[0]} ${D[1]})`}>
          <rect x="2.2" y="2.4" width="8" height="1.9" rx="0.5" fill={C.pdf[0]} />
          <rect x="2.2" y="5.4" width="5.2" height="1.3" rx="0.5" fill="#9AA3AF" />
        </g>
        {/* 책등 위 제목 줄 */}
        <path d={`M${D[0] - 2.5} ${D[1] + 0.3}V${D[1] + 5.6}`} stroke="#FFE2A8" strokeWidth={1} strokeLinecap="round" />
        <path d={`M${D2.join(" ")}L${D.join(" ")}L${Cp.join(" ")}M${D.join(" ")}L${A.join(" ")}`} stroke={ol} strokeWidth={SW} />
      </g>
      <path d={outline} stroke={ol} strokeWidth={SW} />
    </Svg>
  );
}

/** PDF 변환 — 같은 크기로 겹친 한글 → PDF, 한글 문서에서 PDF 문서 위로 내려꽂히는 라임 화살표. */
export function PdfConvertIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <Doc x={1.2} y={1.5} k={0.72} kind="hwp" />
      <Doc x={9.8} y={8} k={0.72} kind="pdf" />
      <Arrow d="M10.8 3.4H14.6A2.9 2.9 0 0 1 17.5 6.3V11.2" head="M14.5 10.8H20.5L17.5 14.8Z" />
    </Svg>
  );
}

/** PDF 압축 — 위아래 라임 화살표 사이에서 납작하게 눌린 PDF 문서. */
export function PdfCompressIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <Doc x={4} y={6.4} k={1} squash={0.56} kind="pdf" />
      <Arrow d="M12 0.9V3.2" head="M9 2.9H15L12 6.8Z" />
      <Arrow d="M12 23.1V20.8" head="M9 21.1H15L12 17.2Z" />
    </Svg>
  );
}

/** 목차 검토 — 흰 편집용지 한 장(소유자: 편집용지는 흰색)에 시안 목차 줄(제목 · 항목 … 쪽번호) + 라임 '✓' 배지. */
export function TocCheckIcon(props: IconProps) {
  const k = 0.86;
  const outline = pagePath(16, 20, 5);
  const fold = "M11 0V4.2A0.8 0.8 0 0 0 11.8 5H16Z";
  const rows = [8.6, 12.2, 15.8];
  return (
    <Svg {...props}>
      <g transform={`translate(1.6 0.9) scale(${k})`}>
        <path d={outline} fill={WHITE} />
        <path d={fold} fill={C.toc[0]} />
        <g stroke={C.toc[0]} strokeLinecap="round" fill={C.toc[0]}>
          <path d="M3 4.4H8.2" stroke={C.toc[1]} strokeWidth={2.2} />
          {rows.map((y) => (
            <g key={y}>
              <path d={`M3 ${y}H8.4`} strokeWidth={1.5} />
              <circle cx={10.1} cy={y} r={0.5} stroke="none" />
              <circle cx={11.6} cy={y} r={0.5} stroke="none" />
              <path d={`M13.2 ${y}H13.6`} strokeWidth={1.5} />
            </g>
          ))}
        </g>
        <g stroke={C.toc[1]} strokeWidth={SW / k} strokeLinejoin="round">
          <path d={outline} />
          <path d={fold} />
        </g>
      </g>
      <Badge>
        <path d="M-2.4 0.1L-0.7 1.8L2.5 -1.6" strokeWidth={1.6} />
      </Badge>
    </Svg>
  );
}

/** 이미지 변환 — 거의 정사각형 그림 + 라임 '→' 배지. */
export function ImageConvertIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <Pic x={2.6} y={2.2} k={1.06} />
      <Badge>
        <path d="M-2.7 0H2.3M0.3 -2.1L2.5 0L0.3 2.1" strokeWidth={1.5} />
      </Badge>
    </Svg>
  );
}
