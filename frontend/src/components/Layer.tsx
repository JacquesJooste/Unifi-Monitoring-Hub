/**
 * The hub's own layer over UniFi data: comments, names, descriptions, flags and mutes.
 * UniFi's values are never changed; these show beside them and can always be undone.
 */
import { useEffect, useState } from "react";
import { Flag, Pencil } from "lucide-react";
import { get, post, put } from "../api";
import { useAuth } from "../auth";
import { when } from "../format";
import type { Issue, Mute, MuteMode, Overlay } from "../types";
import { Sheet, useToast } from "./ui";

interface Comment { id: number; text: string; author: string | null; created_at: string }

/** Comments on a site or alarm (``base`` is its API path, e.g. /api/sites/<id>). */
export function CommentThread({ base, onAdded }: { base: string; onAdded?: () => void }) {
  const [comments, setComments] = useState<Comment[]>([]);
  const [text, setText] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { setComments([]); get<Comment[]>(`${base}/comments`).then(setComments).catch(() => {}); }, [base]);
  const add = async () => {
    if (!text.trim()) return;
    try { const c = await post<Comment>(`${base}/comments`, { text }); setComments((cs) => [...cs, c]); setText(""); onAdded?.(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <div>
      <h3 className="section-title" style={{ marginTop: 0 }}>Comments</h3>
      {err && <div className="notice error">{err}</div>}
      {comments.length === 0 && <p className="muted small" style={{ marginTop: 0 }}>No comments yet. Comments stay in the hub; they are not sent to UniFi.</p>}
      {comments.map((c) => <div key={c.id} className="bubble" style={{ marginBottom: 8 }}><div className="xs muted">{c.author ? `${c.author} · ` : ""}{when(c.created_at)}</div>{c.text}</div>)}
      <div className="row"><textarea rows={2} className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="Add a comment" aria-label="Comment" />
        <button className="btn" onClick={add} disabled={!text.trim()}>Add</button></div>
    </div>
  );
}

/** "UniFi says X" note shown under a name the hub has changed. */
export function SourceNote({ label = "UniFi name", value, shown }: { label?: string; value: string | null | undefined; shown: string }) {
  if (!value || value === shown) return null;
  return <div className="source-note">{label}: <span>{value}</span></div>;
}

export function FlagBanner({ overlay }: { overlay: Overlay | null | undefined }) {
  if (!overlay?.flagged) return null;
  return (
    <div className={`flag-banner ${overlay.flag_level}`}>
      <Flag aria-hidden />
      <div><b>{overlay.flag_note || "Flagged for attention"}</b>
        <div className="xs">{overlay.flagged_by ? `${overlay.flagged_by} · ` : ""}{when(overlay.flagged_at)}</div></div>
    </div>
  );
}

/**
 * The hub's edits to one site or alarm: name and description (Configuration permission), and a
 * flag anyone can raise to pull it into Monitor → Needs attention.
 */
export function HubEdits({ base, overlay, sourceName, onSaved, noun }: {
  base: string; overlay: Overlay | null; sourceName: string; onSaved: (o: Overlay | null) => void; noun: "site" | "alarm";
}) {
  const { can } = useAuth();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(overlay?.name || "");
  const [description, setDescription] = useState(overlay?.description || "");
  const [note, setNote] = useState(overlay?.flag_note || "");
  const [level, setLevel] = useState<"warning" | "critical">(overlay?.flag_level || "warning");
  useEffect(() => {
    setName(overlay?.name || ""); setDescription(overlay?.description || "");
    setNote(overlay?.flag_note || ""); setLevel(overlay?.flag_level || "warning");
  }, [overlay]);
  const save = async (body: object, msg: string) => {
    try { const r = await put<{ overlay: Overlay | null }>(`${base}/overlay`, body); onSaved(r.overlay); toast(msg); return true; }
    catch (e) { toast((e as Error).message); return false; }
  };
  const flagged = !!overlay?.flagged;
  return (
    <div className="hub-edits">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 className="section-title" style={{ margin: 0 }}>Hub notes</h3>
        {can("configure") && !editing && <button className="btn ghost sm" onClick={() => setEditing(true)}><Pencil aria-hidden />Rename or describe</button>}
      </div>
      {editing ? (
        <div className="stack" style={{ gap: 8 }}>
          <label className="field">Name in the hub<input value={name} maxLength={200} placeholder={sourceName} onChange={(e) => setName(e.target.value)} /></label>
          <label className="field">Description<textarea rows={3} value={description} maxLength={20000} onChange={(e) => setDescription(e.target.value)}
            placeholder={noun === "site" ? "e.g. contacts, accepted risks, what's on site" : "e.g. cause, what was done"} /></label>
          <p className="muted xs" style={{ margin: 0 }}>Shown in the hub only. UniFi's own name stays on record; leave the name empty to use it again.</p>
          <div className="row">
            <button className="btn" onClick={async () => { if (await save({ name, description }, "Saved")) setEditing(false); }}>Save</button>
            <button className="btn ghost" onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </div>
      ) : overlay?.description ? <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>{overlay.description}</p>
        : <p className="muted small" style={{ margin: 0 }}>No description.{can("configure") ? "" : " Ask someone with Configuration access to add one."}</p>}

      <div className="flag-box">
        {flagged ? (
          <div className="row" style={{ justifyContent: "space-between" }}>
            <span className="small">Flagged{overlay?.flagged_by ? ` by ${overlay.flagged_by}` : ""}: it shows under Needs attention until the flag is cleared.</span>
            <button className="btn secondary sm" onClick={() => save({ flagged: false }, "Flag cleared")}>Clear flag</button>
          </div>
        ) : (
          <div className="stack" style={{ gap: 8 }}>
            <div className="row">
              <input className="grow" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} placeholder="Why does this need attention?" aria-label="Flag note" />
              <select value={level} onChange={(e) => setLevel(e.target.value as "warning" | "critical")} aria-label="Flag level">
                <option value="warning">Warning</option><option value="critical">Critical</option>
              </select>
              <button className="btn secondary" onClick={() => save({ flagged: true, flag_level: level, flag_note: note }, "Flagged")}><Flag aria-hidden />Flag</button>
            </div>
            <span className="muted xs">A flag puts this {noun} under Needs attention whatever UniFi reports, until someone clears it.</span>
          </div>
        )}
      </div>
    </div>
  );
}

export function muteLabel(m: Mute): string {
  if (m.mode === "permanent") return "Muted permanently";
  if (m.mode === "until") return `Muted until ${when(m.until)}`;
  return "Muted until it clears";
}

/** What a mute can cover, from narrow to wide. */
function scopes(issue: { fingerprint: string; site_id: string | null; site_name?: string | null; type_key?: string; kind?: string; title: string }) {
  const out = [{ value: issue.fingerprint, label: "This issue only", wide: false }];
  if (issue.kind === "alarm" && issue.type_key) out.push({ value: `alarm|*|${issue.type_key}`, label: `“${issue.title}” at every site`, wide: false });
  if (issue.site_id) out.push({ value: `*|${issue.site_id}|*`, label: `Everything at ${issue.site_name || "this site"} (e.g. maintenance)`, wide: true });
  return out;
}

export type Muteable = Pick<Issue, "fingerprint" | "site_id" | "site_name" | "title"> & { kind?: string; type_key?: string };

/** Hide an issue from Monitor. The data and the alarm log are untouched. */
export function MuteSheet({ issue, onClose, onDone }: { issue: Muteable | null; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [scope, setScope] = useState("");
  const [mode, setMode] = useState<MuteMode | "hours">("until_clear");
  const [hours, setHours] = useState(24);
  const [until, setUntil] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const options = issue ? scopes(issue) : [];
  useEffect(() => { setScope(issue?.fingerprint || ""); setMode("until_clear"); setReason(""); setUntil(""); }, [issue]);
  const wide = options.find((o) => o.value === scope)?.wide;
  useEffect(() => { if (wide && mode === "until_clear") setMode("hours"); }, [wide, mode]);
  const submit = async () => {
    if (!issue) return;
    setBusy(true);
    try {
      const title = scope === issue.fingerprint ? issue.title : options.find((o) => o.value === scope)?.label;
      const body: Record<string, unknown> = { fingerprint: scope, reason, title, site_id: issue.site_id };
      if (mode === "hours") Object.assign(body, { mode: "until", hours });
      else if (mode === "until") Object.assign(body, { mode: "until", until: new Date(until).toISOString() });
      else body.mode = mode;
      await post("/api/mutes", body);
      toast("Muted. It's listed under Muted on the Monitor.");
      onDone(); onClose();
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Sheet open={!!issue} title="Mute" onClose={onClose} footer={<>
      <button className="btn ghost" onClick={onClose}>Cancel</button>
      <button className="btn" onClick={submit} disabled={busy || (mode === "until" && !until)}>Mute</button>
    </>}>
      {issue && (
        <div className="stack">
          <p className="muted small" style={{ margin: 0 }}>Muting hides this from Needs attention and from site health. Nothing changes in UniFi,
            the alarm log keeps every alarm, and the Monitor lists what is muted so it can be unmuted at any time.</p>
          <fieldset className="radio-list"><legend>What to mute</legend>
            {options.map((o) => <label key={o.value} className="check"><input type="radio" name="scope" checked={scope === o.value} onChange={() => setScope(o.value)} />{o.label}</label>)}
          </fieldset>
          <fieldset className="radio-list"><legend>For how long</legend>
            {!wide && <label className="check"><input type="radio" name="mode" checked={mode === "until_clear"} onChange={() => setMode("until_clear")} />
              <span>Until it clears <span className="muted xs">· shows again the next time it happens{issue.kind === "alarm" ? " after an hour's quiet" : ""}</span></span></label>}
            <label className="check"><input type="radio" name="mode" checked={mode === "hours"} onChange={() => setMode("hours")} />
              <span>For <select value={hours} onChange={(e) => { setHours(Number(e.target.value)); setMode("hours"); }} aria-label="Hours">
                <option value={4}>4 hours</option><option value={24}>1 day</option><option value={72}>3 days</option><option value={168}>1 week</option><option value={720}>30 days</option>
              </select></span></label>
            <label className="check"><input type="radio" name="mode" checked={mode === "until"} onChange={() => setMode("until")} />
              <span>Until <input type="datetime-local" value={until} onChange={(e) => { setUntil(e.target.value); setMode("until"); }} aria-label="Until" /></span></label>
            <label className="check"><input type="radio" name="mode" checked={mode === "permanent"} onChange={() => setMode("permanent")} />
              <span>Permanently <span className="muted xs">· ignore every future occurrence until unmuted</span></span></label>
          </fieldset>
          <label className="field">Reason<textarea rows={2} value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Customer accepts the risk; line upgrade declined" /></label>
        </div>
      )}
    </Sheet>
  );
}
