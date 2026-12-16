import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { motion, MotionConfig } from "framer-motion";
import { Copy, Check, Pencil, Trash2, PanelLeft, Plus, RotateCcw, Send, Square } from "lucide-react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import highlight from "rehype-highlight";
import { api, streamChat, Msg, Chat } from "./api";
import "./index.css";

type Status = "idle" | "thinking" | "responding" | "offline";
const load = async <T,>(path: string, pw: string, init?: RequestInit): Promise<T> => (await api(path, pw, init)).json();
const uid = () => Math.random().toString(36).slice(2);

function Orb({ status }: { status: Status }) {
  const speed = { idle: 6, thinking: 1.2, responding: 0.7, offline: 0 }[status];
  const color = status === "offline" ? "#64748b" : "#22d3ee";
  return (
    <div className="relative size-40" role="img" aria-label={`Assistant ${status}`}>
      {[0, 14, 30].map((inset, i) => (
        <motion.div key={`${status}${i}`} className="absolute rounded-full border-2"
          style={{ inset, borderColor: color, borderTopColor: "transparent", boxShadow: `0 0 18px ${color}55` }}
          animate={speed ? { rotate: i % 2 ? -360 : 360 } : {}} transition={{ duration: speed * (i + 1), repeat: Infinity, ease: "linear" }} />
      ))}
      <motion.div className="absolute inset-12 rounded-full" style={{ background: `radial-gradient(${color}, transparent 70%)` }}
        animate={speed ? { scale: [0.85, 1.15, 0.85] } : {}} transition={{ duration: speed, repeat: Infinity }} />
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    // navigator.clipboard is missing on plain-HTTP hosts, so fall back.
    if (navigator.clipboard) await navigator.clipboard.writeText(text);
    else {
      const t = document.createElement("textarea");
      t.value = text; document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
    }
    setDone(true); setTimeout(() => setDone(false), 1500);
  };
  return <button onClick={copy} aria-label="Copy response">{done ? <Check size={15} /> : <Copy size={15} />}</button>;
}

function App() {
  const [password, setPassword] = useState(sessionStorage.getItem("pw") ?? "");
  const [draftPw, setDraftPw] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [model, setModel] = useState("");
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [status, setStatus] = useState<Status>("idle");
  const [online, setOnline] = useState(true);
  const [error, setError] = useState("");
  const [sidebar, setSidebar] = useState(window.innerWidth > 768);
  const abort = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [chats, setChats] = useState<Chat[]>([]);
  const [active, setActive] = useState("");
  const [editing, setEditing] = useState<{ id: string; title: string } | null>(null);
  const view = useRef(0); // bumps on every switch, so late responses are ignored
  const busy = status === "thinking" || status === "responding";

  useEffect(() => {
    const check = () => fetch("/api/health").then(r => r.json()).then(h => setOnline(h.ollama)).catch(() => setOnline(false));
    check(); const t = setInterval(check, 10000); return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (!password) return;
    api("/api/models", password).then(r => r.json()).then(d => {
      sessionStorage.setItem("pw", password); setError(""); setModels(d.models);
      setModel(m => m || (d.models.includes(d.default) ? d.default : d.models[0] ?? ""));
    }).catch(e => {
      setError(e.message);
      if (e.message === "Wrong password") { sessionStorage.removeItem("pw"); setPassword(""); }
    });
  }, [password, online]);
  useEffect(() => { if (stick.current) scroller.current?.scrollTo(0, scroller.current.scrollHeight); }, [messages]);

  const refresh = () => load<Chat[]>("/api/conversations", password).then(setChats).catch(e => setError(e.message));
  useEffect(() => { if (password) refresh(); }, [password, online]);

  function leave() {
    abort.current?.abort(); abort.current = null; view.current++;
    setStatus("idle"); setError("");
    if (window.innerWidth <= 768) setSidebar(false);
    return view.current;
  }
  function reset() { leave(); setActive(""); setMessages([]); localStorage.removeItem("chat"); }
  async function open(id: string) {
    const ticket = leave();
    setActive(id); setMessages([]); localStorage.setItem("chat", id); stick.current = true;
    try {
      const c = await load<{ messages: Msg[]; model: string }>(`/api/conversations/${id}`, password);
      if (ticket !== view.current) return;
      setMessages(c.messages);
      if (models.includes(c.model)) setModel(c.model);
    } catch (e) { if (ticket === view.current) { reset(); setError((e as Error).message); } }
  }
  useEffect(() => { const id = localStorage.getItem("chat"); if (password && id) open(id); }, [password]);

  async function run(content?: string) {
    const controller = new AbortController();
    abort.current = controller; stick.current = true;
    const ticket = view.current, current = () => ticket === view.current;
    // Regenerating replaces the last reply; a new message is appended.
    const history: Msg[] = content === undefined
      ? (messages.at(-1)?.role === "assistant" ? messages.slice(0, -1) : messages)
      : [...messages, { id: uid(), role: "user", content, time: Date.now() }];
    const reply: Msg = { id: uid(), role: "assistant", content: "", time: Date.now() };
    setMessages([...history, reply]); setStatus("thinking"); setError("");
    let id = active;
    try {
      if (!id) {
        id = (await load<Chat>("/api/conversations", password, { method: "POST" })).id;
        if (!current()) return;
        setActive(id); localStorage.setItem("chat", id);
      }
      await streamChat(password, model, { conversation_id: id, content, regenerate: content === undefined }, controller.signal, text => {
        if (!current()) return;
        reply.content += text; setStatus("responding"); setMessages([...history, { ...reply }]);
        if (reply.content === text) refresh(); // title appears as soon as the reply starts
      });
    } catch (e) {
      if (current()) {
        if (!controller.signal.aborted) setError((e as Error).message);
        if (!reply.content) setMessages(content === undefined ? messages : history);
        else setMessages([...history, { ...reply, partial: true }]);
      }
    }
    if (current()) setStatus("idle");
    refresh();
  }
  function send() {
    const content = input.trim();
    if (!content || busy || !model || !online) return;
    setInput(""); run(content);
  }
  async function rename() {
    if (!editing) return;
    const { id, title } = editing;
    setEditing(null);
    if (!title.trim()) return;
    await api(`/api/conversations/${id}`, password, { method: "PATCH", body: JSON.stringify({ title }) }).catch(e => setError(e.message));
    refresh();
  }
  async function remove(c: Chat) {
    if (!confirm(`Delete "${c.title}" and its messages?`)) return;
    if (c.id === active) reset();
    await api(`/api/conversations/${c.id}`, password, { method: "DELETE" }).catch(e => setError(e.message));
    refresh();
  }

  const shown: Status = online ? status : "offline";
  const panel = "border border-cyan-500/25 bg-cyan-950/20 rounded-xl";

  if (!password) return (
    <main className="grid h-dvh place-items-center p-6">
      <form className={`${panel} w-full max-w-xs space-y-3 p-6`} onSubmit={e => { e.preventDefault(); setPassword(draftPw); }}>
        <h1 className="text-xl tracking-widest text-cyan-300">JARVIS</h1>
        <input type="password" autoFocus aria-label="Password" placeholder="Password" value={draftPw} onChange={e => setDraftPw(e.target.value)} className={`${panel} w-full p-2`} />
        <button className="w-full rounded-lg bg-cyan-400 p-2 text-slate-950">Unlock</button>
        {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
      </form>
    </main>
  );

  return (
    <div className="flex h-dvh">
      {sidebar && (
        <aside className="flex w-56 shrink-0 flex-col gap-3 border-r border-cyan-500/20 p-3">
          <h1 className="tracking-widest text-cyan-300">JARVIS</h1>
          <button onClick={reset} className={`${panel} flex items-center gap-2 p-2`}><Plus size={16} />New conversation</button>
          <nav aria-label="Conversation history" className="min-h-0 flex-1 space-y-1 overflow-y-auto">
            {chats.map(c => (
              <div key={c.id} className={`flex items-center gap-1 rounded-lg border p-1 text-sm ${c.id === active ? "border-cyan-400/60 bg-cyan-400/10" : "border-transparent"}`}>
                {editing?.id === c.id
                  ? <input autoFocus aria-label="Conversation title" maxLength={120} value={editing.title} className="w-full bg-transparent outline-none"
                      onChange={e => setEditing({ id: c.id, title: e.target.value })} onBlur={rename}
                      onKeyDown={e => { if (e.key === "Enter") rename(); if (e.key === "Escape") setEditing(null); }} />
                  : <>
                      <button onClick={() => c.id !== active && open(c.id)} aria-current={c.id === active} title={c.title} className="min-w-0 flex-1 truncate text-left">{c.title}</button>
                      <button onClick={() => setEditing({ id: c.id, title: c.title })} aria-label={`Rename ${c.title}`} className="text-slate-400"><Pencil size={13} /></button>
                      <button onClick={() => remove(c)} aria-label={`Delete ${c.title}`} className="text-slate-400"><Trash2 size={13} /></button>
                    </>}
              </div>
            ))}
          </nav>
          <p className="text-xs text-slate-400">Ollama {online ? "connected" : "offline"}</p>
        </aside>
      )}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 p-3">
          <button onClick={() => setSidebar(!sidebar)} aria-label="Toggle sidebar"><PanelLeft size={18} /></button>
          <span className="text-sm capitalize text-cyan-200">{shown}</span>
          <select aria-label="Model" value={model} disabled={busy} onChange={e => setModel(e.target.value)} className={`${panel} ml-auto max-w-[55%] p-1 text-sm`}>
            {models.map(m => <option key={m} className="bg-slate-900">{m}</option>)}
          </select>
        </header>
        <div ref={scroller} className="flex-1 overflow-y-auto px-4"
          onScroll={e => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60; }}>
          <div className="mx-auto max-w-3xl space-y-4 pb-4">
            {!messages.length && <div className="flex flex-col items-center gap-6 pt-20"><Orb status={shown} /><p className="text-lg">At your service. What are we working on?</p></div>}
            {messages.map((m, i) => (
              <article key={m.id} className={m.role === "user" ? "ml-auto w-fit max-w-[85%] rounded-xl bg-blue-600/30 p-3" : `${panel} p-3`}>
                {m.role === "user" ? <p className="whitespace-pre-wrap">{m.content}</p>
                  : <div className="md">{m.content ? <Markdown remarkPlugins={[gfm]} rehypePlugins={[highlight]}>{m.content}</Markdown> : <p className="animate-pulse text-cyan-300">Thinking…</p>}</div>}
                <footer className="mt-2 flex gap-3 text-xs text-slate-400">
                  <time>{new Date(m.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</time>
                  {m.partial && !busy && <span>Stopped early</span>}
                  {m.role === "assistant" && m.content && <CopyButton text={m.content} />}
                  {m.role === "assistant" && i === messages.length - 1 && !busy && <button onClick={() => run()} aria-label="Regenerate response"><RotateCcw size={15} /></button>}
                </footer>
              </article>
            ))}
            {!busy && messages.at(-1)?.role === "user" && <button onClick={() => run()} className={`${panel} flex items-center gap-2 px-3 py-1 text-sm`}><RotateCcw size={14} />Retry</button>}
          </div>
        </div>
        <div className="mx-auto w-full max-w-3xl p-3">
          {error && <p role="alert" className="mb-2 text-sm text-rose-300">{error}</p>}
          <div className={`${panel} flex items-end gap-2 p-2`}>
            <textarea rows={2} value={input} maxLength={20000} aria-label="Message" placeholder="Message JARVIS" onChange={e => setInput(e.target.value)}
              onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
              className="min-w-0 flex-1 resize-none bg-transparent p-1 outline-none" />
            {busy ? <button onClick={() => abort.current?.abort()} aria-label="Stop generating" className="rounded-lg bg-rose-400 p-2 text-slate-950"><Square size={18} /></button>
              : <button onClick={send} disabled={!input.trim() || !model || !online} aria-label="Send" className="rounded-lg bg-cyan-400 p-2 text-slate-950 disabled:opacity-40"><Send size={18} /></button>}
          </div>
        </div>
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<MotionConfig reducedMotion="user"><App /></MotionConfig>);
