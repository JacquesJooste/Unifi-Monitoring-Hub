import { useState, type FormEvent } from "react";
import { post } from "../api";
import { Sheet, Spinner, useToast } from "./ui";

/** Lets the signed-in user change their own password. Other browsers they use are signed out. */
export function PasswordSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const toast = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const close = () => { setCurrent(""); setNext(""); setConfirm(""); setError(""); onClose(); };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await post("/api/auth/password", { current_password: current, new_password: next });
      toast("Password changed. Other browsers were signed out.");
      close();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <Sheet open={open} title="Change your password" onClose={close}>
      <form className="stack" onSubmit={submit}>
        <label className="field">Current password<input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required /></label>
        <label className="field">New password<input type="password" value={next} minLength={8} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" required />
          <span className="muted xs">At least 8 characters.</span></label>
        <label className="field">Confirm new password<input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required />
          {confirm && confirm !== next && <span className="error-text xs">The passwords don't match.</span>}</label>
        {error && <div className="notice error" role="alert">{error}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn secondary" onClick={close}>Cancel</button>
          <button type="submit" className="btn" disabled={busy || !current || next.length < 8 || next !== confirm}>{busy && <Spinner />}Change password</button>
        </div>
      </form>
    </Sheet>
  );
}
