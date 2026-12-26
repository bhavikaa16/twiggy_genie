/**
 * Fetch-based SSE parser supporting Authorization headers (native EventSource
 * cannot send custom Bearer headers).
 */

export interface SSEEvent {
  event: string;
  data: Record<string, unknown>;
}

export async function streamSSE(
  url: string,
  options: RequestInit,
  onEvent: (ev: SSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(url, { ...options, signal });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = (await response.json()) as {
        error?: { message?: string };
        message?: string;
      };
      message = body.error?.message || body.message || message;
    } catch {
      // Keep status message.
    }
    throw new Error(message);
  }
  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processBlock = (block: string) => {
    const trimmed = block.trim();
    if (!trimmed) return;
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    const rawData = dataLines.join("\n");
    try {
      onEvent({
        event: eventName,
        data: JSON.parse(rawData) as Record<string, unknown>,
      });
    } catch {
      onEvent({ event: eventName, data: { text: rawData } });
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sepIdx = buffer.indexOf("\n\n");
    while (sepIdx !== -1) {
      const block = buffer.slice(0, sepIdx);
      buffer = buffer.slice(sepIdx + 2);
      processBlock(block);
      sepIdx = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) {
    processBlock(buffer);
  }
}
