import React, { useEffect, useRef, useState, DragEvent } from "react";
import { Sliders, Terminal, UploadCloud, FolderOpen, FileText, X, Hash } from "lucide-react";
import ResetButton from "../components/ResetButton";
import LogView, { log, type LogEntry } from "../components/LogView";
import Dropdown from "../components/Dropdown";
import CoverBoard from "../components/CoverBoard";
import paperIcon from "../assets/cover/paper.svg";
import gramIcon from "../assets/cover/gram.svg";
import sizeIcon from "../assets/cover/size.svg";
import pagesIcon from "../assets/cover/pages.svg";
import { useReportBusy } from "../widget/useWidget";

/**
 * 표지 제작 (KS-AutoCover 이식). 페이지수 · 용지 · 두께 · 인쇄 방식으로 책등 폭을 계산해, 편집 용지별
 * 원본 표지(.hwp)의 책등만 그 폭으로 바꾼 "- 표지.hwp"를 만든다.
 *
 *  - 빈 표지 파일 생성: 작업 폴더에 만들어 '잘라내기'로 클립보드에 올린다 → 탐색기에서 Ctrl+V 하면
 *    그 폴더로 옮겨지고(붙여넣기 감지 → 작업 완료), 다른 것을 복사하면 '클립보드 변경'.
 *    입력이 바뀌면(책등이나 편집 용지가 달라지면) 올려 둔 표지는 버린다.
 *  - 원고 첨부 → 1p 표지 파일 생성: 원고 한글 파일의 1쪽을 표지 앞면에 넣어(테두리 없는 글상자,
 *    글자처럼 취급) 원고와 같은 폴더에 만든다(같은 이름이면 (1)…). 책등이 들어가므로 페이지수가
 *    있어야 한다. 첨부하면 원고 용지를 읽어 맞는 편집 용지를 고른다. 한글이 있어야 한다 —
 *    hwp_cover.make_with_manuscript.
 *  상태 알림은 상황판 아래 줄 대신 모두 로그로 남긴다.
 *  책등이 제본 한계(papers.json maxSpineMm, 60mm)를 넘게 되는 입력(페이지수·용지·두께·인쇄)은
 *  받지 않고 "제본 영역을 초과하므로 분권 하세요"를 남긴다.
 */

type Paper = { name: string; note?: string; grams: { gram: number; thickness: number }[] };
type Size = { label: string; template: string; ok: boolean; baseMm?: number; heightMm?: number; error?: string };
type CoverInfo = {
  papers: Paper[];
  sizes: Size[];
  default: { paper?: string; gram?: number; duplex?: boolean; template?: string };
  /** 제본 기계가 묶을 수 있는 최대 책등 폭(mm) — papers.json maxSpineMm */
  maxSpineMm?: number;
};
type Choice = { paper: number; gram: number; duplex: boolean; size: number };
/** /api/cover/probe 결과 — status가 "ok"가 아니면 넣을 수 없는 원고(message가 까닭). */
type Probe = {
  status: string;
  message: string;
  paperMm: [number, number] | null;
  template: string | null;
  label: string | null;
};
/** 원고 넣기 결과(hwp_cover._cover_make_manuscript의 manuscript). */
type ManuscriptResult = {
  name: string;
  pages?: number;
  engine?: string;
  paras?: { same: number; total: number };
  objects?: number;
  placed?: number;
  warnings?: string[];
  notes?: string[];
};

const MANUSCRIPT_EXT = /\.hwpx?$/i;

/** 제본 기계 한계(papers.json에 maxSpineMm이 없을 때). 60mm ≈ 양면 1,280~1,470쪽(용지에 따라). */
const DEFAULT_MAX_SPINE_MM = 60;
const BIND_OVER_TEXT = "제본 영역을 초과하므로 분권 하세요";

/**
 * 책등(mm) — 소스\#세네카.xlsx의 식: 단면 = ROUNDUP(페이지 × 두께 + 0.5), 양면 = ROUNDUP(페이지 ÷ 2 × 두께 + 0.5).
 * 마이크로미터 정수로 계산한다(부동소수로는 30 × 0.15 + 0.5가 5를 살짝 넘어 6이 될 수 있음).
 */
function spineMm(pages: number, thicknessMm: number, duplex: boolean): number {
  if (pages <= 0) return 0;
  const um = Math.round(thicknessMm * 1000);
  return duplex ? Math.ceil((pages * um + 1000) / 2000) : Math.ceil((pages * um + 500) / 1000);
}

function defaultChoice(info: CoverInfo): Choice {
  const d = info.default || {};
  const paper = Math.max(0, info.papers.findIndex((p) => p.name === d.paper));
  const gram = Math.max(0, info.papers[paper].grams.findIndex((g) => g.gram === d.gram));
  const size = Math.max(0, info.sizes.findIndex((s) => s.template === d.template));
  return { paper, gram, duplex: d.duplex !== false, size };
}

const baseName = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() || p;
const dirName = (p: string) => p.replace(/[\\/][^\\/]*$/, "");
const mmText = (mm: [number, number]) => `${Math.round(mm[0])}×${Math.round(mm[1])}mm`;

/** copy.svg(KS-AutoCover) — 완료 상태의 버튼에서 흰색으로 그린다. */
function CopyGlyph({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 36" className={className} fill="currentColor">
      <path d="M2 0H20C21.1 0 22 0.9 22 2V5.5H12C9.51 5.5 7.5 7.51 7.5 10V28H2C0.9 28 0 27.1 0 26V2C0 0.9 0.9 0 2 0Z" />
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M12 8H25L32 15V34C32 35.1 31.1 36 30 36H12C10.9 36 10 35.1 10 34V10C10 8.9 10.9 8 12 8ZM15 18.8V21.2H27V18.8H15ZM15 23.8V26.2H27V23.8H15ZM15 28.8V31.2H23V28.8H15Z"
      />
    </svg>
  );
}

/**
 * 라임 버튼(KS-AutoCover의 MakeButton, 한글 아이콘은 뺌). done이면 민트 테두리 + 복사 아이콘.
 * 색은 KS-AutoCover의 라임 #C5EB3B · 민트 #46DED8(cover-lime · cover-mint, src/index.css). 다크는 1.25로 나눈 값 —
 * 앱 전체에 brightness-125가 걸려 있어 화면에는 원래 색으로 보인다(그대로 쓰면 노랑에 가깝게 떠서 페이지수 칸과 섞임).
 */
function MakeButton({
  text,
  done,
  doneText,
  disabled,
  busy,
  busyText = "만드는 중…",
  onClick,
  title,
}: {
  text: string;
  done?: boolean;
  doneText?: string;
  disabled?: boolean;
  busy?: boolean;
  busyText?: string;
  onClick: () => void;
  title?: string;
}) {
  const base =
    "shrink-0 w-full h-11 rounded-[11px] flex items-center justify-center gap-2 text-[15px] font-bold transition-all no-drag active:scale-[0.98] disabled:active:scale-100 disabled:cursor-not-allowed";
  const look = disabled
    ? "bg-ink/[0.04] border border-ink/[0.09] text-ink/30"
    : done
      ? "bg-cover-mint/[0.11] hover:bg-cover-mint/[0.17] border border-cover-mint/80 text-ink"
      : "bg-cover-lime hover:bg-cover-lime-hover text-[#13170A] shadow-lg shadow-lime-900/20";
  return (
    <button onClick={onClick} disabled={disabled || busy} title={title} className={`${base} ${look} ${busy ? "opacity-70" : ""}`}>
      {done && !disabled && <CopyGlyph className="w-[18px] h-[18px] text-ink" />}
      {busy ? busyText : done && !disabled ? doneText : text}
    </button>
  );
}

export default function CoverMaker() {
  const [info, setInfo] = useState<CoverInfo | null>(null);
  const [choice, setChoice] = useState<Choice>({ paper: 0, gram: 0, duplex: true, size: 0 });
  const [pagesText, setPagesText] = useState("");
  /** 클립보드에 올려 둔 표지(붙여넣기를 기다리는 중) — key = 책등|원본 */
  const [cover, setCover] = useState<{ key: string; copied: boolean } | null>(null);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [attached, setAttached] = useState<string>("");
  /** 첨부한 원고를 확인한 결과(null = 확인 중이거나 첨부 없음) */
  const [probe, setProbe] = useState<Probe | null>(null);
  const attachedRef = useRef(attached);
  attachedRef.current = attached;
  const [making, setMaking] = useState<"" | "clipboard" | "beside">("");
  useReportBusy(making !== ""); // 독의 작업 중 점
  const [lastDir, setLastDir] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const pagesRef = useRef<HTMLInputElement>(null);
  const coverRef = useRef(cover);
  coverRef.current = cover;
  /** 제본 한계를 넘는 입력을 막은 직후 잠깐 페이지수 칸을 빨갛게 */
  const [overLimit, setOverLimit] = useState(false);
  const overTimer = useRef<number | undefined>(undefined);

  const addLogs = (...entries: LogEntry[]) => setLogs((prev) => [...prev, ...entries]);

  /* ── 계산 ── */

  const paper = info?.papers[choice.paper];
  const gram = paper?.grams[choice.gram];
  const size = info?.sizes[choice.size];
  const pages = /^\d+$/.test(pagesText) ? parseInt(pagesText, 10) : 0;
  const spine = pages > 0 && gram ? spineMm(pages, gram.thickness, choice.duplex) : null;
  const bindMax = info?.maxSpineMm ?? DEFAULT_MAX_SPINE_MM;
  const tooThick = spine !== null && spine > bindMax;
  const sizeOk = !!size?.ok;
  const baseMm = size?.baseMm ?? 0;
  const heightMm = size?.heightMm ?? 0;
  const pageW = baseMm + (spine && !tooThick ? spine : 0);
  const ready = !!info && spine !== null && !tooThick && sizeOk;
  const key = ready ? `${spine}|${size!.template}` : "";
  /** 원고를 넣을 수 있나: 확인이 끝났고, 편집 용지가 원고 용지와 맞는다. */
  const manuscriptOk = !!attached && probe?.status === "ok" && !!probe.template && probe.template === size?.template;
  const manuscriptHint = (): string => {
    if (!attached) return "표지로 쓸 원고파일을 첨부하세요";
    if (!probe) return "원고를 확인하는 중…";
    if (probe.status !== "ok") return probe.message || "넣을 수 없는 원고입니다";
    if (!probe.template) return `원고 용지(${probe.paperMm ? mmText(probe.paperMm) : "?"})에 맞는 편집 용지가 없습니다`;
    if (probe.template !== size?.template) return `원고 용지에 맞게 편집 용지를 ${probe.label}로 고르세요`;
    return "원고 1쪽을 표지 앞면에 넣어 원고와 같은 폴더에 만듭니다";
  };

  /* ── 표지 정보 ── */

  useEffect(() => {
    let alive = true;
    fetch("/api/cover/info")
      .then((r) => r.json())
      .then((data) => {
        if (!alive) return;
        if (!data.success) throw new Error(data.error || "표지 정보를 읽지 못했습니다.");
        const loaded = data as CoverInfo;
        setInfo(loaded);
        setChoice(defaultChoice(loaded));
        const bad = loaded.sizes.filter((s) => !s.ok);
        if (bad.length) addLogs(...bad.map((s) => log("오류", `편집 용지 ${s.label} 원본을 읽지 못함: ${s.error}`, "fail")));
      })
      .catch((e) => {
        if (!alive) return;
        addLogs(log("오류", e.message || "표지 정보를 읽지 못했습니다.", "fail"));
      });
    return () => {
      alive = false;
    };
  }, []);

  /* ── 입력이 바뀔 때마다: 올려 둔 표지가 더 이상 맞지 않으면 버린다 ── */

  useEffect(() => {
    const pending = coverRef.current;
    if (!info || !pending || pending.key === key) return;
    discard();
    addLogs(log("주의", "입력이 바뀌어 클립보드의 표지를 지움 — 다시 생성하세요", "warn"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pagesText, choice, info]);

  /* 입력에서 막으므로 보통은 생기지 않지만, 넘은 채로 남으면(설정이 바뀐 경우 등) 한 번 알린다 — 버튼은 꺼짐 */
  useEffect(() => {
    if (tooThick) addLogs(log("주의", `${BIND_OVER_TEXT} — 책등 ${spine}mm (최대 ${bindMax}mm)`, "warn"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tooThick]);

  /* ── 제본 한계: 책등이 넘게 되는 입력은 받지 않는다 ── */

  const spineOf = (text: string, c: Choice): number | null => {
    const n = /^\d+$/.test(text) ? parseInt(text, 10) : 0;
    const g = info?.papers[c.paper]?.grams[c.gram];
    return n > 0 && g ? spineMm(n, g.thickness, c.duplex) : null;
  };

  /** 바꾸려는 입력(페이지수 text, 옵션 c)을 받아도 되나. 안 되면 경고를 남기고 false. */
  const accept = (text: string, c: Choice): boolean => {
    const s = spineOf(text, c);
    if (s === null || s <= bindMax) return true;
    const entry = log("주의", `${BIND_OVER_TEXT} — 책등 ${s}mm (최대 ${bindMax}mm)`, "warn");
    // 같은 경고를 연달아 쌓지 않는다(같은 키를 여러 번 눌렀을 때)
    setLogs((prev) => (prev.length && prev[prev.length - 1].text === entry.text ? prev : [...prev, entry]));
    setOverLimit(true);
    window.clearTimeout(overTimer.current);
    overTimer.current = window.setTimeout(() => setOverLimit(false), 1800);
    return false;
  };

  const changePages = (raw: string) => {
    const text = raw.replace(/\D/g, "").slice(0, 4);
    if (accept(text, choice)) setPagesText(text);
  };

  const changeChoice = (next: Partial<Choice>) => {
    const c = { ...choice, ...next };
    if (accept(pagesText, c)) setChoice(c);
  };

  useEffect(() => () => window.clearTimeout(overTimer.current), []);

  const discard = () => {
    setCover(null);
    fetch("/api/cover/discard", { method: "POST" }).catch(() => {});
  };

  /* ── 붙여넣기 감지 ── */

  useEffect(() => {
    if (!cover) return;
    let stopped = false;
    const timer = window.setInterval(async () => {
      try {
        const data = await (await fetch("/api/cover/watch")).json();
        if (stopped) return;
        if (data.state === "pasted") {
          setCover(null);
          addLogs(log("완료", "작업폴더에 표지를 붙여넣음", "success"));
        } else if (data.state === "none") {
          setCover(null);
        } else if (data.onClipboard === false && coverRef.current?.copied) {
          // 그사이 다른 것을 복사했다. 표지는 아직 작업 폴더에 있다 — 이미 시작된 붙여넣기는 위에서 끝난다.
          setCover((c) => (c ? { ...c, copied: false } : c));
          addLogs(log("주의", "클립보드가 바뀌었습니다 — 표지를 붙여넣으려면 버튼을 다시 누르세요", "warn"));
        }
      } catch {
        // 다음 주기에 다시
      }
    }, 400);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
    // 표지가 생기거나 없어질 때만 다시 건다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cover?.key]);

  /* ── 표지 만들기 ── */

  const make = async (target: "clipboard" | "beside") => {
    if (!ready || making) return;
    if (target === "beside" && !manuscriptOk) return;
    setMaking(target);
    if (target === "clipboard") setCover(null);
    try {
      const res = await fetch("/api/cover/make", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          template: size!.template,
          spine,
          target,
          ...(target === "beside" ? { besidePath: attached, manuscript: true } : {}),
        }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || "표지를 만들지 못했습니다.");
      const what = `책등 ${spine}mm · ${pageW} × ${heightMm}`;
      if (target === "clipboard") {
        setCover({ key, copied: true });
        addLogs(log("생성", `빈 표지 · ${what} → 클립보드 — 작업폴더에 Ctrl+V 하세요`, "success"));
      } else {
        const ms: ManuscriptResult = data.manuscript || { name: baseName(attached) };
        const warnings = ms.warnings || [];
        setLastDir(data.dir || dirName(data.path));
        const entries = [
          log("생성", `1p 표지 ${baseName(data.path)} · ${what} → ${data.dir || dirName(data.path)}`, "success"),
          log("원고", `${ms.name} 1쪽 → 앞면 글상자${ms.engine ? ` (한글 ${ms.engine})` : ""}`, "success"),
        ];
        if (ms.paras && ms.paras.total > 0 && ms.paras.same === ms.paras.total) {
          entries.push(log("확인", `줄 배치 원고와 같음 (${ms.paras.total}문단)`, "success"));
        }
        if (ms.objects) {
          entries.push(log("개체", `떠 있는 개체 ${ms.placed ?? 0}/${ms.objects}개 원래 자리`, ms.placed === ms.objects ? "success" : "warn"));
        }
        entries.push(...warnings.map((w) => log("주의", w, "warn")), ...(ms.notes || []).map((n) => log("참고", n)));
        addLogs(...entries);
      }
    } catch (e: any) {
      addLogs(log("실패", e.message || "표지를 만들지 못했습니다.", "fail"));
    } finally {
      setMaking("");
    }
  };

  /* ── 원고 첨부 ── */

  const pathOf = (file: File): string =>
    (window as any).electronAPI ? (window as any).electronAPI.getPathForFile(file) : (file as any).path;

  const attach = async (paths: string[]) => {
    const list = paths.filter(Boolean);
    if (!list.length || making === "beside") return;
    const p = list.find((x) => MANUSCRIPT_EXT.test(x));
    if (!p) {
      addLogs(log("첨부", "원고는 한글 파일(.hwp, .hwpx)만 넣을 수 있습니다", "warn"));
      return;
    }
    if (list.length > 1) addLogs(log("첨부", `원고는 한 개만 — ${baseName(p)}만 첨부`, "warn"));
    setAttached(p);
    setProbe(null);
    try {
      const res = await fetch("/api/cover/probe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: p }),
      });
      const data = await res.json();
      if (attachedRef.current !== p) return; // 그사이 다른 원고를 첨부했거나 해제함
      if (!data.success) throw new Error(data.error || "원고를 확인하지 못했습니다.");
      const found: Probe = {
        status: data.status,
        message: data.message,
        paperMm: data.paperMm,
        template: data.template,
        label: data.label,
      };
      setProbe(found);
      const paperText = found.paperMm ? mmText(found.paperMm) : "";
      if (found.status !== "ok") {
        addLogs(log("첨부", `${baseName(p)} — ${found.message || "넣을 수 없는 원고"}`, "fail"));
      } else if (!found.template) {
        addLogs(log("첨부", `${baseName(p)} — 원고 용지(${paperText})에 맞는 편집 용지가 없습니다`, "fail"));
      } else {
        const i = info?.sizes.findIndex((x) => x.template === found.template) ?? -1;
        if (i >= 0) setChoice((c) => ({ ...c, size: i }));
        addLogs(log("첨부", `${baseName(p)} · 원고 용지 ${paperText} → 편집 용지 ${found.label}`));
      }
    } catch (e: any) {
      if (attachedRef.current !== p) return;
      setProbe({ status: "error", message: e.message || "원고를 확인하지 못했습니다.", paperMm: null, template: null, label: null });
      addLogs(log("첨부", `${baseName(p)} — ${e.message || "원고를 확인하지 못했습니다."}`, "fail"));
    }
  };

  const detach = () => {
    setAttached("");
    setProbe(null);
  };

  const isFileDrag = (e: DragEvent) => Array.from(e.dataTransfer.types || []).includes("Files");

  const handleDragOver = (e: DragEvent) => {
    if (!isFileDrag(e)) return;
    e.preventDefault();
    if (!dragActive) setDragActive(true);
  };

  const handleDrop = (e: DragEvent) => {
    setDragActive(false);
    if (!isFileDrag(e)) return;
    e.preventDefault();
    attach(Array.from(e.dataTransfer.files).map(pathOf));
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const paths = Array.from(e.target.files || []).map(pathOf);
    e.target.value = "";
    attach(paths);
  };

  const openFolderPath = async (folderPath: string) => {
    if (!folderPath) return;
    try {
      await fetch("/api/open-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: folderPath }),
      });
    } catch (e) {
      console.error(e);
    }
  };

  /* ── 옵션 ── */

  const setPaper = (i: number) => {
    if (!info) return;
    // 같은 그램이 새 용지에도 있으면 그대로(모조지 80g → 뉴플러스 80g)
    const old = paper?.grams[choice.gram]?.gram;
    const g = info.papers[i].grams.findIndex((x) => x.gram === old);
    changeChoice({ paper: i, gram: Math.max(0, g) });
  };

  const resetOptions = () => {
    if (info && accept(pagesText, defaultChoice(info))) setChoice(defaultChoice(info));
  };
  const resetResult = () => {
    setLogs([]);
    setLastDir("");
  };

  /* ── 렌더링 ── */

  const paperOptions = (info?.papers || []).map((p) => ({
    label: p.name,
    note: p.note,
    hint: p.grams.map((g) => g.gram).join(" · ") + "g",
  }));
  const gramOptions = (paper?.grams || []).map((g) => ({ label: `${g.gram}g`, hint: `1장 ${g.thickness} mm` }));
  const sizeOptions = (info?.sizes || []).map((s) => ({
    label: s.label,
    hint: s.ok ? `${(s.baseMm ?? 0) + (spine && !tooThick ? spine : 0)} × ${s.heightMm}` : "원본 오류",
  }));

  const summary: [string, string][] = [
    ["페이지", pages > 0 ? `${pages.toLocaleString()}쪽` : "—"],
    ["용지", paper ? `${paper.name}${paper.note ? ` (${paper.note})` : ""}` : "—"],
    ["두께", gram ? `${gram.gram}g` : "—"],
    ["편집 용지", size?.label ?? "—"],
  ];

  const field = (caption: string, children: React.ReactNode) => (
    <div>
      <div className="mb-1.5 text-[13px] font-semibold text-slate-400">{caption}</div>
      {children}
    </div>
  );

  return (
    <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,7fr)] gap-4 flex-1 min-h-0 relative z-10">
      {/* ===== 옵션 ===== */}
      <section className="bg-well border border-line rounded-2xl p-4 flex flex-col min-h-0">
        <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-3 flex items-center gap-2 shrink-0">
          <Sliders className="w-[18px] h-[18px] text-amber-400" /> 옵션
          <ResetButton onClick={resetOptions} disabled={!info} title="옵션 초기화" />
        </h3>

        <div className="flex flex-col gap-3.5">
          {field(
            "용지 종류",
            <Dropdown icon={paperIcon} options={paperOptions} value={choice.paper} onChange={setPaper} disabled={!info} />
          )}
          {field(
            "용지 두께",
            <Dropdown
              icon={gramIcon}
              options={gramOptions}
              value={choice.gram}
              onChange={(i) => changeChoice({ gram: i })}
              disabled={!info}
            />
          )}
          {field(
            "편집 용지",
            <Dropdown
              icon={sizeIcon}
              options={sizeOptions}
              value={choice.size}
              onChange={(i) => setChoice((c) => ({ ...c, size: i }))}
              disabled={!info}
            />
          )}
          {field(
            "인쇄",
            <div className="grid grid-cols-2 gap-2">
              {[
                { duplex: true, label: "양면" },
                { duplex: false, label: "단면" },
              ].map((o) => {
                const on = choice.duplex === o.duplex;
                return (
                  <button
                    key={o.label}
                    onClick={() => changeChoice({ duplex: o.duplex })}
                    disabled={!info}
                    className={`h-11 rounded-xl border text-base transition-colors no-drag disabled:opacity-50 ${
                      on
                        ? "bg-ink/[0.12] border-ink/15 text-ink font-semibold"
                        : "bg-fill border-transparent hover:bg-fill-strong text-slate-400"
                    }`}
                  >
                    {o.label}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* ===== Right: 표지 파일 / 결과 ===== */}
      <div className="grid grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,2fr)_minmax(0,5fr)] gap-4 min-h-0 min-w-0">
        <div className="grid grid-cols-2 gap-4 min-h-0">
          {/* ----- 페이지수 입력 ----- */}
          <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
            <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
              <Hash className="w-[18px] h-[18px] text-amber-400" /> 페이지수 입력
              <ResetButton onClick={() => setPagesText("")} disabled={!pagesText} title="페이지수 지우기" />
            </h3>

            <label
              className={`flex-1 min-h-0 flex items-center gap-3 px-3.5 rounded-xl border cursor-text transition-colors no-drag ${
                overLimit
                  ? "bg-red-500/[0.12] border-red-400/85"
                  : "bg-yellow-400/[0.09] border-yellow-400/45 focus-within:bg-yellow-400/[0.15] focus-within:border-yellow-400/85"
              }`}
              onMouseDown={(e) => {
                if (e.target !== pagesRef.current) {
                  e.preventDefault();
                  pagesRef.current?.focus();
                  pagesRef.current?.select();
                }
              }}
            >
              <img src={pagesIcon} alt="" draggable={false} className="w-7 h-7 shrink-0" />
              <input
                ref={pagesRef}
                value={pagesText}
                onChange={(e) => changePages(e.target.value)}
                inputMode="numeric"
                placeholder="숫자 입력"
                disabled={!info}
                className="min-w-0 flex-1 bg-transparent outline-none text-[26px] font-bold text-ink placeholder:text-ink/25 placeholder:font-semibold placeholder:text-xl tabular-nums"
              />
              <span className={`shrink-0 text-sm ${overLimit ? "text-red-300 font-semibold" : "text-ink/40"}`}>
                {overLimit ? "분권 필요" : "페이지수"}
              </span>
            </label>

            <div className="mt-2">
              <MakeButton
                text="빈 표지 파일 생성"
                done={!!cover?.copied}
                doneText="생성 / 복사 완료"
                disabled={!ready}
                busy={making === "clipboard"}
                onClick={() => make("clipboard")}
                title={cover?.copied ? "다시 누르면 새로 생성해 복사합니다" : "작업 폴더에 만들어 클립보드에 올립니다 — 탐색기에서 Ctrl+V"}
              />
            </div>
          </section>

          {/* ----- 원고 첨부 ----- */}
          <section
            onDragOver={handleDragOver}
            onDragLeave={() => setDragActive(false)}
            onDrop={handleDrop}
            className={`bg-panel border rounded-2xl p-4 flex flex-col min-h-0 transition-colors ${
              dragActive ? "border-amber-400/60 bg-amber-500/[0.06]" : "border-line"
            }`}
          >
            <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
              <UploadCloud className="w-[18px] h-[18px] text-amber-400" /> 원고 첨부
              <ResetButton onClick={detach} disabled={!attached || making === "beside"} title="첨부 파일 지우기" />
            </h3>

            <input type="file" accept=".hwp,.hwpx" ref={fileInputRef} onChange={handleFileChange} className="hidden" />

            {attached ? (
              <div className="flex-1 min-h-0 flex items-center gap-3 px-3.5 rounded-xl border border-line-strong bg-shade/20">
                <FileText className="w-7 h-7 shrink-0 text-amber-400" />
                <div className="min-w-0 flex-1">
                  <div className="text-base font-semibold text-ink truncate" title={attached}>
                    {baseName(attached)}
                  </div>
                  {manuscriptOk && probe && spine === null ? (
                    <div className="text-[13px] text-amber-300 truncate" title="책등이 들어가므로 페이지수가 있어야 만들 수 있습니다">
                      페이지수를 입력하세요
                    </div>
                  ) : manuscriptOk && probe ? (
                    <div className="text-[13px] text-slate-500 truncate" title={attached}>
                      원고 용지 {probe.paperMm ? mmText(probe.paperMm) : ""} · {dirName(attached)}
                    </div>
                  ) : (
                    <div
                      className={`text-[13px] truncate ${probe ? "text-red-300" : "text-slate-500"}`}
                      title={probe ? manuscriptHint() : dirName(attached)}
                    >
                      {probe ? manuscriptHint() : "원고 확인 중…"}
                    </div>
                  )}
                </div>
                <button
                  onClick={detach}
                  disabled={making === "beside"}
                  className="shrink-0 p-1 rounded-md text-slate-400 hover:bg-red-500/20 hover:text-red-300 disabled:opacity-40 disabled:pointer-events-none no-drag"
                  title="첨부 해제"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            ) : (
              <div
                onClick={() => fileInputRef.current?.click()}
                className={`flex-1 min-h-0 border-2 border-dashed rounded-xl flex items-center gap-3 px-4 transition-all cursor-pointer no-drag ${
                  dragActive ? "border-amber-400 bg-amber-500/10" : "border-line-strong hover:border-ink/20 hover:bg-ink/[0.03]"
                }`}
              >
                <UploadCloud className="w-8 h-8 shrink-0 text-amber-400" />
                <div className="min-w-0">
                  <p className="text-ink text-sm font-medium">HWP/HWPX 첨부</p>
                  <p className="text-slate-500 text-[13px] mt-0.5 truncate">표지로 쓸 원고파일을 첨부하세요</p>
                </div>
              </div>
            )}

            <div className="mt-2">
              <MakeButton
                text="1p 표지 파일 생성"
                disabled={!ready || !manuscriptOk}
                busy={making === "beside"}
                busyText="원고 1쪽을 넣는 중…"
                onClick={() => make("beside")}
                title={spine === null ? "페이지수를 입력하세요(책등 포함)" : manuscriptHint()}
              />
            </div>
          </section>
        </div>

        {/* ----- 진행 및 결과 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <Terminal className="w-[18px] h-[18px] text-amber-400" /> 진행 및 결과
            <ResetButton onClick={resetResult} disabled={logs.length === 0 && !lastDir} title="결과 초기화" />
          </h3>

          <CoverBoard
            spine={spine !== null && !tooThick ? spine : null}
            pageW={pageW || 1}
            pageH={heightMm || 1}
            summary={summary}
          />

          <LogView entries={logs} accent="amber" />

          {lastDir && (
            <div className="flex gap-2 mt-3 shrink-0">
              <button
                onClick={() => openFolderPath(lastDir)}
                className="flex-1 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold flex items-center justify-center gap-1.5 transition-colors no-drag"
              >
                <FolderOpen className="w-[18px] h-[18px]" /> 폴더 열기
              </button>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
