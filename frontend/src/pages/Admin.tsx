import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Plus, RotateCcw, Save, Trash2, UserPlus } from "lucide-react";
import { del, get, patch, post, put } from "../api";
import { useAuth } from "../auth";
import { Badge, PageHead, Segmented, Sheet, Spinner, useToast } from "../components/ui";
import { ago, when } from "../format";
import { useHub } from "../state";

type Tab = "settings" | "users" | "roles";

export default function Admin() {
  const [tab, setTab] = useState<Tab>(() => (["settings", "users", "roles"].includes(location.hash.slice(1)) ? location.hash.slice(1) as Tab : "settings"));
  const choose = (t: Tab) => { setTab(t); history.replaceState(null, "", `#${t}`); };
  return (
    <>
      <PageHead title="Administration" sub="Hub settings, the people who can sign in and what their roles allow.">
        <Segmented label="Section" value={tab} onChange={choose}
          options={[{ value: "settings", label: "Settings" }, { value: "users", label: "Users" }, { value: "roles", label: "Roles" }]} />
      </PageHead>
      {tab === "settings" ? <SettingsTab /> : tab === "users" ? <UsersTab /> : <RolesTab />}
    </>
  );
}

// -- settings ----------------------------------------------------------------------------
interface SettingItem {
  key: string; group: string; label: string; kind: "int" | "text" | "url" | "secret" | "choice"; help: string;
  min: number | null; max: number | null; choices: string[]; optional: boolean; min_length: number; readonly: boolean;
  source: "hub" | "env" | "default"; updated_at: string | null; updated_by: string | null;
  value?: string | number; base_value?: string | number; is_set?: boolean; base_is_set?: boolean;
}
interface SettingsData { groups: Record<string, string>; settings: SettingItem[]; changed?: string[] }

const SOURCE: Record<SettingItem["source"], string> = { hub: "Saved in hub", env: "From .env", default: "Default" };
const PROVIDER_NAMES: Record<string, string> = { anthropic: "Anthropic (Claude)", openai: "OpenAI", ollama: "Ollama (local)" };

function SettingsTab() {
  const toast = useToast();
  const { refresh, refreshConfig } = useHub();
  const [data, setData] = useState<SettingsData | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => get<SettingsData>("/api/admin/settings").then((d) => { setData(d); setDraft({}); }).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);
  const dirty = Object.keys(draft).length > 0;

  const send = async (body: { values?: Record<string, string | number>; reset?: string[] }) => {
    setBusy(true); setError("");
    try {
      const d = await put<SettingsData>("/api/admin/settings", body);
      setData(d);
      setDraft((current) => {
        if (!body.reset) return {};
        const remaining = { ...current };
        body.reset.forEach((key) => delete remaining[key]);
        return remaining;
      });
      toast(d.changed?.length ? `Saved. ${d.changed.length} setting${d.changed.length === 1 ? "" : "s"} changed and in effect now.` : "Saved; nothing changed.");
      await Promise.all([refresh().catch(() => {}), refreshConfig().catch(() => {})]);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const save = (e: FormEvent) => {
    e.preventDefault();
    const values: Record<string, string | number> = {};
    for (const [k, v] of Object.entries(draft)) {
      const item = data!.settings.find((s) => s.key === k)!;
      values[k] = item.kind === "int" ? Number(v) : v;
    }
    send({ values });
  };

  if (!data) return error ? <div className="notice error">{error}</div> : <Spinner />;
  return (
    <form onSubmit={save}>
      <p className="muted small" style={{ marginTop: 0 }}>
        Values start from the hub's <code>.env</code> file. Anything saved here overrides it and takes effect straight away; no restart needed.
        Keys and tokens are encrypted and are never shown again after saving.
      </p>
      {error && <div className="notice error" style={{ marginBottom: 16 }}>{error}</div>}
      <div className="stack" style={{ gap: 16 }}>
        {Object.entries(data.groups).map(([group, title]) => (
          <section key={group} className="card">
            <div className="card-head"><h2>{title}</h2></div>
            <div className="settings-grid">
              {data.settings.filter((s) => s.group === group).map((s) => (
                <SettingField key={s.key} item={s} value={draft[s.key]} busy={busy}
                  onChange={(v) => setDraft((d) => { const n = { ...d }; if (v === undefined) delete n[s.key]; else n[s.key] = v; return n; })}
                  onReset={() => send({ reset: [s.key] })} />
              ))}
            </div>
          </section>
        ))}
      </div>
      <div className="save-bar">
        <span className="muted small">{dirty ? `${Object.keys(draft).length} unsaved change${Object.keys(draft).length === 1 ? "" : "s"}` : "No unsaved changes"}</span>
        <button type="button" className="btn secondary" onClick={() => setDraft({})} disabled={!dirty || busy}>Discard</button>
        <button type="submit" className="btn" disabled={!dirty || busy}>{busy ? <Spinner /> : <Save aria-hidden />}Save settings</button>
      </div>
    </form>
  );
}

function SettingField({ item: s, value, busy, onChange, onReset }: {
  item: SettingItem; value: string | undefined; busy: boolean; onChange: (v: string | undefined) => void; onReset: () => void;
}) {
  const id = `set-${s.key}`;
  const current = s.kind === "secret" ? "" : String(s.value ?? "");
  const shown = value ?? current;
  const set = (v: string) => onChange(s.kind !== "secret" && v === current ? undefined : v);
  const meta = (
    <div className="setting-meta">
      <Badge plain level={s.source === "hub" ? "ok" : undefined}>{SOURCE[s.source]}</Badge>
      {s.source === "hub" && s.updated_by && <span className="muted xs" title={when(s.updated_at)}>by {s.updated_by}, {ago(s.updated_at)}</span>}
      {s.source === "hub" && !s.readonly && (
        <button type="button" className="btn ghost sm" onClick={onReset} disabled={busy}
          title={s.kind === "secret" ? (s.base_is_set ? "Go back to the key in .env" : "Remove the saved key (.env has none)") : `Go back to the .env or default value: ${s.base_value === "" ? "empty" : `“${s.base_value}”`}`}>
          <RotateCcw aria-hidden />Reset
        </button>
      )}
    </div>
  );
  let input;
  if (s.readonly) {
    input = <input id={id} value={current} readOnly disabled />;
  } else if (s.kind === "choice") {
    input = <select id={id} value={shown} onChange={(e) => set(e.target.value)}>{s.choices.map((c) => <option key={c} value={c}>{PROVIDER_NAMES[c] || c}</option>)}</select>;
  } else if (s.kind === "secret") {
    input = (
      <div className="row" style={{ flexWrap: "nowrap" }}>
        <input id={id} type="password" className="grow" value={value ?? ""} autoComplete="new-password" minLength={s.min_length || undefined}
          placeholder={s.is_set ? "Set. Type a new value to replace it" : "Not set"} onChange={(e) => onChange(e.target.value || undefined)} />
        {s.optional && s.is_set && value === undefined && (
          <button type="button" className="btn ghost sm" onClick={() => onChange("")} title="Save an empty value, overriding .env">Clear</button>
        )}
        {value === "" && <span className="muted xs">Will be cleared</span>}
      </div>
    );
  } else {
    input = <input id={id} type={s.kind === "int" ? "number" : s.kind === "url" ? "url" : "text"} value={shown} min={s.min ?? undefined} max={s.max ?? undefined}
      placeholder={s.optional ? "Not set" : undefined} onChange={(e) => set(e.target.value)} />;
  }
  return (
    <div className={`setting ${value !== undefined ? "changed" : ""}`}>
      <label htmlFor={id}>{s.label}{s.kind === "secret" && <span className={`secret-state ${s.is_set ? "on" : ""}`}>{s.is_set ? "Set" : "Not set"}</span>}</label>
      {input}
      {s.help && <p className="muted xs">{s.help}</p>}
      {meta}
    </div>
  );
}

// -- users ---------------------------------------------------------------------------------
interface UserRow { id: number; username: string; display_name: string; role_id: number; role: string | null; is_active: boolean; created_at: string; last_login_at: string | null }
interface Role { id: number; name: string; description: string; permissions: string[]; builtin: boolean; locked: boolean; users: number }
interface RolesData { roles: Role[]; permissions: Record<string, string> }

function UsersTab() {
  const toast = useToast();
  const { user: me } = useAuth();
  const [users, setUsers] = useState<UserRow[] | null>(null);
  const [roles, setRoles] = useState<Role[]>([]);
  const [adding, setAdding] = useState(false);
  const [resetFor, setResetFor] = useState<UserRow | null>(null);
  const load = () => Promise.all([get<UserRow[]>("/api/users"), get<RolesData>("/api/roles")]).then(([u, r]) => { setUsers(u); setRoles(r.roles); });
  useEffect(() => { load().catch((e) => toast(e.message)); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const change = async (u: UserRow, body: Partial<UserRow>) => {
    try { await patch(`/api/users/${u.id}`, body); await load(); toast(`Updated ${u.username}`); } catch (e) { toast((e as Error).message); }
  };
  const remove = async (u: UserRow) => {
    if (!confirm(`Delete ${u.username}? They can no longer sign in. Their comments and cases keep their name.`)) return;
    try { await del(`/api/users/${u.id}`); await load(); toast(`Deleted ${u.username}`); } catch (e) { toast((e as Error).message); }
  };

  if (!users) return <Spinner />;
  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
        <h2 className="section-title" style={{ margin: 0 }}>{users.length} user{users.length === 1 ? "" : "s"}</h2>
        <button className="btn" onClick={() => setAdding(true)}><UserPlus aria-hidden />Add user</button>
      </div>
      <section className="card">
        <div className="table-wrap"><table>
          <thead><tr><th>User</th><th>Role</th><th>Status</th><th>Last sign-in</th><th /></tr></thead>
          <tbody>{users.map((u) => (
            <tr key={u.id}>
              <td><b>{u.display_name || u.username}</b>{u.id === me.id && <span className="muted xs"> (you)</span>}<div className="muted xs">{u.username}</div></td>
              <td><select aria-label={`Role for ${u.username}`} value={u.role_id} onChange={(e) => change(u, { role_id: +e.target.value })}>
                {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></td>
              <td><label className="check"><input type="checkbox" checked={u.is_active} disabled={u.id === me.id} onChange={(e) => change(u, { is_active: e.target.checked })} />{u.is_active ? "Active" : "Disabled"}</label></td>
              <td title={when(u.last_login_at)}>{u.last_login_at ? ago(u.last_login_at) : "Never"}</td>
              <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                <button className="btn secondary sm" onClick={() => setResetFor(u)}>Set password</button>{" "}
                <button className="btn ghost sm icon" onClick={() => remove(u)} disabled={u.id === me.id} aria-label={`Delete ${u.username}`}><Trash2 aria-hidden /></button>
              </td>
            </tr>
          ))}</tbody>
        </table></div>
      </section>
      <AddUserSheet open={adding} roles={roles} onClose={() => setAdding(false)} onDone={() => { setAdding(false); load(); }} />
      <SetPasswordSheet user={resetFor} onClose={() => setResetFor(null)} />
    </>
  );
}

function AddUserSheet({ open, roles, onClose, onDone }: { open: boolean; roles: Role[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const viewer = roles.find((r) => r.name === "Viewer")?.id;
  const [form, setForm] = useState({ username: "", display_name: "", password: "", role_id: 0 });
  const [error, setError] = useState("");
  useEffect(() => { if (open) { setForm({ username: "", display_name: "", password: "", role_id: viewer || roles[0]?.id || 0 }); setError(""); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try { await post("/api/users", form); toast(`Added ${form.username}. Share the password with them securely.`); onDone(); }
    catch (err) { setError((err as Error).message); }
  };
  return (
    <Sheet open={open} title="Add a user" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <label className="field">Username<input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} autoComplete="off" required /></label>
        <label className="field">Name<input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} placeholder="Shown on comments and case reports" /></label>
        <label className="field">Starting password<input type="password" value={form.password} minLength={8} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="new-password" required />
          <span className="muted xs">At least 8 characters. They can change it after signing in.</span></label>
        <label className="field">Role<select value={form.role_id} onChange={(e) => setForm({ ...form, role_id: +e.target.value })}>
          {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select>
          <span className="muted xs">{roles.find((r) => r.id === form.role_id)?.description}</span></label>
        {error && <div className="notice error">{error}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn" disabled={!form.username || form.password.length < 8}>Add user</button>
        </div>
      </form>
    </Sheet>
  );
}

function SetPasswordSheet({ user, onClose }: { user: UserRow | null; onClose: () => void }) {
  const toast = useToast();
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { setPassword(""); setError(""); }, [user]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try { await patch(`/api/users/${user!.id}`, { password }); toast(`New password set for ${user!.username}; they were signed out elsewhere.`); onClose(); }
    catch (err) { setError((err as Error).message); }
  };
  return (
    <Sheet open={!!user} title={`Set a password for ${user?.display_name || user?.username || ""}`} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <label className="field">New password<input type="password" value={password} minLength={8} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required /></label>
        {error && <div className="notice error">{error}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn" disabled={password.length < 8}>Set password</button>
        </div>
      </form>
    </Sheet>
  );
}

// -- roles ---------------------------------------------------------------------------------
function RolesTab() {
  const toast = useToast();
  const [data, setData] = useState<RolesData | null>(null);
  const load = () => get<RolesData>("/api/roles").then(setData).catch((e) => toast(e.message));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const add = async () => {
    try { await post("/api/roles", { name: `New role ${(data?.roles.length || 0) + 1}`, description: "", permissions: [] }); load(); }
    catch (e) { toast((e as Error).message); }
  };
  if (!data) return <Spinner />;
  return (
    <>
      <p className="muted small" style={{ marginTop: 0 }}>
        Everyone who can sign in sees Monitor, Alarms, Dashboards, the AI assistant and Cases. Roles add access to the screens below.
      </p>
      <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 340px), 1fr))" }}>
        {data.roles.map((r) => <RoleCard key={r.id} role={r} permissions={data.permissions} onChanged={load} />)}
        <button className="card role-add" onClick={add}><Plus aria-hidden />Add a role</button>
      </div>
    </>
  );
}

function RoleCard({ role, permissions, onChanged }: { role: Role; permissions: Record<string, string>; onChanged: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({ name: role.name, description: role.description, permissions: role.permissions });
  useEffect(() => setForm({ name: role.name, description: role.description, permissions: role.permissions }), [role]);
  const dirty = useMemo(() => JSON.stringify(form) !== JSON.stringify({ name: role.name, description: role.description, permissions: role.permissions }), [form, role]);
  const toggle = (p: string, on: boolean) => setForm({ ...form, permissions: on ? [...form.permissions, p].sort() : form.permissions.filter((x) => x !== p) });
  const save = async () => { try { await put(`/api/roles/${role.id}`, form); toast(`Saved ${form.name}`); onChanged(); } catch (e) { toast((e as Error).message); } };
  const remove = async () => {
    if (!confirm(`Delete the role ${role.name}?`)) return;
    try { await del(`/api/roles/${role.id}`); onChanged(); } catch (e) { toast((e as Error).message); }
  };
  return (
    <section className="card">
      <div className="card-head">
        {role.builtin ? <h2>{role.name}</h2> : <input aria-label="Role name" value={form.name} maxLength={100} onChange={(e) => setForm({ ...form, name: e.target.value })} />}
        <span className="muted xs">{role.users} user{role.users === 1 ? "" : "s"}{role.builtin ? " · built in" : ""}</span>
      </div>
      <div className="card-pad stack">
        {role.locked ? <p className="muted small" style={{ margin: 0 }}>{role.description} This role always has every permission, so the hub can't be locked out.</p>
          : <input aria-label="Description" value={form.description} maxLength={1000} placeholder="What this role is for" onChange={(e) => setForm({ ...form, description: e.target.value })} />}
        {Object.entries(permissions).map(([p, text]) => {
          const [title, detail] = text.split(": ");
          return (
            <label key={p} className="check perm">
              <input type="checkbox" checked={form.permissions.includes(p)} disabled={role.locked} onChange={(e) => toggle(p, e.target.checked)} />
              <span><b>{title}</b><span className="muted xs">{detail ? detail[0].toUpperCase() + detail.slice(1) : ""}</span></span>
            </label>
          );
        })}
        {!role.locked && (
          <div className="row" style={{ justifyContent: "flex-end" }}>
            {!role.builtin && <button className="btn ghost sm" onClick={remove} disabled={role.users > 0} title={role.users ? "Move its users to another role first" : undefined}><Trash2 aria-hidden />Delete</button>}
            <button className="btn sm" onClick={save} disabled={!dirty || !form.name.trim()}><Save aria-hidden />Save</button>
          </div>
        )}
      </div>
    </section>
  );
}
