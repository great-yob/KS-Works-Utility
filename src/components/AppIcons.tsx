import type { ReactNode, SVGProps } from "react";

/**
 * 사이드바 아이콘 — KS-Office 위젯 머리의 미니앱 아이콘과 같은 계열(24 격자의 채운 컬러 SVG,
 * 오른쪽 아래에 '하는 일'을 나타내는 둥근 배지). 원본은 KS-Office/ks_office:
 *  - 한글 문서 모양: tracker/icons/make.svg(한/글 파란 문서) — KS-Tracker 아이콘처럼 밝은 바탕 위에 얹어
 *    도려낸 글자 모양이 흰색으로 보이게 했다.
 *  - 이미지 변환기: converter/icons/convert.svg 그대로(그림 + 화살표 배지).
 *  - PDF 압축기: autocover/icons/pdf.svg(붉은 PDF 문서).
 *  - 표지 제작: 상황판의 편집 용지 그림(흰 표지 + 주황 책등 + 재단선).
 *  - PDF 변환: 한글 합본처럼 겹친 두 장 — 뒤 한글 문서, 앞 PDF 문서.
 * 삽입그림 정리기는 배지 대신 문서 앞의 그림(converter/icons/hwp.svg의 구성). 배지는 convert.svg와 같은 구성 — 어두운 테두리 원(배경에서 도려낸 듯) + 색 원 + 어두운 기호.
 */

type IconProps = SVGProps<SVGSVGElement> & { className?: string };

const HWP_PAGE = "M23.1111 0L32 9V34.1874C32.0016 34.4238 31.9572 34.6582 31.8694 34.8772C31.7816 35.0962 31.652 35.2956 31.4881 35.4639C31.3241 35.6322 31.1291 35.7662 30.914 35.8582C30.6989 35.9502 30.4681 35.9984 30.2346 36H1.76533C1.29845 35.9967 0.851585 35.8076 0.521275 35.4735C0.190965 35.1394 0.00372382 34.6871 0 34.2144V1.7856C0 0.7992 0.794666 0 1.776 0H23.1111ZM11.2587 22.8006H8.88888V28.8H23.1111V26.4006L11.2587 26.3988V22.8006ZM16 22.1994C15.7665 22.1994 15.5353 22.246 15.3197 22.3364C15.104 22.4269 14.908 22.5595 14.7429 22.7266C14.5778 22.8938 14.4469 23.0922 14.3575 23.3106C14.2682 23.529 14.2222 23.763 14.2222 23.9994C14.2222 24.2358 14.2682 24.4698 14.3575 24.6882C14.4469 24.9066 14.5778 25.105 14.7429 25.2722C14.908 25.4393 15.104 25.5719 15.3197 25.6624C15.5353 25.7528 15.7665 25.7994 16 25.7994C16.4715 25.7994 16.9237 25.6098 17.2571 25.2722C17.5905 24.9346 17.7778 24.4768 17.7778 23.9994C17.7778 23.522 17.5905 23.0642 17.2571 22.7266C16.9237 22.389 16.4715 22.1994 16 22.1994ZM16 12.6C14.8212 12.6 13.6908 13.0741 12.8573 13.918C12.0238 14.7619 11.5555 15.9065 11.5555 17.1C11.5555 18.2935 12.0238 19.4381 12.8573 20.282C13.6908 21.1259 14.8212 21.6 16 21.6C17.1787 21.6 18.3092 21.1259 19.1427 20.282C19.9762 19.4381 20.4444 18.2935 20.4444 17.1C20.4444 15.9065 19.9762 14.7619 19.1427 13.918C18.3092 13.0741 17.1787 12.6 16 12.6ZM16 14.9994C16.5502 14.9994 17.0779 15.2207 17.467 15.6147C17.8561 16.0086 18.0746 16.5429 18.0746 17.1C18.0746 17.6571 17.8561 18.1914 17.467 18.5853C17.0779 18.9793 16.5502 19.2006 16 19.2006C15.4497 19.2006 14.922 18.9793 14.533 18.5853C14.1439 18.1914 13.9253 17.6571 13.9253 17.1C13.9253 16.5429 14.1439 16.0086 14.533 15.6147C14.922 15.2207 15.4497 14.9994 16 14.9994ZM17.1858 7.2H14.8142V9.5994H8.88888V12.0006H23.1111V9.5994H17.184L17.1858 7.2Z";
const HWP_PAGE_BASE = "M1.776 0H23.1111L32 9V34.2A1.8 1.8 0 0 1 30.2 36H1.8A1.8 1.8 0 0 1 0 34.2V1.8A1.8 1.8 0 0 1 1.776 0Z";
const PDF_PAGE = "M13 9H18.5L13 3.5V9ZM6 2H14L20 8V20C20 20.5304 19.7893 21.0391 19.4142 21.4142C19.0391 21.7893 18.5304 22 18 22H6C5.46957 22 4.96086 21.7893 4.58579 21.4142C4.21071 21.0391 4 20.5304 4 20V4C4 3.46957 4.21071 2.96086 4.58579 2.58579C4.96086 2.21071 5.46957 2 6 2ZM10.93 12.44C11.34 13.34 11.86 14.08 12.46 14.59L12.87 14.91C12 15.07 10.8 15.35 9.53 15.84L9.42 15.88L9.92 14.84C10.37 13.97 10.7 13.18 10.93 12.44ZM17.41 16.25C17.59 16.07 17.68 15.84 17.69 15.59C17.72 15.39 17.67 15.2 17.57 15.04C17.28 14.57 16.53 14.35 15.29 14.35L14 14.42L13.13 13.84C12.5 13.32 11.93 12.41 11.53 11.28L11.57 11.14C11.9 9.81 12.21 8.2 11.55 7.54C11.4693 7.46161 11.3738 7.40003 11.2691 7.35883C11.1644 7.31763 11.0525 7.29764 10.94 7.3H10.7C10.33 7.3 10 7.69 9.91 8.07C9.54 9.4 9.76 10.13 10.13 11.34V11.35C9.88 12.23 9.56 13.25 9.05 14.28L8.09 16.08L7.2 16.57C6 17.32 5.43 18.16 5.32 18.69C5.28 18.88 5.3 19.05 5.37 19.23L5.4 19.28L5.88 19.59L6.32 19.7C7.13 19.7 8.05 18.75 9.29 16.63L9.47 16.56C10.5 16.23 11.78 16 13.5 15.81C14.53 16.32 15.74 16.55 16.5 16.55C16.94 16.55 17.24 16.44 17.41 16.25ZM17 15.54L17.09 15.65C17.08 15.75 17.05 15.76 17 15.78H16.96L16.77 15.8C16.31 15.8 15.6 15.61 14.87 15.29C14.96 15.19 15 15.19 15.1 15.19C16.5 15.19 16.9 15.44 17 15.54ZM7.83 17C7.18 18.19 6.59 18.85 6.14 19C6.19 18.62 6.64 17.96 7.35 17.31L7.83 17ZM10.85 10.09C10.62 9.19 10.61 8.46 10.78 8.04L10.85 7.92L11 7.97C11.17 8.21 11.19 8.53 11.09 9.07L11.06 9.23L10.9 10.05L10.85 10.09Z";

const DARK = "#0B0E14";

/**
 * 사이드바는 아이콘을 30px로 그리지만 배지는 24px 아이콘일 때의 크기 그대로 둔다(24/30 = 0.8배).
 * 줄인 배지는 오른쪽 아래 모서리에 붙여, 커진 본 그림을 덜 가리게 한다.
 * 배지는 원래 24 격자에서 중심 (17.6, 17.3) · 바깥 반지름 6.7로 그렸다.
 */
const BADGE_SCALE = 0.8;
const BADGE_C = 24 - 6.7 * BADGE_SCALE;
const BADGE_FIT = `translate(${BADGE_C} ${BADGE_C}) scale(${BADGE_SCALE}) translate(-17.6 -17.3)`;
/** 삽입그림 정리기의 앞 그림도 같은 비율로 — 오른쪽 아래 모서리 기준. */
const CORNER_FIT = `translate(24 23.5) scale(${BADGE_SCALE}) translate(-24 -23.5)`;
const INK = "#13170A";

/** 오른쪽 아래 배지: 어두운 테두리 + 색 원. 기호는 children. */
function Badge({ color, children }: { color: string; children: ReactNode }) {
  return (
    <g transform={BADGE_FIT}>
      <path d="M17.6 10.6A6.7 6.7 0 1 1 17.6 24A6.7 6.7 0 1 1 17.6 10.6Z" fill={DARK} />
      <path d="M17.6 11.9A5.4 5.4 0 1 1 17.6 22.7A5.4 5.4 0 1 1 17.6 11.9Z" fill={color} />
      {children}
    </g>
  );
}

/** 한/글 문서 한 장(밝은 바탕 + 파란 문서). */
function HwpPage({ transform, color = "#0088FF" }: { transform: string; color?: string }) {
  return (
    <>
      <path d={HWP_PAGE_BASE} fill="#F4F5F7" transform={transform} />
      <path d={HWP_PAGE} fill={color} transform={transform} />
    </>
  );
}

/** 삽입그림 정리기 — 한글 문서 앞에 놓인 민트 그림(KS-Converter의 hwp.svg처럼 문서 + 그림). */
export function HwpImageIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <HwpPage transform="translate(0.6 0.4) scale(0.56)" />
      <g transform={CORNER_FIT}>
        <path d="M12.2 10.6H21.8A2.2 2.2 0 0 1 24 12.8V21.3A2.2 2.2 0 0 1 21.8 23.5H12.2A2.2 2.2 0 0 1 10 21.3V12.8A2.2 2.2 0 0 1 12.2 10.6Z" fill={DARK} />
        <path d="M12.8 11.9H21.2A1.5 1.5 0 0 1 22.7 13.4V20.7A1.5 1.5 0 0 1 21.2 22.2H12.8A1.5 1.5 0 0 1 11.3 20.7V13.4A1.5 1.5 0 0 1 12.8 11.9Z" fill="#64C4B6" />
        <path d="M11.3 19.4L14.6 16.1L17.2 18.7L18.6 17.4L22.7 21V20.7A1.5 1.5 0 0 1 21.2 22.2H12.8A1.5 1.5 0 0 1 11.3 20.7Z" fill="#F4F5F7" />
        <path d="M20.2 13.3A1.3 1.3 0 1 1 20.2 15.9A1.3 1.3 0 1 1 20.2 13.3Z" fill="#FACC15" />
      </g>
    </svg>
  );
}

/** 한글 합본기 — 겹친 한글 문서 두 장 + 초록 '+' 배지. */
export function HwpMergeIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <HwpPage transform="translate(0.4 0.2) scale(0.5)" color="#5AAEFF" />
      <path d="M4.5 3.3H17.3L21.9 7.9V22.7H4.5Z" fill={DARK} />
      <HwpPage transform="translate(5.2 4) scale(0.5)" />
      <Badge color="#34D399">
        <path d="M17.6 14.4V20.2M14.7 17.3H20.5" stroke={INK} strokeWidth="1.9" strokeLinecap="round" />
      </Badge>
    </svg>
  );
}

/** 이미지 변환기 — KS-Converter의 convert.svg(그림 + 화살표 배지). */
export function ImageConvertIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <path d="M3.6 2H17.4A2.1 2.1 0 0 1 19.5 4.1V15.4A2.1 2.1 0 0 1 17.4 17.5H3.6A2.1 2.1 0 0 1 1.5 15.4V4.1A2.1 2.1 0 0 1 3.6 2Z" fill="#64C4B6" />
      <path d="M14.3 4.6A1.9 1.9 0 1 1 14.3 8.4A1.9 1.9 0 1 1 14.3 4.6Z" fill="#FACC15" />
      <path d="M1.5 13.6L6.9 8.2L10.9 12.2L12.9 10.3L19.5 16.2V15.4A2.1 2.1 0 0 1 17.4 17.5H3.6A2.1 2.1 0 0 1 1.5 15.4Z" fill="#F4F5F7" />
      <g transform={BADGE_FIT}>
        <path d="M17.6 10.6A6.7 6.7 0 1 1 17.6 24A6.7 6.7 0 1 1 17.6 10.6Z" fill="#0B0E14" />
        <path d="M17.6 11.9A5.4 5.4 0 1 1 17.6 22.7A5.4 5.4 0 1 1 17.6 11.9Z" fill="#C5EB3B" />
        <path d="M14.4 16.4H17.6V14.5L20.9 17.3L17.6 20.1V18.2H14.4Z" fill="#13170A" />
      </g>
    </svg>
  );
}

/** PDF 압축기 — 붉은 PDF 문서 + 파란 '줄이기'(안으로 모이는 화살표) 배지. */
export function PdfCompressIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <path d="M6 2H14L20 8V20A2 2 0 0 1 18 22H6A2 2 0 0 1 4 20V4A2 2 0 0 1 6 2Z" fill="#F4F5F7" />
      <path d={PDF_PAGE} fill="#EF5350" />
      <Badge color="#60A5FA">
        <path d="M15.3 13.9L17.6 15.7L19.9 13.9M14.6 17.3H20.6M15.3 20.7L17.6 18.9L19.9 20.7" stroke={INK} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      </Badge>
    </svg>
  );
}

/**
 * 표지 제작 — 상황판의 편집 용지 그림 그대로: 흰 표지 한 장 가운데 주황 책등, 네 모서리와 책등 양 끝의
 * 재단선(CoverBoard의 Sheet를 24 격자로 줄임).
 */
export function CoverIcon(props: IconProps) {
  const [l, t, r, b] = [1, 4.4, 23, 19.6]; // 종이(가로:세로 ≈ 452:313)
  const inset = 2.5; // 재단선
  const gap = 0.75;
  const [cx, half] = [12, 1.9]; // 책등
  const marks = [
    [l, 1],
    [r, -1],
  ]
    .flatMap(([x0, sx]) =>
      [
        [t, 1],
        [b, -1],
      ].map(
        ([y0, sy]) =>
          `M${x0 + sx * inset} ${y0 + sy * 0.5}V${y0 + sy * (inset - gap)}M${x0 + sx * 0.5} ${y0 + sy * inset}H${x0 + sx * (inset - gap)}`
      )
    )
    .concat(
      [cx - half, cx + half].map(
        (x) => `M${x} ${t + 0.5}V${t + inset - gap}M${x} ${b - 0.5}V${b - inset + gap}`
      )
    )
    .join("");
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <rect x={l} y={t} width={r - l} height={b - t} rx={0.8} fill="#F4F5F7" stroke="var(--cover-edge)" strokeWidth={0.6} />
      <rect x={cx - half} y={t + inset} width={half * 2} height={b - t - 2 * inset} fill="#FFA000" />
      <path d={marks} stroke="#2A2F38" strokeWidth={0.8} strokeLinecap="round" />
    </svg>
  );
}

const PDF_PAGE_BASE = "M6 2H14L20 8V20A2 2 0 0 1 18 22H6A2 2 0 0 1 4 20V4A2 2 0 0 1 6 2Z";

/** PDF 변환 — 한글 합본처럼 문서 두 장을 겹침: 뒤에 한글 문서, 앞에 붉은 PDF 문서(어두운 테두리로 도려냄). */
export function PdfConvertIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" {...props}>
      <HwpPage transform="translate(0.3 0.2) scale(0.55)" />
      <g transform="translate(8 6.6) scale(0.74)">
        <path d={PDF_PAGE_BASE} fill={DARK} stroke={DARK} strokeWidth="2.6" strokeLinejoin="round" />
        <path d={PDF_PAGE_BASE} fill="#F4F5F7" />
        <path d={PDF_PAGE} fill="#EF5350" />
      </g>
    </svg>
  );
}
