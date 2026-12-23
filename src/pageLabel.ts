/**
 * 로그의 쪽 표기.
 *
 *  - 한글 = 문서에 찍히는 쪽번호(한글 상태 줄의 번호, '새 번호로 시작' 반영): "181쪽(한글)"
 *  - PDF  = PDF에서 몇 번째 쪽: "185p(PDF)"
 *
 * 숫자만 "36쪽"이라고 쓰면 어느 쪽인지 알 수 없다(사용자 의견 2026-12-23). PDF가 있는 모듈(PDF 변환 · 목차 검토)은
 * 둘을 함께 적고, 한글 문서만 다루는 모듈(삽입그림 정리 · 한글 합본)은 한글 쪽만 적는다 — PDF가 없는데 PDF 쪽이
 * 나오면 헷갈리고, 둘을 적으면 칩이 한 줄을 다 차지한다(같은 날 의견). 문서의 몇 번째 쪽인지는 칩의 툴팁에.
 */

export const inHangul = (page: number | string) => `${page}쪽(한글)`;
export const inPdf = (page: number | string) => `${page}p(PDF)`;

/** 한 줄에 늘어놓을 쪽 수 — 여러 곳에 쓰인 배경 그림처럼 수십 쪽이면 줄이 너무 길어진다 */
const MAX_LISTED = 4;
const list = (pages: number[]) => pages.slice(0, MAX_LISTED).join(", ");
const more = (pages: number[]) => (pages.length > MAX_LISTED ? ` 외 ${pages.length - MAX_LISTED}곳` : "");

/** 이어진 쪽: "5–9" / "5" */
export const span = (from: number, to: number) => (from === to ? `${from}` : `${from}–${to}`);

/** "36, 40쪽(한글) · 40, 44p(PDF)" — 같은 순서의 두 목록. 한글 쪽을 모르면 빈 목록(PDF 쪽만 적는다). */
export function pageLabel(hangul: number[], pdf: number[]): string {
  return [hangul.length ? inHangul(list(hangul)) : "", inPdf(list(pdf))].filter(Boolean).join(" · ") + more(pdf);
}

/**
 * hwp_worker의 쪽 필드(_page_fields) → 칩 글과 툴팁. 쪽이 없으면 null.
 * page = 한글 쪽번호, physicalPage = 문서의 몇 번째 쪽(같으면 생략), pages/physicalPages = 여러 곳에 쓰였을 때 전체,
 * pageApprox = 추정("~").
 */
export function workerPages(data: any): { chip: string; chipTitle: string } | null {
  if (typeof data.page !== "number") return null;
  const many = Array.isArray(data.pages) && data.pages.length > 1;
  const hangul: number[] = many ? data.pages : [data.page];
  const nth: number[] = many ? data.physicalPages ?? [] : [data.physicalPage ?? data.page];
  return {
    chip: `${inHangul(list(hangul))}${data.pageApprox ? "~" : ""}${more(hangul)}`,
    chipTitle: nth.length ? `원본 문서의 ${list(nth)}번째 쪽${more(nth)}` : "원본 문서의 쪽",
  };
}
