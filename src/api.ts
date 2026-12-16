/**
 * 화면들이 같이 쓰는 서버 호출 도우미.
 */

/**
 * NDJSON 응답(한 줄에 JSON 하나)을 끝까지 읽으며 줄마다 onEvent를 부른다. 청크 경계에서 잘린 줄은
 * 다음 청크와 이어 붙이고(줄 버퍼), 빈 줄·깨진 줄은 건너뛴다. onEvent에서 난 예외는 호출한 쪽으로 간다.
 */
export async function readNdjson(response: Response, onEvent: (data: any) => void): Promise<void> {
  const reader = response.body?.getReader();
  if (!reader) throw new Error("서버 응답을 읽을 수 없습니다.");
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
    const parts = buffer.split("\n");
    buffer = done ? "" : parts.pop() ?? "";
    for (const line of parts) {
      if (!line.trim()) continue;
      let data: any;
      try {
        data = JSON.parse(line);
      } catch {
        continue; // 깨진 줄은 무시
      }
      onEvent(data);
    }
    if (done) break;
  }
}

/** 탐색기로 폴더를 연다(결과 패널의 "폴더 열기"). */
export async function openFolder(folderPath: string): Promise<void> {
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
}
