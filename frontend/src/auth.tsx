import { createContext, useCallback, useContext, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { LogIn } from "lucide-react";
import { get, post } from "./api";
import { Spinner } from "./components/ui";
import type { Permission, User } from "./types";

interface AuthState {
  user: User;
  can: (p: Permission) => boolean;
  signOut: () => Promise<void>;
}

interface Status { needs_setup: boolean; user: User | null; min_password: number }

const Ctx = createContext<AuthState>(null as unknown as AuthState);
export const useAuth = () => useContext(Ctx);

/** Shows sign-in (or first-run setup) until there is a signed-in user, then renders the hub. */
export function AuthGate({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => get<Status>("/api/auth/status").then((s) => { setStatus(s); setFailed(false); }).catch(() => setFailed(true)), []);
  useEffect(() => {
    load();
    const out = () => setStatus((s) => (s ? { ...s, user: null } : s));
    window.addEventListener("hub:signed-out", out);
    return () => window.removeEventListener("hub:signed-out", out);
  }, [load]);

  const signOut = useCallback(async () => {
    await post("/api/auth/logout").catch(() => {});
    setStatus((s) => (s ? { ...s, user: null } : s));
  }, []);

  if (failed) return <AuthFrame title="Can't reach the hub"><p className="muted">The hub didn't respond. Check that it is running, then <button className="btn secondary sm" onClick={load}>Try again</button></p></AuthFrame>;
  if (!status) return <div className="auth-page"><Spinner /></div>;
  if (!status.user) {
    return status.needs_setup
      ? <SetupForm minPassword={status.min_password} onDone={(user) => setStatus({ ...status, needs_setup: false, user })} />
      : <SignInForm onDone={(user) => setStatus({ ...status, user })} />;
  }
  const user = status.user;
  return <Ctx.Provider value={{ user, can: (p) => user.permissions.includes(p), signOut }}>{children}</Ctx.Provider>;
}

function AuthFrame({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <div className="auth-page">
      <div className="auth-card card">
        <div className="brand">
          <img className="badge-logo" src="/logo-badge.svg" alt="" />
          <div className="wordmark">Elevate Living<span className="descriptor">Network monitoring</span></div>
        </div>
        <h1>{title}</h1>
        {sub && <p className="muted small">{sub}</p>}
        {children}
      </div>
    </div>
  );
}

function SignInForm({ onDone }: { onDone: (u: User) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try { onDone((await post<{ user: User }>("/api/auth/login", { username, password })).user); }
    catch (err) { setError((err as Error).message); setPassword(""); }
    finally { setBusy(false); }
  };
  return (
    <AuthFrame title="Sign in">
      <form className="stack" onSubmit={submit}>
        <label className="field">Username<input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required /></label>
        <label className="field">Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required /></label>
        {error && <div className="notice error" role="alert">{error}</div>}
        <button className="btn" type="submit" disabled={busy || !username || !password}>{busy ? <Spinner /> : <LogIn aria-hidden />}Sign in</button>
        <p className="muted xs" style={{ margin: 0 }}>Forgotten your password? Ask a hub administrator to set a new one.</p>
      </form>
    </AuthFrame>
  );
}

function SetupForm({ minPassword, onDone }: { minPassword: number; onDone: (u: User) => void }) {
  const [username, setUsername] = useState("admin");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const mismatch = confirm && password !== confirm;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password !== confirm) return;
    setBusy(true); setError("");
    try { onDone((await post<{ user: User }>("/api/auth/setup", { username, password, display_name: name })).user); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <AuthFrame title="Create the administrator" sub="This hub has no users yet. The account you create here can add everyone else under Administration.">
      <form className="stack" onSubmit={submit}>
        <label className="field">Username<input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required /></label>
        <label className="field">Your name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="Shown on comments and case reports" autoComplete="name" /></label>
        <label className="field">Password<input type="password" value={password} minLength={minPassword} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required />
          <span className="muted xs">At least {minPassword} characters.</span></label>
        <label className="field">Confirm password<input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required />
          {mismatch && <span className="error-text xs">The passwords don't match.</span>}</label>
        {error && <div className="notice error" role="alert">{error}</div>}
        <button className="btn" type="submit" disabled={busy || !username || password.length < minPassword || password !== confirm}>{busy && <Spinner />}Create and sign in</button>
      </form>
    </AuthFrame>
  );
}
