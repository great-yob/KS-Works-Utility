/**
 * 목차 검토 결과 → 정오표(위치 · 오류 · 정정 · 사유) 칸 글. 화면(TocCheck.tsx)과 떼어 둔 순수 함수들.
 * 워커의 title은 문장, reason은 설명이라 표에는 길다 — 표에는 짧은 말만, 설명은 사유 칸의 툴팁으로.
 * 워커에 title을 새로 만들면 WHY에도 짧은 말을 넣는다(없으면 title에서 '— …'와 '(N곳)'을 뗀 글).
 */

import { inHangul, inPdf } from "../pageLabel";

export type Loc = {
  text: string;
  page: string;
  phys: number | null;
  src: string;
  sure: boolean;
  where: string;
  alt?: { page: string; phys: number | null; src: string };
};
export type Seg = [string, string] | [string, string, string];
export type Place = { toc?: Loc; body?: Loc; diff?: Seg[] };
export type Finding = Place & {
  sev: "error" | "check" | "blocked";
  kind: string;
  title: string;
  reason: string;
  group?: string;
  more?: Place[];
};

/** 칸 글 조각. mark = 다른 글자(칠함), gap = 이쪽에는 글자가 없는 자리(막대), dim = 흐리게. */
export type Bit = { t: string; mark?: boolean; gap?: boolean; dim?: boolean };

const WHY: [RegExp, string | ((m: RegExpMatchArray) => string)][] = [
  // 쪽번호
  [/^쪽번호 다름/, "쪽번호 다름"],
  [/쪽번호가 본문 제목보다 (\d+쪽)씩 (앞|뒤)/, (m) => `쪽번호 ${m[1]}씩 ${m[2]}`],
  [/^쪽번호가 (\d+쪽) 다름/, (m) => `쪽번호 ${m[1]} 다름`],
  [/^쪽번호가 다를 수 있음/, "쪽번호 확인"],
  [/쪽은 간지로 보임/, "간지 쪽을 가리킴"],
  [/쪽은 그림으로 된 쪽 — 같은 제목/, "그림 쪽을 가리킴"],
  [/같은 글이 따로 인쇄됨/, "같은 글이 두 쪽에"],
  [/^같은 제목이 (여러 쪽에 있음|앞 쪽에도 있음)/, "같은 제목이 여러 쪽"],
  [/^쪽 자리에 /, "쪽번호가 아님"],
  [/^본문 쪽번호를 확정하지 못함/, "본문 쪽 모름"],
  [/^한글 쪽\((.+?)\)과 PDF 쪽\((.+?)\)이 다름/, "한글·PDF 쪽 다름"],
  [/^같은 쪽번호가 두 쪽에/, "쪽번호 겹침"],
  [/^쪽번호 순서가 어긋남/, "쪽번호 순서"],
  [/^쪽번호가 세지 않은 (빈 )?쪽/, "쪽번호 없는 쪽"],
  // 번호
  [/^번호 다름/, "번호 다름"],
  [/번호 표기( 방식이|가) 다름$/, "번호 표기 다름"],
  [/^본문 제목에 번호가 보이지 않음/, "본문에 번호 없음"],
  [/번호가 건너뛰거나 겹침(?: \((.+)\))?$/, (m) => (m[1] ? `번호 순서 ${m[1].replace(" 다음 ", " → ")}` : "번호 순서")],
  [/연번이 건너뛰거나 겹침(?: \((.+)\))?$/, (m) => (m[1] ? `연번 순서 ${m[1].replace(" 다음 ", " → ")}` : "연번 순서")],
  [/번호가 '.*'부터 (.+)$/, (m) => `번호 ${m[1]}`],
  [/^(.+)에 빠진 제목이 있어 뒤 번호가/, "제목 빠져 번호 밀림"],
  // 있고 없음
  [/^본문에 없는 목차 부분/, "본문에 없는 부분"],
  [/^본문에 없는 제목/, "본문에 없음"],
  [/본문에 없음$/, "본문에 없음"],
  [/^이 문서에 없는 쪽을 가리키는 목차 항목 (\d+)개/, (m) => `없는 쪽 (${m[1]}개)`],
  [/마지막 쪽\(.+\)보다 뒤$/, "없는 쪽"],
  [/^(목차|표목차|그림목차)에 없는 /, (m) => `${m[1]}에 없음`],
  [/의 항목을 읽지 못함$/, "쪽번호 못 읽음"],
  [/빈 쪽 — 제목을 찾지 못함/, "빈 쪽을 가리킴"],
  [/^따로 된 제목/, "본문 제목 확인"],
  [/에는 '.*'만 적혀 있음$/, "본문은 더 자세함"],
  [/^간지·목록에만 있는 제목/, "간지에만 있음"],
  [/순서와 본문 순서가 다름$/, "순서 다름"],
  // 그림 쪽 · 검토 불가
  [/^그림으로 된 쪽을 가리키는 목차 항목 (\d+)개/, (m) => `그림 쪽 (${m[1]}개)`],
  [/^글자를 읽지 못한 쪽을 가리키는 목차 항목 (\d+)개/, (m) => `못 읽은 쪽 (${m[1]}개)`],
  [/쪽은 그림으로 된 쪽$/, "그림 쪽"],
  [/쪽의 글자를 읽지 못함$/, "못 읽은 쪽"],
  [/^대조하지 못한 목차 \((\d+)항목\)/, (m) => `대조 못 함 (${m[1]}개)`],
  // 간지 · 머리말
  [/^간지 목록.*(번호 표기|쪽번호|띄어쓰기가)/, (m) => `${m[1].replace("띄어쓰기가", "띄어쓰기")} 다름`],
  [/^간지 목록.*(기호|장식|비슷하지만)/, "기호 다름"],
  [/^간지 목록/, "글자 다름"],
  [/^같은 장 제목의 길이/, "길이 다름"],
  [/^같은 장 제목이 다르게/, "글자 다름"],
  [/^머리말·꼬리말의 .*문장부호/, "문장부호 다름"],
  [/^머리말·꼬리말의 .*길이/, "길이 다름"],
  [/^머리말·꼬리말의 .*앞에 붙은 말/, "앞에 붙은 말 다름"],
  [/^머리말·꼬리말의 .*번호/, "번호 다름"],
  [/^머리말·꼬리말의/, "글자 다름"],
  [/^다른 장의 머리말/, "다른 장의 머리말"],
  // HWP ↔ PDF
  [/^(HWP|PDF)에서 (.+)를 찾지 못함/, (m) => `${m[1]}에 ${m[2]} 없음`],
  [/^PDF에서 같은 글을 찾지 못한 제목 (\d+)개/, (m) => `PDF에 없음 (${m[1]}개)`],
  [/^인쇄본\(PDF\)에 제목의 번호만/, "PDF에 번호만 있음"],
  [/^인쇄본\(PDF\).*번호/, "PDF에 번호 없음"],
  [/^(HWP와 PDF의|HWP 제목과 PDF|인쇄본\(PDF\))/, "HWP·PDF 다름"],
  // 글자
  [/ 표의 다른 칸이 본문과 다름/, "표 칸 글자 다름"],
  [/ 표의 다른 칸이 본문 제목 옆에 없음/, "표 칸이 본문에 없음"],
  [/글자가 조금 다름 — 같은 제목은/, "글자·쪽번호 다름"],
  [/^제목 글자 다름/, "글자 다름"],
  [/^제목 낱말 순서/, "낱말 순서 다름"],
  [/^띄어쓰기/, "띄어쓰기"],
  [/^문장부호 다름/, "문장부호 다름"],
  [/^괄호 모양만/, "괄호 모양"],
  [/^괄호·장식/, "괄호·기호 다름"],
  [/^글머리 기호/, "글머리 기호"],
  [/^제목 앞의 기호·번호만/, "앞 기호 다름"],
  [/비슷하지만 다른 문자/, "비슷한 다른 문자"],
  [/^기호 글꼴 문자/, "기호 글꼴 문자"],
  [/^PDF에서 읽지 못한 글자/, "PDF 글자 못 읽음"],
  [/^제목 글자를 다 확인하지 못함/, "일부 못 읽음"],
  [/^범위 안 조문/, "조문 일부 못 찾음"],
  [/^본문 제목에 글자가 더 있음/, "본문이 더 김"],
  [/^본문에만 제목 (앞|뒤)에/, (m) => `본문 ${m[1]}에 더 있음`],
  [/^목차에만 제목 (앞|뒤)에/, (m) => `목차 ${m[1]}에 더 있음`],
  [/^본문 제목 앞에 다른 칸/, "앞 칸 글 확인"],
  [/^목차 제목의 뒷부분/, "본문은 나뉘어 있음"],
  [/^제목 앞에 붙은 말이 다름/, "앞에 붙은 말 다름"],
];

/** 사유 칸의 짧은 말. miss를 주면 WHY에 없는 title일 때 불린다(시험용). */
export function why(title: string, miss?: () => void): string {
  const t = title.replace(/ \(\d+곳\)$/, "");
  for (const [re, w] of WHY) {
    const m = t.match(re);
    if (m) return typeof w === "string" ? w : w(m);
  }
  miss?.();
  return t.replace(/ — .*$/, "");
}

/** 표에 넣을 자리가 없는 줄(목차를 찾지 못함 …) — 표 위에 한 줄로 보인다. */
export const isWhole = (f: Finding) => f.sev === "blocked" && !f.toc && !f.body;

/** 두 파일을 다 보지 못한 검토를 알리는 참고 글. 나머지 참고(글자 없는 쪽 수 …)는 접어 둔다. */
export const isLoud = (note: string) => /(만으로|로만) (검토|대조)했습니다|한글로 쪽을 확인하지 못/.test(note);

/** 위치: "21쪽(한글)", "25p(PDF)" — 표에서 한 줄씩. 한글로 확인하지 못한 쪽은 인쇄된 쪽번호를 이름 없이 "21쪽". */
export function place(l: Loc | undefined): string[] {
  if (!l) return [];
  const known = (p?: string) => (p && p !== "?" ? p : "");
  const both = [l, l.alt].filter(Boolean) as { page: string; phys: number | null; src: string }[];
  const hangul = both.find((x) => x.src.startsWith("한글") && known(x.page));
  const pdf = both.find((x) => x.src === "PDF" && x.phys);
  const out: string[] = [];
  if (hangul) out.push(inHangul(hangul.page));
  else if (known(l.page)) out.push(`${l.page}쪽`);
  if (pdf) out.push(inPdf(pdf.phys!));
  return out;
}

/** 목차 글 "제목  …  23" → [제목, 쪽]. */
export const cut = (text: string): [string, string] => {
  const i = text.lastIndexOf("  …  ");
  return i < 0 ? [text, ""] : [text.slice(0, i), text.slice(i + 5)];
};

const KEEP = 9; // 다른 글자 앞뒤로 적어도 남기는 글자 수
const LONG = 30; // 이보다 짧은 제목은 자르지 않는다(두 줄에 들어감)

/** 긴 글의 앞(head) · 뒤(tail) 몇 글자만. 낱말 가운데서 잘리면 가까운 빈칸까지 물린다. */
function head(s: string, n: number): string {
  const c = Array.from(s);
  if (c.length <= n + 2) return s;
  const t = c.slice(0, n + 3).join("");
  const sp = t.lastIndexOf(" ");
  return (sp >= n - 3 ? t.slice(0, sp) : c.slice(0, n).join("")) + "…";
}
function tail(s: string, n: number): string {
  const c = Array.from(s);
  if (c.length <= n + 2) return s;
  const t = c.slice(-(n + 3)).join("");
  const sp = t.indexOf(" ");
  return "…" + (sp >= 0 && sp <= 6 ? t.slice(sp + 1) : c.slice(-n).join(""));
}

/** 다른 글자를 칠한 칸 글. full이 아니면 긴 제목은 다른 글자 둘레만 남긴다. */
function diffBits(diff: Seg[], side: "a" | "b", full: boolean): Bit[] {
  const parts = diff.map(([op, x, y]): Bit => {
    if (op === "=") return { t: x };
    const mine = op === "~" ? (side === "a" ? x : y || "") : (op === "-") === (side === "a") ? x : "";
    return mine ? { t: mine, mark: true } : { t: "", gap: true };
  });
  if (full || parts.reduce((n, p) => n + p.t.length, 0) <= LONG) return parts;
  // 칠한 글자와 짧은 조각을 뺀 자리를 긴 조각들이 나눠 갖는다 — 다른 곳이 하나면 제목이 거의 다 보인다
  const long = parts.filter((p) => !p.mark && p.t.length > KEEP + 2);
  const room = LONG - parts.reduce((n, p) => n + (long.includes(p) ? 0 : p.t.length), 0);
  const keep = Math.max(KEEP, Math.floor(room / Math.max(1, long.length)));
  return parts.map((p, i) => {
    if (p.mark || p.gap) return p;
    const first = i === 0;
    const last = i === parts.length - 1;
    if (first && last) return p;
    if (first) return { t: tail(p.t, keep) };
    if (last) return { t: head(p.t, keep) };
    return p.t.length > 2 * KEEP + 4 && p.t.length > keep ? { t: head(p.t, KEEP) + tail(p.t, KEEP).slice(1) } : p;
  });
}

const PAGE_KINDS = new Set(["쪽번호", "쪽확인"]);
/** 목차의 쪽을 함께 보여 줄 종류 — 그 쪽을 펴 보아야 하는 줄. */
const GOTO_KINDS = new Set(["없음", "그림쪽", "누락", "순서", "검토불가"]);

export type Row = {
  /** 위치 칸. from = 본문이 아닌 곳의 위치면 그 이름(목차 · 머리말). */
  place: string[];
  from: string;
  /** 오류(목차) · 정정(본문) 칸. 비어 있으면 그쪽에 글이 없음. */
  wrong: Bit[];
  right: Bit[];
  /** 목차 · 본문이 아닌 글이면 그 이름. */
  wrongTag: string;
  rightTag: string;
};

export function row(f: Finding, p: Place, full = false): Row {
  const { toc, body, diff } = p;
  const at = place(body);
  const fromToc = !at.length;
  const running = f.kind === "머리말";
  const out: Row = {
    place: fromToc ? place(toc) : at,
    from: fromToc && place(toc).length ? "목차" : "",
    wrong: [],
    right: [],
    // '인쇄본(PDF) 제목이 목차와 다름'의 왼쪽은 목차 글, 나머지 '판'은 HWP 글
    wrongTag: f.kind === "판" && !f.title.startsWith("인쇄본") ? "HWP" : "",
    rightTag: f.kind === "판" ? "PDF" : f.kind === "간지" ? "간지" : running ? "머리말" : "",
  };
  const [title, page] = toc ? cut(toc.text) : ["", ""];
  const short = (s: string): string => (full ? s : head(s, LONG + 4));
  if (f.kind === "쪽순서") {
    if (toc) out.wrong = [{ t: `앞 ${toc.text}` }];
    if (body) out.right = [{ t: `이 쪽 ${body.text}` }];
    return out;
  }
  if ((PAGE_KINDS.has(f.kind) || f.kind === "누락") && toc && body) {
    const known = body.page && body.page !== "?";
    // 쪽번호는 칸 끝에 "제목 … 23" 모양으로 — 다른 것은 쪽번호뿐이니 그것만 칠한다
    const line = (x: string): Bit => {
      const y = full ? x : head(x, 20);
      return { t: y + (y !== x ? " " : " … ") };
    };
    const differ = f.kind === "쪽번호";
    out.wrong = [line(title), page ? { t: page, mark: differ } : { t: "쪽 없음", dim: true }];
    out.right = [line(body.text), known ? { t: body.page, mark: differ } : { t: "쪽 모름", dim: true }];
    return out;
  }
  if (f.kind === "판" && !diff) {
    // 한쪽 파일에만 있는 줄 — 글은 있는 쪽 칸에만
    const one: Bit[] = [{ t: short(body && !f.title.startsWith("인쇄본") ? body.text : title) }];
    if (f.title.startsWith("HWP에서")) out.right = one;
    else out.wrong = one;
    if (f.title.startsWith("인쇄본") && body) out.right = [{ t: short(body.text) }];
    return out;
  }
  if (diff && diff.length) {
    // 한쪽에 아예 없는 글("(없음)" ↔ 글)은 칠하지 않고 빈칸으로
    const text = (side: "a" | "b") => diffBits(diff, side, true).map((x) => x.t).join("");
    const [a, b] = [text("a"), text("b")];
    if (a === "(없음)" || b === "(없음)") {
      if (a !== "(없음)") out.wrong = [{ t: short(a) }];
      if (b !== "(없음)") out.right = [{ t: short(b) }];
      return out;
    }
    out.wrong = diffBits(diff, "a", full);
    out.right = diffBits(diff, "b", full);
    return out;
  }
  // 목차 표의 칸("관리단 | 제목")이 본문 제목 옆에 없음 — 없는 것은 앞 칸의 글
  const bar = toc && body && !diff ? title.indexOf(" | ") : -1;
  if (bar > 0) {
    out.wrong = [{ t: title.slice(0, bar), mark: true }, { t: ` | ${short(title.slice(bar + 3))}` }];
  } else if (toc) {
    out.wrong = [{ t: short(title) }];
    if (page && GOTO_KINDS.has(f.kind)) out.wrong.push({ t: ` … ${page}`, dim: true });
  }
  if (body) out.right = [{ t: short(body.text) }];
  return out;
}
