export type Msg = { id: string; role: "user" | "assistant"; content: string; time: number; partial?: boolean };
export type Chat = { id: string; title: string; model: string };

export async function api(path: string, password: string, init: RequestInit = {}) {
  const res = await fetch(path, { ...init, headers: { "Content-Type": "application/json", Authorization: `Bearer ${password}` } });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `Request failed (${res.status})`);
  return res;
}

export async function streamChat(password: string, model: string, body: { conversation_id: string; content?: string; regenerate?: boolean }, signal: AbortSignal, onText: (t: string) => void) {
  const res = await api("/api/chat", password, {
    method: "POST", signal,
    body: JSON.stringify({ model, ...body }),
  });
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop()!;
    for (const e of events) {
      const data = JSON.parse(e.slice(6));
      if (data.error) throw new Error(data.error);
      if (data.done) return;
      onText(data.text);
    }
  }
  throw new Error("The reply was cut off.");
}
