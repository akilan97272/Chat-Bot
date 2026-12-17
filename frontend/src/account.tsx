import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { api, setCsrf, User } from "./api";
import { Admin, Memories, Sessions, WebHistory } from "./panels";

const box = "w-full rounded-lg border border-cyan-500/30 bg-slate-950/60 p-3 outline-none focus:border-cyan-300";
const main = "w-full rounded-lg bg-cyan-400 p-3 font-semibold text-slate-950 disabled:opacity-50";
type Fields = Record<string, string>;

export function Form({ fields, label, submit }: { fields: [string, string, string?][]; label: string; submit: (v: Fields) => Promise<void> }) {
  const [note, setNote] = useState({ text: "", bad: false });
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const values = Object.fromEntries(new FormData(form)) as Fields;
    if ("confirm" in values && values.confirm !== values.password) return setNote({ text: "Passwords don’t match.", bad: true });
    delete values.confirm;
    setBusy(true); setNote({ text: "", bad: false });
    try { await submit(values); setNote({ text: "Done", bad: false }); form.reset(); }
    catch (err) { setNote({ text: (err as Error).message, bad: true }); }
    finally { setBusy(false); }
  }
  return (
    <form onSubmit={send} className="space-y-3">
      {fields.map(([name, text, type]) => (
        <label key={name} className="block text-sm text-slate-300">{text}
          <input name={name} required type={type === "password" && show ? "text" : type ?? "text"} list={name === "timezone" ? "zones" : undefined}
            autoComplete={type === "password" ? (name === "password" || name === "current" ? "current-password" : "new-password") : name}
            className={`${box} mt-1`} />
        </label>))}
      {fields.some(f => f[2] === "password") && <button type="button" aria-pressed={show} onClick={() => setShow(!show)} className="text-sm text-cyan-300 underline">{show ? "Hide password" : "Show password"}</button>}
      {note.text && <p role={note.bad ? "alert" : "status"} className={`text-sm ${note.bad ? "text-rose-300" : "text-emerald-300"}`}>{note.text}</p>}
      <button disabled={busy} className={main}>{busy ? "Please wait…" : label}</button>
    </form>
  );
}

const sections = ["General", "Profile", "Appearance", "Memory", "Web", "Security", "Sessions", "Administration"];

function Settings({ user, rename, logout, call, error }: { user: User; rename: (v: Fields) => Promise<void>; logout: () => void; call: (p: string, m: string, b?: object) => Promise<Response>; error: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  const downOutside = useRef(false);
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState("General");
  // showModal() gives the backdrop, Escape, focus containment and an inert background.
  useEffect(() => { if (open) ref.current?.showModal(); }, [open]);
  const unsaved = () => [...ref.current!.querySelectorAll<HTMLInputElement>("input:not([type=checkbox]), textarea")].some(el => el.value);
  return (<>
    <button onClick={() => setOpen(true)} aria-haspopup="dialog" className="rounded-lg border border-cyan-500/25 p-2 text-sm">Settings</button>
    {open && <dialog ref={ref} aria-labelledby="settings-title" onClose={() => setOpen(false)}
      onMouseDown={e => { downOutside.current = e.target === ref.current; }}
      onClick={e => { if (downOutside.current && e.target === ref.current && !unsaved()) ref.current!.close(); }}
      className="m-auto h-[min(40rem,92dvh)] w-[min(56rem,96vw)] max-w-none rounded-2xl border border-cyan-500/30 bg-slate-950 p-0 text-slate-100 backdrop:bg-black/70">
      <div className="flex h-full flex-col">
        <header className="flex items-center justify-between border-b border-cyan-500/20 p-4">
          <h1 id="settings-title" className="text-lg text-cyan-300">Settings</h1>
          <button onClick={() => ref.current!.close()} aria-label="Close settings" className="rounded px-2 text-xl">×</button>
        </header>
        <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
          <nav aria-label="Settings sections" className="flex shrink-0 gap-1 overflow-x-auto border-cyan-500/20 p-2 sm:w-44 sm:flex-col sm:border-r">
            {sections.filter(x => x !== "Administration" || user.role === "admin").map(x =>
              <button key={x} onClick={() => setTab(x)} aria-current={tab === x ? "page" : undefined}
                className={`whitespace-nowrap rounded-lg px-3 py-2 text-left text-sm ${tab === x ? "bg-cyan-400/15 text-cyan-200" : "text-slate-300"}`}>{x}</button>)}
          </nav>
          <section key={tab} aria-label={tab} className="min-h-0 min-w-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4">
            {tab === "General" && <>
              <p>Signed in as {user.display_name}</p>
              <Form fields={[["assistant_name", "Assistant name"]]} label="Save name" submit={rename} />
              <button className="underline" onClick={() => rename({ assistant_name: "JARVIS" })}>Restore default name</button>
              <button className={box} onClick={logout}>Sign out</button>
            </>}
            {tab === "Profile" && <>
              <Form fields={[["display_name", "Display name"]]} label="Save profile" submit={rename} />
              <datalist id="zones">{Intl.supportedValuesOf("timeZone").concat("Asia/Kolkata").map(z => <option key={z} value={z} />)}</datalist>
              <p className="text-sm">Current timezone: {user.timezone}</p>
              <Form fields={[["timezone", "New timezone"]]} label="Save timezone" submit={rename} />
            </>}
            {tab === "Appearance" && <p className="text-slate-400">JARVIS has one dark theme. There are no appearance options yet.</p>}
            {tab === "Memory" && <Memories user={user} set={v => rename(v as Fields)} />}
            {tab === "Web" && <WebHistory />}
            {tab === "Security" && <Form fields={[["current", "Current password", "password"], ["new", "New password (10+ characters)", "password"]]} label="Change password"
              submit={async v => { await call("/api/auth/change-password", "POST", v); }} />}
            {tab === "Sessions" && <Sessions />}
            {tab === "Administration" && user.role === "admin" && <Admin me={user.id} />}
            {error && <p role="alert" className="text-rose-300">{error}</p>}
          </section>
        </div>
      </div>
    </dialog>}
  </>);
}

export function Root({ App }: { App: (p: { user: User; account: ReactNode }) => ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<{ needs_setup: boolean; open: boolean } | null>(null);
  const [joining, setJoining] = useState(false);
  const [error, setError] = useState("");
  const accept = (u: User) => { setCsrf(u.csrf); setUser(u); };
  const call = async (path: string, method: string, body?: object) => api(path, { method, body: body && JSON.stringify(body) });

  useEffect(() => {
    api("/api/auth/status").then(r => r.json()).then(setStatus).catch(e => setError(e.message));
    api("/api/auth/me").then(r => r.json()).then(accept).catch(() => {});
  }, []);
  useEffect(() => { document.title = user?.assistant_name || "JARVIS"; }, [user]);

  const rename = async (v: Fields) => accept(await (await call("/api/auth/me", "PATCH", v)).json());
  async function logout() {
    try { await call("/api/auth/logout", "POST"); localStorage.removeItem("chat"); location.reload(); }
    catch (e) { setError((e as Error).message); }
  }
  const card = (children: ReactNode) => (
    <main className="grid min-h-dvh place-items-center p-6"><div className="w-full max-w-xs space-y-3">{children}</div></main>
  );

  if (user && !user.assistant_name) return card(<>
    <h1 className="text-xl text-cyan-300">Name your assistant</h1>
    <Form fields={[["assistant_name", "Assistant name"]]} label="Save name" submit={rename} />
    <button className="text-sm underline" onClick={() => rename({ assistant_name: "JARVIS" }).catch(e => setError(e.message))}>Keep JARVIS</button>
    {error && <p role="alert" className="text-rose-300">{error}</p>}
  </>);

  if (user) return <App user={user} account={<Settings user={user} rename={rename} logout={logout} call={call} error={error} />} />;

  if (!status) return card(<p role="status">{error || "Connecting…"}</p>);
  const signup = status.needs_setup || joining;
  const closed = joining && !status.needs_setup && !status.open;
  const submit = async (v: Fields) => accept(await (await call(`/api/auth/${signup ? "register" : "login"}`, "POST", v)).json());
  const fields: [string, string, string?][] = [["username", "Username"],
    ...(signup ? [["email", "Email", "email"], ["display_name", "Display name"]] as [string, string, string?][] : []),
    ["password", signup ? "Password (10+ characters)" : "Password", "password"],
    ...(signup ? [["confirm", "Confirm password", "password"]] as [string, string, string][] : []),
    ...(status.needs_setup ? [["setup_code", "Setup code", "password"]] as [string, string, string][] : [])];
  return (
    <main className="grid min-h-dvh bg-[radial-gradient(circle_at_20%_30%,#0e3a5c_0,transparent_55%)] lg:grid-cols-2">
      <header className="flex flex-col items-center justify-center gap-4 p-8 text-center">
        <div aria-hidden className="grid size-24 place-items-center rounded-full border-2 border-cyan-400 shadow-[0_0_40px_#22d3ee66] lg:size-48">
          <div className="size-3/5 rounded-full bg-[radial-gradient(#22d3ee,transparent_70%)]" />
        </div>
        <p className="text-4xl tracking-[0.3em] text-cyan-200 lg:text-6xl">JARVIS</p>
        <p className="text-slate-300">Your personal assistant, running on your own server.</p>
      </header>
      <div className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm space-y-4 rounded-2xl border border-cyan-500/25 bg-slate-900/70 p-6">
          {!status.needs_setup && <div role="group" aria-label="Sign in or sign up" className="grid grid-cols-2 rounded-lg bg-slate-950 p-1">
            {[false, true].map(up => <button key={String(up)} aria-pressed={joining === up} onClick={() => setJoining(up)}
              className={`rounded-md p-2 ${joining === up ? "bg-cyan-400 text-slate-950" : "text-slate-300"}`}>{up ? "Sign Up" : "Sign In"}</button>)}
          </div>}
          <h1 className="text-xl">{status.needs_setup ? "Create the admin account" : joining ? "Create your account" : "Welcome back"}</h1>
          {closed ? <p>Registration is unavailable. Ask your administrator for an account.</p>
            : <Form key={String(signup)} label={signup ? "Create account" : "Sign in"} fields={fields} submit={submit} />}
          {!signup && <p className="text-sm text-slate-400">Forgot your password? Ask your administrator to reset it.</p>}
        </div>
      </div>
    </main>
  );
}
