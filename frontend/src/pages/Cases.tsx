import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, FileText, ImagePlus, Plus, Printer, Save, Trash2, X } from "lucide-react";
import { ApiError, del, get, post, put } from "../api";
import { useCases } from "../cases";
import { Empty, PageHead, Spinner, useToast } from "../components/ui";
import { ago } from "../format";
import type { Case, CaseBlock } from "../types";

interface CaseSummary { id: number; title: string; revision: number; updated_at: string }
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
const safeImage = (src: string) => /^data:image\/(png|jpeg|gif|webp);base64,[a-z0-9+/=]+$/i.test(src);

function evidenceText(content: string): string {
  let value: unknown;
  try { value = JSON.parse(content); } catch { return content; }
  const lines = (item: unknown, indent = ""): string[] => {
    if (item === null || typeof item !== "object") return [indent + String(item)];
    return Object.entries(item as Record<string, unknown>).flatMap(([k, v]) => {
      const label = k.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/_/g, " ");
      return v !== null && typeof v === "object" ? [indent + label + ":", ...lines(v, indent + "  ")] : [`${indent}${label}: ${String(v)}`];
    });
  };
  return lines(value).join("\n");
}

export default function Cases() {
  const { activeId, setActiveId, version } = useCases();
  const toast = useToast();
  const [list, setList] = useState<CaseSummary[] | null>(null);
  const [c, setC] = useState<Case | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const loadList = () => get<CaseSummary[]>("/api/cases").then(setList).catch(() => setList([]));
  useEffect(() => { loadList(); }, [version]);
  useEffect(() => {
    if (!activeId) { setC(null); return; }
    if (dirty && c?.id === activeId) return;
    get<Case>(`/api/cases/${activeId}`).then((x) => { setC(x); setDirty(false); }).catch(() => setActiveId(null));
  }, [activeId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty) e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const select = (id: number | null) => {
    if (dirty && !confirm("Discard unsaved changes to this case?")) return;
    setDirty(false); setError(""); setActiveId(id);
  };
  const edit = (patch: Partial<Case>) => { if (c) { setC({ ...c, ...patch }); setDirty(true); } };
  const editBlock = (i: number, patch: Partial<CaseBlock>) => c && edit({ blocks: c.blocks.map((b, n) => (n === i ? { ...b, ...patch } : b)) });
  const move = (i: number, d: -1 | 1) => {
    if (!c) return;
    const blocks = [...c.blocks];
    [blocks[i], blocks[i + d]] = [blocks[i + d], blocks[i]];
    edit({ blocks });
  };

  const create = async () => {
    if (dirty && !confirm("Discard unsaved changes to this case?")) return;
    const x = await post<Case>("/api/cases", { title: "New investigation", labels: "", blocks: [] });
    setDirty(false); setActiveId(x.id); setC(x); loadList();
  };
  const save = async (): Promise<boolean> => {
    if (!c) return false;
    if (!c.title.trim()) { setError("A case needs a title."); return false; }
    setBusy(true); setError("");
    try {
      const x = await put<Case>(`/api/cases/${c.id}`, c);
      setC(x); setDirty(false); loadList(); toast("Case saved"); return true;
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409 ? "This case was changed elsewhere (for example, evidence was added). Reload it, then redo your edits." : (e as Error).message);
      return false;
    } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!c || !confirm(`Delete the case "${c.title}"? This removes it for everyone and cannot be undone.`)) return;
    await del(`/api/cases/${c.id}`);
    setDirty(false); setActiveId(null); setC(null); loadList(); toast("Case deleted");
  };
  const addImage = (file: File | undefined) => {
    if (!file || !c) return;
    if (!IMAGE_TYPES.includes(file.type) || file.size > 2 * 1024 * 1024) { setError("Choose a PNG, JPEG, GIF or WebP image no larger than 2 MB."); return; }
    const reader = new FileReader();
    reader.onload = () => edit({ blocks: [...c.blocks, { kind: "image", title: file.name, group: "", content: String(reader.result) }] });
    reader.onerror = () => setError("Could not read the image.");
    reader.readAsDataURL(file);
  };
  const print = async () => { if (!dirty || (await save())) setTimeout(() => window.print(), 50); };

  return (
    <>
      <div className="no-print">
        <PageHead title="Cases" sub="Collect alarms, site snapshots, AI findings, notes and screenshots into a report you can print or save as PDF.">
          <button className="btn" onClick={create}><Plus aria-hidden />New case</button>
        </PageHead>
        <div className="two-col narrow-left">
          <section className="card">
            <div className="card-head"><h2>All cases</h2></div>
            {!list ? <div className="card-pad"><Spinner /></div> : list.length === 0 ? <Empty title="No cases yet">Create one, then use “Add to case” on alarms, sites and AI summaries.</Empty>
              : list.map((x) => (
                <div key={x.id} className={`issue ${x.id === activeId ? "warning" : "info"}`} onClick={() => select(x.id)} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && select(x.id)}>
                  <div className="bar" style={x.id === activeId ? { background: "var(--accent)" } : undefined} />
                  <div style={{ minWidth: 0 }}><h4>{x.title}</h4><div className="meta">Updated {ago(x.updated_at)}</div></div>
                  <div className="when">{x.id === activeId ? "Open" : ""}</div>
                </div>
              ))}
          </section>

          {!c ? (
            <div className="card"><Empty title="No case open" icon={<FileText color="var(--ink-muted)" />}>Pick a case from the list or create a new one. The open case receives evidence from “Add to case” buttons.</Empty></div>
          ) : (
            <section className="card">
              <div className="card-head">
                <h2>{dirty ? "Unsaved changes" : "Case"}</h2>
                <div className="row">
                  <button className="btn ghost sm" onClick={() => select(null)} aria-label="Close case"><X aria-hidden /></button>
                  <button className="btn danger sm" onClick={remove}><Trash2 aria-hidden />Delete</button>
                  <button className="btn secondary sm" onClick={print}><Printer aria-hidden />Print / PDF</button>
                  <button className="btn sm" onClick={save} disabled={busy || !dirty}><Save aria-hidden />Save</button>
                </div>
              </div>
              <div className="card-pad stack">
                {error && <div className="notice error">{error} {error.includes("Reload") && <button className="btn secondary sm" onClick={() => { setDirty(false); get<Case>(`/api/cases/${c.id}`).then(setC); setError(""); }}>Reload</button>}</div>}
                <label className="field">Title<input value={c.title} maxLength={200} onChange={(e) => edit({ title: e.target.value })} /></label>
                <label className="field">Labels<input value={c.labels} maxLength={1000} placeholder="e.g. ISP, outage, client A" onChange={(e) => edit({ labels: e.target.value })} /></label>
                {c.blocks.length === 0 && <p className="muted small" style={{ margin: 0 }}>No content yet. Add notes or images here, or use “Add to case” on alarms, sites and AI summaries.</p>}
                {c.blocks.map((b, i) => (
                  <div key={i} className="case-block">
                    <div className="row" style={{ justifyContent: "space-between" }}>
                      <span className="kind">{b.kind === "evidence" ? "Evidence" : b.kind === "image" ? "Image" : "Notes"}</span>
                      <div className="row">
                        <button className="btn ghost sm icon" onClick={() => move(i, -1)} disabled={i === 0} aria-label="Move up"><ArrowUp aria-hidden /></button>
                        <button className="btn ghost sm icon" onClick={() => move(i, 1)} disabled={i === c.blocks.length - 1} aria-label="Move down"><ArrowDown aria-hidden /></button>
                        <button className="btn ghost sm icon" onClick={() => edit({ blocks: c.blocks.filter((_, n) => n !== i) })} aria-label="Remove block"><Trash2 aria-hidden /></button>
                      </div>
                    </div>
                    <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: 8 }}>
                      <input aria-label="Heading" placeholder="Heading" value={b.title} maxLength={300} onChange={(e) => editBlock(i, { title: e.target.value })} />
                      <input aria-label="Group" placeholder="Group in report, e.g. site" value={b.group} maxLength={300} onChange={(e) => editBlock(i, { group: e.target.value })} />
                    </div>
                    {b.kind === "image" ? (safeImage(b.content) ? <img alt={b.title} src={b.content} /> : <p className="error-text">Invalid image data</p>)
                      : <textarea rows={b.kind === "evidence" ? 8 : 4} value={b.content} onChange={(e) => editBlock(i, { content: e.target.value })} aria-label="Content"
                        style={b.kind === "evidence" ? { fontFamily: "var(--font-mono)", fontSize: "var(--text-sm)" } : undefined} />}
                  </div>
                ))}
                <div className="row">
                  <button className="btn secondary sm" onClick={() => edit({ blocks: [...c.blocks, { kind: "text", title: "Notes", group: "", content: "" }] })}><Plus aria-hidden />Notes</button>
                  <label className="btn secondary sm"><ImagePlus aria-hidden />Image<input type="file" accept={IMAGE_TYPES.join(",")} hidden onChange={(e) => { addImage(e.target.files?.[0]); e.target.value = ""; }} /></label>
                  <span className="muted xs">Images up to 2 MB are stored with the case.</span>
                </div>
              </div>
            </section>
          )}
        </div>
      </div>
      {c && <CasePrint c={c} />}
    </>
  );
}

function CasePrint({ c }: { c: Case }) {
  const groups = new Map<string, CaseBlock[]>();
  for (const b of c.blocks) {
    const g = b.group.trim() || "General";
    groups.set(g, [...(groups.get(g) || []), b]);
  }
  return (
    <div id="case-print">
      <h1>{c.title}</h1>
      {c.labels && <p>{c.labels}</p>}
      {[...groups].map(([g, blocks]) => (
        <div key={g}>
          <h2>{g}</h2>
          {blocks.map((b, i) => (
            <article key={i}>
              <h3>{b.title}</h3>
              {b.kind === "image" ? (safeImage(b.content) ? <img alt={b.title} src={b.content} /> : <p>Invalid image data</p>)
                : <pre style={{ fontFamily: "inherit" }}>{b.kind === "evidence" ? evidenceText(b.content) : b.content}</pre>}
            </article>
          ))}
        </div>
      ))}
    </div>
  );
}
