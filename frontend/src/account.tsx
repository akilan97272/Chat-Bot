import { FormEvent, ReactNode, useEffect, useState } from "react";
import { api, setCsrf, User } from "./api";
import { Admin, Memories, Sessions } from "./panels";

const box = "w-full rounded-lg border border-cyan-500/25 bg-cyan-950/20 p-2";
const main = "w-full rounded-lg bg-cyan-400 p-2 text-slate-950";
type Fields = Record<string, string>;

export function Form({ fields, label, submit }: { fields: [string, string, string?][]; label: string; submit: (v: Fields) => Promise<void> }) {
  const [note, setNote] = useState("");
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    try { await submit(Object.fromEntries(new FormData(form)) as Fields); setNote("Saved"); form.reset(); }
    catch (err) { setNote((err as Error).message); }
  }
  return (
    <form onSubmit={send} className="space-y-2">
      {fields.map(([name, text, type]) => <input key={name} name={name} type={type ?? "text"} required list={name === "timezone" ? "zones" : undefined} aria-label={text} placeholder={text} className={box} />)}
      <button className={main}>{label}</button>
      {note && <p role="status" className="text-sm text-cyan-200">{note}</p>}
    </form>
  );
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

  if (user) return <App user={user} account={
    <details className="max-h-[50%] shrink-0 overflow-y-auto text-sm">
      <summary className="cursor-pointer">{user.display_name}: settings</summary>
      <div className="mt-2 space-y-3">
        <Memories user={user} set={v => rename(v as Fields)} />
        <h2 className="text-cyan-300">Profile</h2>
        <Form fields={[["display_name", "Display name"]]} label="Save profile" submit={rename} />
        <datalist id="zones">{Intl.supportedValuesOf("timeZone").concat("Asia/Kolkata").map(z => <option key={z} value={z} />)}</datalist>
        <Form fields={[["timezone", "Timezone, e.g. Asia/Kolkata"]]} label="Save timezone" submit={rename} />
        {user.role === "admin" && <Admin me={user.id} />}
        <h2 className="text-cyan-300">Assistant identity</h2>
        <Form fields={[["assistant_name", "New assistant name"]]} label="Save name" submit={rename} />
        <button className="underline" onClick={() => rename({ assistant_name: "JARVIS" }).catch(e => setError(e.message))}>Restore default name</button>
        <h2 className="text-cyan-300">Security</h2>
        <Form fields={[["current", "Current password", "password"], ["new", "New password (10+)", "password"]]} label="Change password"
          submit={async v => { await call("/api/auth/change-password", "POST", v); }} />
        <Sessions />
        <button className={box} onClick={logout}>Sign out</button>
        {error && <p role="alert" className="text-rose-300">{error}</p>}
      </div>
    </details>} />;

  if (!status) return card(<p>{error || "Connecting…"}</p>);
  const signup = status.needs_setup || joining;
  return card(<>
    <h1 className="text-xl text-cyan-300">{status.needs_setup ? "Create the admin account" : signup ? "Create an account" : "Sign in"}</h1>
    <Form key={String(signup)} label={signup ? "Create account" : "Sign in"}
      fields={[["username", "Username"],
        ...(signup ? [["email", "Email", "email"], ["display_name", "Display name"]] as [string, string, string?][] : []),
        ["password", signup ? "Password (10+ characters)" : "Password", "password"],
        ...(status.needs_setup ? [["setup_code", "Setup code (APP_PASSWORD)", "password"]] as [string, string, string][] : [])]}
      submit={async v => accept(await (await call(`/api/auth/${signup ? "register" : "login"}`, "POST", v)).json())} />
    {!status.needs_setup && status.open && <button className="text-sm underline" onClick={() => setJoining(!joining)}>{joining ? "I have an account" : "Create an account"}</button>}
    {!status.needs_setup && !joining && <p className="text-sm text-slate-400">Forgot your password? Ask your administrator to reset it.</p>}
  </>);
}
