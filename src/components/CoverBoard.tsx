import spineIcon from "../assets/cover/spine.svg";

/**
 * 표지 제작의 상황판(KS-AutoCover의 Display를 옮김 — 상태 알약은 두지 않고 로그로 알린다).
 *  - 왼쪽: 책등 아이콘 위에 책등 폭을 큰 숫자로(mm). 페이지수가 없으면 대시.
 *  - 가운데: 지금 고른 값의 요약(페이지 · 용지 · 인쇄 · 편집 용지).
 *  - 오른쪽: 원본이 인쇄하는 그대로의 표지 한 장 — 흰 종이, 모서리와 책등 양 끝의 재단선, 주황 책등 —
 *    그 아래 책등을 포함한 표지 전체 크기(.hwp의 편집 용지). 페이지수가 없으면 책등 대신 접는 선.
 */

// 종이·재단선·책등 색: KS-AutoCover의 #F4F5F7 · #2A2F38 · #FFA000. 다크는 1.25로 나눈 값(앱 전체의 brightness-125를
// 거쳐 원래 색으로 보임), 라이트는 원래 값 + 흰 바탕에서 종이가 묻히지 않게 옅은 테두리 — src/index.css의 --cover-*.
const SHEET_COLOR = "var(--cover-sheet)";
const TRIM_COLOR = "var(--cover-trim)";
const SPINE_COLOR = "var(--cover-spine)";
const EDGE_COLOR = "var(--cover-edge)";

const SHEET_W = 176; // 표지 그림의 폭(px) — 높이는 용지 비율대로
const REF_W = 124; // KS-AutoCover의 그림 폭: 책등 과장 비율은 이 폭 기준
const TRIM = 9; // 재단선 안쪽 여백
const GAP = 2.5;
const SPINE_MIN_PX = 6;
const SPINE_PX_PER_MM = 0.75;
const SPINE_MAX_FRAC = 0.36;

/** 그림 속 책등 폭 — 일부러 과장한다(실제 비율이면 446mm 중 10mm = 2px). */
function spineBand(spine: number, sheetW: number) {
  return Math.min((SPINE_MIN_PX + spine * SPINE_PX_PER_MM) * (sheetW / REF_W), sheetW * SPINE_MAX_FRAC);
}

function Sheet({ spine, pageW, pageH }: { spine: number | null; pageW: number; pageH: number }) {
  const w = SHEET_W;
  const h = Math.round((w * pageH) / Math.max(1, pageW));
  const cx = w / 2;
  const half = spine !== null ? spineBand(spine, w) / 2 : 1;
  const lines: string[] = [];
  for (const [x0, sx] of [
    [0, 1],
    [w, -1],
  ]) {
    for (const [y0, sy] of [
      [0, 1],
      [h, -1],
    ]) {
      const xt = x0 + sx * TRIM;
      const yt = y0 + sy * TRIM;
      lines.push(`M${xt} ${y0 + sy}V${yt - sy * GAP}`); // 세로
      lines.push(`M${x0 + sx} ${yt}H${xt - sx * GAP}`); // 가로
    }
  }
  for (const xs of [cx - half, cx + half]) {
    lines.push(`M${xs} 1V${TRIM - GAP}`, `M${xs} ${h - 1}V${h - TRIM + GAP}`);
  }
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="block">
      <rect width={w} height={h} fill={SHEET_COLOR} />
      <rect x={0.5} y={0.5} width={w - 1} height={h - 1} fill="none" stroke={EDGE_COLOR} />
      {spine !== null ? (
        <rect x={cx - half} y={TRIM} width={half * 2} height={h - 2 * TRIM} fill={SPINE_COLOR} />
      ) : (
        <path d={`M${cx} ${TRIM}V${h - TRIM}`} stroke="rgba(0,0,0,0.28)" strokeDasharray="2 2" />
      )}
      <path d={lines.join("")} stroke={TRIM_COLOR} strokeWidth={1} shapeRendering="crispEdges" />
    </svg>
  );
}

export default function CoverBoard({
  spine,
  pageW,
  pageH,
  summary,
}: {
  spine: number | null;
  pageW: number;
  pageH: number;
  /** 가운데 요약 줄들 [이름, 값] */
  summary: [string, string][];
}) {
  const has = spine !== null;
  return (
    <div className="shrink-0 mb-2">
      <div className="rounded-[14px] bg-shade/50 border border-line-strong px-5 py-4 flex items-center gap-6">
        {/* 책등 폭 */}
        <div className="shrink-0 w-[150px]">
          <img src={spineIcon} alt="" draggable={false} className={`w-9 h-9 mb-1 ${has ? "" : "opacity-45"}`} />
          <div className="flex items-baseline gap-1 leading-none">
            <span
              className={`text-[56px] tabular-nums tracking-tight ${has ? "font-extrabold text-ink" : "font-light text-ink/25"}`}
            >
              {has ? spine : "–"}
            </span>
            <span className={`text-lg font-semibold ${has ? "text-ink/55" : "text-ink/25"}`}>mm</span>
          </div>
          <div className="mt-1.5 text-[13px] text-slate-500">책등 폭</div>
        </div>

        {/* 요약 */}
        <dl className="min-w-0 flex-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
          {summary.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-slate-500">{k}</dt>
              <dd className="text-slate-200 font-medium truncate">{v}</dd>
            </div>
          ))}
        </dl>

        {/* 표지 그림 + 전체 크기 */}
        <div className="shrink-0 flex flex-col items-center gap-1.5">
          <Sheet spine={spine} pageW={pageW} pageH={pageH} />
          <span className={`text-sm font-bold tabular-nums ${has ? "text-ink/75" : "text-ink/30"}`}>
            {pageW} × {pageH}
          </span>
        </div>
      </div>
    </div>
  );
}
