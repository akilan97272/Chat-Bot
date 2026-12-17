export type Msg = { id: string; role: "user" | "assistant"; content: string; time: number; partial?: boolean; memories?: string[]; sources?: Source[] };
export type Source = { n: number; title: string; url: string; published: string; preview: string; partial: boolean };
export type Meta = { memories?: string[]; sources?: Source[]; status?: string; notice?: string };
export type Chat = { id: string; title: string; model: string };

export type User = { id: number; display_name: string; role: string; assistant_name: string | null; csrf: string; timezone: string; memory_auto: boolean; memory_recall: boolean };
let csrf = "";
export const setCsrf = (t: string) => { csrf = t; };

export async function api(path: string, init: RequestInit = {}) {
  const res = await fetch(path, { ...init, headers: { "Content-Type": "application/json", "X-Requested-With": "jarvis", "X-CSRF-Token": csrf } });
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    const message = Array.isArray(detail) ? detail.map(d => `${d.loc.at(-1)}: ${d.msg}`).join("; ") : detail;
    throw Object.assign(new Error(message ?? `Request failed (${res.status})`), { status: res.status });
  }
  return res;
}

export async function streamChat(model: string, body: { conversation_id: string; content?: string; regenerate?: boolean; web?: boolean; research?: boolean }, signal: AbortSignal, onText: (t: string) => void, onMeta: (m: Meta) => void) {
  const res = await api("/api/chat", {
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
      if (data.text === undefined) onMeta(data);
      else onText(data.text);
    }
  }
  throw new Error("The reply was cut off.");
}
