import React, { useState, useRef, DragEvent } from "react";
import { FileText, Sliders, Terminal, AlertCircle, FileUp, CheckCircle, FolderOpen } from "lucide-react";
import { ActiveFileState, TargetOption } from "../types";
import ResetButton from "../components/ResetButton";
import LogView, { fromText, type LogTone } from "../components/LogView";
import { useReportBusy } from "../widget/useWidget";
import { openFolder, readNdjson } from "../api";

/** 서버가 "[태그] 내용"으로 주는 압축 로그의 색. */
const pdfTone = (tag: string): LogTone =>
  tag === "완료" ? "success" : tag === "한계" ? "warn" : tag === "오류" ? "fail" : "info";

const TARGET_OPTIONS: TargetOption[] = [
  { id: "2mb", label: "2 MB", value: 2, badge: "가벼운 전송" },
  { id: "5mb", label: "5 MB", value: 5, badge: "이메일 적합" },
  { id: "10mb", label: "10 MB", value: 10, badge: "포털 대용량" },
  { id: "custom", label: "직접 입력", value: 15, badge: "목표 직접 지정" },
];

export default function PdfCompressor() {
  const [targetSizeId, setTargetSizeId] = useState<string>("5mb");
  const [customSize, setCustomSize] = useState<string>("7");
  const [dragActive, setDragActive] = useState<boolean>(false);
  const [savedFolder, setSavedFolder] = useState<string>("");
  const [fileState, setFileState] = useState<ActiveFileState>({
    file: null as any,
    name: "",
    size: 0,
    status: "idle",
  });

  // 서버가 Ghostscript 출력으로 알려 주는 실제 진행: 몇 번째 시도(설정)의 몇 쪽째인지.
  const [progress, setProgress] = useState<{ attempt: number; dpi: number; q: number; page: number; pages: number } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const getSelectedTargetSizeMB = (): number => {
    if (targetSizeId === "custom") {
      const parsed = parseFloat(customSize);
      return isNaN(parsed) || parsed <= 0 ? 5 : parsed;
    }
    const option = TARGET_OPTIONS.find((o) => o.id === targetSizeId);
    return option ? option.value : 5;
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(true);
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
  };

  const selectFile = (file: File) => {
    setSavedFolder("");
    setFileState({ file, name: file.name, size: file.size, status: "selected" });
  };

  const handleDrop = async (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);

    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      const file = e.dataTransfer.files[0];
      if (file.type === "application/pdf" || file.name.endsWith(".pdf")) {
        selectFile(file);
      } else {
        setFileState({
          file: null as any,
          name: "",
          size: 0,
          status: "error",
          errorMessage: "PDF 형식의 파일만 업로드할 수 있습니다.",
        });
      }
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      selectFile(e.target.files[0]);
    }
  };

  const triggerCompression = async () => {
    const file = fileState.file;
    if (!file) return;

    setProgress(null);
    setFileState((prev) => ({ ...prev, status: "compressing", result: undefined, logs: undefined }));

    const targetMB = getSelectedTargetSizeMB();
    // 원본을 그 자리에서 읽는다(파일을 서버로 올리지 않음) — 경로는 Electron에서만 얻는다.
    const originalPath = window.electronAPI?.getPathForFile(file) || "";

    try {
      if (!originalPath) throw new Error("파일 경로를 알 수 없습니다. 앱에서 파일을 다시 첨부해 주세요.");
      const response = await fetch("/api/compress", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: originalPath, targetSize: targetMB }),
      });

      if (!response.ok || !response.body) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || "압축을 시작하지 못했습니다.");
      }

      let result: any = null;
      let failure: { error: string; logs: string[] } | null = null;
      await readNdjson(response, (data) => {
        if (data.event === "progress") setProgress({ attempt: data.attempt, dpi: data.dpi, q: data.q, page: data.page, pages: data.pages });
        else if (data.event === "complete") result = data;
        else if (data.event === "error") failure = { error: data.error, logs: data.logs || [] };
      });
      if (failure) {
        const f: { error: string; logs: string[] } = failure;
        setFileState((prev) => ({ ...prev, status: "error", errorMessage: f.error, logs: f.logs }));
        return;
      }
      if (!result) throw new Error("압축 결과를 받지 못했습니다.");
      setSavedFolder(result.outputDir || "");
      setFileState((prev) => ({ ...prev, status: "success", result: { success: true, ...result } }));
    } catch (err: any) {
      setFileState((prev) => ({
        ...prev,
        status: "error",
        errorMessage: err.message || "서버 통신 중 에러가 발생했습니다.",
      }));
    }
  };

  // --- Per-column resets ---
  const resetOptions = () => {
    setTargetSizeId("5mb");
    setCustomSize("7");
  };

  const resetFiles = () => {
    setSavedFolder("");
    setFileState({ file: null as any, name: "", size: 0, status: "idle" });
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const resetResult = () => {
    setProgress(null);
    setSavedFolder("");
    setFileState((prev) =>
      prev.file
        ? { ...prev, status: "selected", result: undefined, errorMessage: undefined, logs: undefined }
        : { file: null as any, name: "", size: 0, status: "idle" }
    );
  };

  const formatSize = (bytes: number): string => {
    if (bytes === 0) return "0 Bytes";
    const k = 1024;
    const sizes = ["Bytes", "KB", "MB", "GB"];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + " " + sizes[i];
  };

  const busy = fileState.status === "compressing";
  useReportBusy(busy); // 독의 작업 중 점
  const R = 34;
  const C = 2 * Math.PI * R;
  const pct = progress && progress.pages ? Math.round((progress.page / progress.pages) * 100) : 0;

  return (
    <div className="grid grid-cols-[3fr_7fr] gap-4 flex-1 min-h-0 relative z-10">

      {/* ===== 옵션 ===== */}
      <section className="bg-well border border-line rounded-2xl p-4 flex flex-col min-h-0">
        <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-3 flex items-center gap-2 shrink-0">
          <Sliders className="w-[18px] h-[18px] text-blue-400" /> 옵션
          <ResetButton onClick={resetOptions} title="옵션 초기화" />
          </h3>
        <div className="flex-1 overflow-auto terminal-scroll pr-1 -mr-1">
          <div className="grid grid-cols-1 gap-2">
            {TARGET_OPTIONS.map((option) => (
              <button
                key={option.id}
                id={`target-opt-${option.id}`}
                onClick={() => setTargetSizeId(option.id)}
                disabled={busy}
                className={`px-3 py-2.5 rounded-xl border transition-all text-left no-drag disabled:opacity-50 ${targetSizeId === option.id
                    ? "bg-blue-500/20 border-blue-400/30 text-blue-400 font-semibold shadow-md shadow-blue-500/15"
                    : "bg-fill border-transparent hover:bg-fill-strong text-slate-300 font-medium"
                  }`}
              >
                <span className="block text-base">{option.label}</span>
                <span className="text-[13px] opacity-70">{option.badge}</span>
              </button>
            ))}
          </div>

          {targetSizeId === "custom" && (
            <div className="mt-2 bg-fill border border-line-strong p-3 rounded-xl">
              <input
                id="custom-size-input"
                type="number"
                step="0.1"
                min="0.5"
                max="500"
                value={customSize}
                disabled={busy}
                onChange={(e) => setCustomSize(e.target.value)}
                className="bg-shade/40 border border-line-strong rounded-lg py-1.5 px-3 text-base focus:outline-none focus:border-blue-400 text-blue-300 w-full no-drag"
                placeholder="MB"
              />
              <span className="text-[13px] text-slate-400 mt-1 block">MB 단위로 입력</span>
            </div>
          )}
        </div>
      </section>

      {/* ===== Right: 파일(2) / 결과(3) ===== */}
      <div className="grid grid-rows-[minmax(0,2fr)_minmax(0,5fr)] gap-4 min-h-0">

        {/* ----- 파일 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <FileText className="w-[18px] h-[18px] text-blue-400" /> 파일
            <ResetButton onClick={resetFiles} disabled={busy} title="파일 초기화" />
          </h3>

          <div className="flex-1 flex flex-col min-h-0">
            {!fileState.file ? (
              <div
                id="dropzone"
                onDragOver={handleDragOver}
                onDragLeave={handleDragLeave}
                onDrop={handleDrop}
                onClick={() => fileInputRef.current?.click()}
                className={`flex-1 min-h-[70px] border-2 border-dashed rounded-2xl flex flex-col items-center justify-center text-center px-3 transition-all cursor-pointer no-drag ${dragActive
                    ? "border-blue-400 bg-blue-500/10"
                    : "border-line-strong hover:border-ink/20 hover:bg-ink/[0.03]"
                  }`}
              >
                <input id="file-input" type="file" ref={fileInputRef} onChange={handleFileChange} accept=".pdf,application/pdf" className="hidden" />
                <FileUp className="w-7 h-7 text-blue-400 mb-1.5" />
                <p className="text-ink text-sm font-medium">PDF 파일 첨부</p>
              </div>
            ) : (
              <div className="flex-1 flex flex-col gap-2 min-h-0 justify-center">
                <div className="flex items-center gap-2 bg-fill rounded-xl p-2.5 min-w-0">
                  <FileText className="w-7 h-7 text-blue-400 shrink-0" />
                  <div className="min-w-0 text-left">
                    <p className="text-ink text-sm font-semibold truncate">{fileState.name}</p>
                    <p className="text-slate-400 text-[13px]">{formatSize(fileState.size)}</p>
                  </div>
                </div>
                {fileState.status === "selected" && (
                  <button
                    onClick={triggerCompression}
                    className="w-full bg-amber-500 hover:bg-amber-400 text-slate-900 font-bold py-2.5 rounded-xl shadow-lg shadow-amber-900/30 transition-all active:scale-95 no-drag"
                  >
                    압축 시작
                  </button>
                )}
                {fileState.status === "compressing" && (
                  <p className="text-amber-400 text-sm text-center animate-pulse">압축 진행 중…</p>
                )}
                {fileState.status === "success" && (
                  <p className="text-emerald-400 text-sm text-center flex items-center justify-center gap-1">
                    <CheckCircle className="w-[18px] h-[18px]" /> 완료
                  </p>
                )}
              </div>
            )}
          </div>

        </section>

        {/* ----- 진행 및 결과 ----- */}
        <section className="bg-panel border border-line rounded-2xl p-4 flex flex-col min-h-0">
          <h3 className="text-slate-300 text-[15px] font-bold tracking-wide mb-2 flex items-center gap-2 shrink-0">
            <Terminal className="w-[18px] h-[18px] text-blue-400" /> 진행 및 결과
            <ResetButton onClick={resetResult} disabled={busy} title="결과 초기화" />
          </h3>

          {/* status block (compact) */}
          <div className="shrink-0 mb-3 flex items-center justify-center min-h-[64px]">
            {fileState.status === "compressing" && (
              <div className="flex items-center gap-4">
                <div className="relative w-20 h-20">
                  <svg className="w-full h-full transform -rotate-90">
                    <circle cx="40" cy="40" r={R} className="stroke-ink/10" strokeWidth="6" fill="transparent" />
                    <circle cx="40" cy="40" r={R} className="stroke-amber-400" strokeWidth="6" fill="transparent" strokeDasharray={C} strokeDashoffset={C * (1 - pct / 100)} strokeLinecap="round" />
                  </svg>
                  <div className="absolute inset-0 flex items-center justify-center font-bold text-lg">{pct}%</div>
                </div>
                <div>
                  <p className="text-amber-400 text-base font-semibold">
                    {progress ? `시도 ${progress.attempt} · ${progress.dpi} DPI · JPEG ${progress.q}` : "준비 중…"}
                  </p>
                  {progress && progress.pages > 0 && (
                    <p className="text-slate-400 text-sm mt-0.5">{progress.page} / {progress.pages}쪽</p>
                  )}
                </div>
              </div>
            )}
            {fileState.status === "success" && fileState.result && (
              <div className="flex flex-wrap items-center justify-center gap-2">
                <span className="flex items-center gap-1 text-emerald-400 font-bold text-base"><CheckCircle className="w-5 h-5" /> 압축 성공</span>
                <span className="bg-fill px-2.5 py-1 rounded-lg text-sm text-slate-300">원본 {formatSize(fileState.result.originalSize)}</span>
                <span className="bg-emerald-500/10 text-emerald-300 px-2.5 py-1 rounded-lg text-sm font-semibold">결과 {formatSize(fileState.result.compressedSize)}</span>
              </div>
            )}
            {fileState.status === "error" && (
              <div className="flex flex-col items-center gap-1 text-center">
                <AlertCircle className="w-7 h-7 text-red-400" />
                <p className="text-slate-400 text-sm px-2">{fileState.errorMessage}</p>
              </div>
            )}
            {(fileState.status === "idle" || fileState.status === "selected") && (
              <p className="text-slate-600 text-sm text-center px-2">
                {fileState.status === "selected" ? "‘압축 시작’을 누르면 결과가 표시됩니다" : "파일을 추가하면 시작할 수 있습니다"}
              </p>
            )}
          </div>

          {/* log window */}
          <LogView
            entries={(fileState.result?.logs || fileState.logs || []).map((l: string) => fromText(l, pdfTone))}
            accent="blue"
          />

          {/* actions */}
          <div className="flex gap-2 mt-3 shrink-0">
            {fileState.status === "success" && savedFolder && (
              <button
                onClick={() => openFolder(savedFolder)}
                className="flex-1 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold flex items-center justify-center gap-1.5 transition-colors no-drag"
              >
                <FolderOpen className="w-[18px] h-[18px]" /> 폴더 열기
              </button>
            )}
          </div>
        </section>

      </div>
    </div>
  );
}
