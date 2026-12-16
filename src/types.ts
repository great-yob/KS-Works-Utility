export interface CompressionResult {
  success: boolean;
  fileName: string;
  /** 결과를 저장한 폴더(원본 폴더) — "폴더 열기" 버튼용. */
  outputDir: string;
  originalSize: number;
  compressedSize: number;
  logs: string[];
}

export interface ActiveFileState {
  file: File;
  name: string;
  size: number;
  status: "idle" | "selected" | "compressing" | "success" | "error";
  errorMessage?: string;
  result?: CompressionResult;
  /** 실패했을 때 그때까지의 압축 로그(성공하면 result.logs). */
  logs?: string[];
}

export interface TargetOption {
  id: string;
  label: string;
  value: number; // Size in MB
  badge?: string;
}
