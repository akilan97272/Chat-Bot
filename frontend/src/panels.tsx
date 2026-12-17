import { useEffect, useState } from "react";
import { api, User } from "./api";
import { Form } from "./account";

const btn = "rounded border border-cyan-500/30 px-2 py-1 text-xs";

export function Clock({ tz, name }: { tz: string; name: string }) {
  const [now, setNow] = useState(new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(t); }, []);
  const f = (timeZone: string, o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { timeZone, ...o }).format(now);
  const time: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit", hour12: true };
  const hour = Number(f(tz, { hour: "2-digit", hourCycle: "h23" }));
  const label = tz === "Asia/Kolkata" ? "IST" : new Intl.DateTimeFormat("en-GB", { timeZone: tz, timeZoneName: "short" }).formatToParts(now).find(p => p.type === "timeZoneName")?.value;
  return (
    <div className="text-center">
      <p>Good {hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening"}, {name}!</p>
      <p className="text-4xl text-cyan-200">{f(tz, time)} <span className="text-base">{label}</span></p>
      <p>{f(tz, { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</p>
      <p className="text-xs text-slate-400">UTC: {f("UTC", time)}</p>
    </div>
  );
}

type Session = { id: string; ip: string; agent: string; created_at: number; current: boolean };
export function Sessions() {
  const [list, setList] = useState<Session[]>([]);
  const [error, setError] = useState("");
  const load = () => api("/api/auth/sessions").then(r => r.json()).then(setList).catch(e => setError(e.message));
  const revoke = (id: string) => api(`/api/auth/sessions/${id}`, { method: "DELETE" }).then(load).catch(e => setError(e.message));
  return (
    <details onToggle={e => e.currentTarget.open && load()}>
      <summary className="cursor-pointer text-cyan-300">Sessions</summary>
      {list.map(s => <p key={s.id} className="break-words py-1 text-xs">{s.agent || "Unknown device"}, {s.ip}, {s.created_at ? new Date(s.created_at * 1000).toLocaleString() : "before 3.2"}{" "}
        {s.current ? <b>This device</b> : <button className={btn} onClick={() => revoke(s.id)}>Revoke</button>}</p>)}
      <button className={btn} onClick={() => revoke("others")}>Revoke all other sessions</button>
      {error && <p role="alert" className="text-rose-300">{error}</p>}
    </details>
  );
}

type Account = { id: number; username: string; email: string; role: string; active: boolean; created_at: number };
export function Admin({ me }: { me: number }) {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<Account[]>([]);
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  const load = () => api(`/api/admin/users?q=${encodeURIComponent(q)}`).then(r => r.json()).then(setList).catch(e => setError(e.message));
  useEffect(() => { if (open) load(); }, [open, q]);
  const act = (path: string, method: string, body?: object) => {
    setError("");
    api(`/api/admin/users/${path}`, { method, body: body && JSON.stringify(body) }).then(load).catch(e => setError(e.message));
  };
  if (!open) return <button className={btn} onClick={() => setOpen(true)}>Manage users</button>;
  return (
    <div role="dialog" aria-label="User management" className="fixed inset-0 z-10 space-y-3 overflow-y-auto bg-slate-950 p-4">
      <button className={btn} onClick={() => setOpen(false)}>Close</button>
      <input aria-label="Search users" placeholder="Search users" value={q} onChange={e => setQ(e.target.value)} className="block w-full max-w-sm rounded border border-cyan-500/30 bg-transparent p-2" />
      {error && <p role="alert" className="text-rose-300">{error}</p>}
      <div className="overflow-x-auto">
        <table className="w-full whitespace-nowrap text-left text-sm">
          <thead><tr><th>User</th><th>Role</th><th>Status</th><th>Created</th><th>Actions</th></tr></thead>
          <tbody>{list.map(u => (
            <tr key={u.id} className="border-t border-cyan-500/20">
              <td className="py-2 pr-3">{u.username}<br /><span className="text-slate-400">{u.email}</span></td>
              <td className="pr-3">{u.role}</td><td className="pr-3">{u.active ? "Active" : "Deactivated"}</td>
              <td className="pr-3">{new Date(u.created_at * 1000).toLocaleDateString()}</td>
              <td className="space-x-1">{u.id !== me && <>
                <button className={btn} onClick={() => confirm(`Change role of ${u.username}?`) && act(`${u.id}`, "PATCH", { role: u.role === "admin" ? "user" : "admin" })}>{u.role === "admin" ? "Remove admin" : "Make admin"}</button>
                <button className={btn} onClick={() => confirm(`${u.active ? "Deactivate" : "Activate"} ${u.username}?`) && act(`${u.id}`, "PATCH", { active: !u.active })}>{u.active ? "Deactivate" : "Activate"}</button>
                <button className={btn} onClick={() => { const password = prompt(`Temporary password for ${u.username} (10+ characters)`); if (password) act(`${u.id}/reset-password`, "POST", { password }); }}>Reset password</button>
                <button className={btn} onClick={() => confirm(`Permanently delete ${u.username} and all their conversations?`) && act(`${u.id}?confirm=${encodeURIComponent(u.username)}`, "DELETE")}>Delete</button>
              </>}</td>
            </tr>))}
          </tbody>
        </table>
      </div>
      <div className="max-w-sm"><h2>New account</h2>
        <Form label="Create account" fields={[["username", "Username"], ["email", "Email", "email"], ["display_name", "Display name"], ["password", "Temporary password", "password"]]}
          submit={async v => { await api("/api/admin/users", { method: "POST", body: JSON.stringify(v) }); load(); }} />
      </div>
    </div>
  );
}

type Memory = { id: number; content: string; category: string; importance: number; confidence: number; source_conversation_id: string | null; created_at: number; updated_at: number; conflicts_with: number | null };
const kinds = ["profile", "episodic", "knowledge"];
const date = (s: number) => new Date(s * 1000).toLocaleDateString();
export function Memories({ user, set }: { user: User; set: (v: object) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<Memory[]>([]);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [draft, setDraft] = useState<{ id?: number; content: string; category: string }>({ content: "", category: "profile" });
  const [doomed, setDoomed] = useState(0);
  const [error, setError] = useState("");
  const load = () => api(`/api/memories?q=${encodeURIComponent(q)}&category=${kind}`).then(r => r.json()).then(setList).catch(e => setError(e.message));
  useEffect(() => { if (open) load(); }, [open, q, kind]);
  const act = async (path: string, method: string, body?: object) => {
    try { setError(""); await api(`/api/memories${path}`, { method, body: body && JSON.stringify(body) }); setDraft({ content: "", category: "profile" }); load(); }
    catch (e) { setError((e as Error).message); }
  };
  const field = "rounded border border-cyan-500/30 bg-slate-950 p-2";
  const options = kinds.map(k => <option key={k}>{k}</option>);
  if (!open) return <button className={btn} onClick={() => setOpen(true)}>Memory</button>;
  return (
    <div role="dialog" aria-label="Memory" className="fixed inset-0 z-10 overflow-y-auto bg-slate-950 p-4">
      <div className="mx-auto max-w-2xl space-y-3">
        <button className={btn} onClick={() => setOpen(false)}>Close</button>
        {([["memory_auto", "Extract memories automatically"], ["memory_recall", "Use memories in replies"]] as const).map(([k, label]) =>
          <label key={k} className="block text-sm"><input type="checkbox" checked={user[k]} onChange={e => set({ [k]: e.target.checked }).catch(x => setError(x.message))} /> {label}</label>)}
        <button className={btn} onClick={() => act("/reindex", "POST")}>Re-index</button>
        <div className="flex gap-2">
          <input aria-label="Search memories" placeholder="Search memories" value={q} onChange={e => setQ(e.target.value)} className={`${field} min-w-0 flex-1`} />
          <select aria-label="Category filter" value={kind} onChange={e => setKind(e.target.value)} className={field}><option value="">all</option>{options}</select>
        </div>
        <textarea aria-label="Memory text" placeholder="Something to remember" maxLength={1000} value={draft.content} onChange={e => setDraft({ ...draft, content: e.target.value })} className={`${field} w-full`} />
        <div className="flex gap-2">
          <select aria-label="Category" value={draft.category} onChange={e => setDraft({ ...draft, category: e.target.value })} className={field}>{options}</select>
          <button className={btn} disabled={!draft.content.trim()} onClick={() => act(draft.id ? `/${draft.id}` : "", draft.id ? "PATCH" : "POST", { content: draft.content, category: draft.category })}>{draft.id ? "Save changes" : "Add memory"}</button>
        </div>
        {error && <p role="alert" className="text-rose-300">{error}</p>}
        {!list.length && <p className="text-slate-400">No memories found. Add one here, or say “remember that …” in chat.</p>}
        {list.map(m => (
          <article key={m.id} className="space-y-1 rounded-lg border border-cyan-500/25 p-3">
            <p className="whitespace-pre-wrap break-words">{m.content}</p>
            <p className="text-xs text-slate-400">{m.category}, importance {m.importance}/5, confidence {Math.round(m.confidence * 100)}%, from {m.source_conversation_id ? "a conversation" : "your instruction"}, created {date(m.created_at)}, updated {date(m.updated_at)}</p>
            {m.confidence < 0.7 && <p className="text-sm text-amber-300">Unconfirmed, not used in replies{m.conflicts_with ? `. May contradict #${m.conflicts_with}` : ""}. <button className={btn} onClick={() => act(`/${m.id}`, "PATCH", { confidence: 0.95 })}>Confirm</button></p>}
            <button className={btn} onClick={() => setDraft(m)}>Edit</button>{" "}
            <button className={`${btn} text-rose-300`} onClick={() => doomed === m.id ? act(`/${m.id}`, "DELETE") : setDoomed(m.id)}>{doomed === m.id ? "Confirm delete" : "Delete"}</button>
          </article>))}
      </div>
    </div>
  );
}
