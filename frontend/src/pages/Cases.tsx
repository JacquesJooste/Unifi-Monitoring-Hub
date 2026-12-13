import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Eye, FileText, ImagePlus, PenLine, Plus, Printer, Save, Trash2, X } from "lucide-react";
import { ApiError, del, get, post, put } from "../api";
import { useCases } from "../cases";
import { Empty, PageHead, Spinner, useToast } from "../components/ui";
import { ago } from "../format";
import { blockKind, CaseReport, EvidenceView, safeImage } from "../report";
import type { Case, CaseBlock } from "../types";

interface CaseSummary { id: number; title: string; revision: number; updated_at: string }
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];

function newBlockId(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function sameBlock(a: CaseBlock, b: CaseBlock): boolean {
  return JSON.stringify([a.id, a.kind, a.source || "", a.title, a.group, a.content,
    a.note || "", a.added_by || "", a.added_at || ""]) ===
    JSON.stringify([b.id, b.kind, b.source || "", b.title, b.group, b.content,
      b.note || "", b.added_by || "", b.added_at || ""]);
}

/** Keep local edits while rebasing only appends made against the unchanged server copy. */
function mergeConcurrentAppends(original: Case, local: Case, server: Case): Case | null {
  if (local.id !== original.id || server.id !== original.id ||
      server.title !== original.title || server.labels !== original.labels || server.summary !== original.summary ||
      server.blocks.length < original.blocks.length ||
      !original.blocks.every((block, i) => sameBlock(block, server.blocks[i]))) return null;
  const serverAdded = server.blocks.slice(original.blocks.length);
  const knownLocal = new Map(local.blocks.map((block) => [block.id, block]));
  const addedIds = new Set(original.blocks.map((block) => block.id));
  const toMerge: CaseBlock[] = [];
  for (const block of serverAdded) {
    if (block.kind !== "evidence" || !block.added_at || !block.id || addedIds.has(block.id)) return null;
    addedIds.add(block.id);
    const localBlock = knownLocal.get(block.id);
    if (localBlock && !sameBlock(localBlock, block)) return null;
    if (!localBlock) toMerge.push(block);
  }
  return { ...local, revision: server.revision, blocks: [...local.blocks, ...toMerge] };
}

export default function Cases() {
  const { activeId, setActiveId, version } = useCases();
  const toast = useToast();
  const [list, setList] = useState<CaseSummary[] | null>(null);
  const [c, setC] = useState<Case | null>(null);
  const [original, setOriginal] = useState<Case | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(false);

  const loadList = () => get<CaseSummary[]>("/api/cases").then(setList).catch(() => setList([]));
  useEffect(() => { loadList(); }, [version]);
  useEffect(() => {
    if (!activeId) { setC(null); setOriginal(null); return; }
    if (dirty && c?.id === activeId) return; // merged on save instead
    get<Case>(`/api/cases/${activeId}`).then((x) => { setC(x); setOriginal(x); setDirty(false); }).catch(() => setActiveId(null));
  }, [activeId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty) e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const select = (id: number | null) => {
    if (dirty && !confirm("Discard unsaved changes to this case?")) return;
    setDirty(false); setError(""); setPreview(false);
    if (id !== activeId) setOriginal(null);
    setActiveId(id);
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
    const x = await post<Case>("/api/cases", { title: "New investigation", labels: "", summary: "", blocks: [] });
    setDirty(false); setPreview(false); setActiveId(x.id); setC(x); setOriginal(x); loadList();
  };
  const save = async (): Promise<boolean> => {
    if (!c) return false;
    if (!c.title.trim()) { setError("A case needs a title."); return false; }
    setBusy(true); setError("");
    try {
      let body = c;
      for (let attempt = 0; ; attempt++) {
        try {
          const x = await put<Case>(`/api/cases/${c.id}`, body);
          setC(x); setOriginal(x); setDirty(false); loadList();
          toast(body.blocks.length > c.blocks.length ? "Case saved, including evidence added while you were editing" : "Case saved");
          return true;
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 409) || attempt > 0 || !original) throw e;
          const server = await get<Case>(`/api/cases/${c.id}`);
          const merged = mergeConcurrentAppends(original, c, server);
          if (!merged) throw e;
          body = merged;
        }
      }
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409 ? "This case was changed by someone else. Reload it, then redo your edits." : (e as Error).message);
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
    reader.onload = () => edit({ blocks: [...c.blocks, { id: newBlockId(), kind: "image", title: file.name.replace(/\.[a-z]+$/i, ""), group: "", content: String(reader.result), note: "" }] });
    reader.onerror = () => setError("Could not read the image.");
    reader.readAsDataURL(file);
  };
  const print = async () => { if (!dirty || (await save())) setTimeout(() => window.print(), 50); };
  const groups = c ? [...new Set(c.blocks.map((b) => b.group.trim()).filter(Boolean))] : [];

  return (
    <>
      <div className="no-print">
        <PageHead title="Cases" sub="Collect alarms, site snapshots, AI findings, notes and screenshots into a report you can print or save as PDF.">
          <button className="btn" onClick={create}><Plus aria-hidden />New case</button>
        </PageHead>
        <div className="two-col narrow-left">
          <section className="card">
            <div className="card-head"><h2>All cases</h2></div>
            {!list ? <div className="card-pad"><Spinner /></div> : list.length === 0 ? <Empty title="No cases yet">Create one, then use “Add to case” on alarms, sites and AI summaries and conversations.</Empty>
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
                <h2>{dirty ? "Unsaved changes" : preview ? "Report preview" : "Case"}</h2>
                <div className="row">
                  <button className="btn ghost sm" onClick={() => select(null)} aria-label="Close case"><X aria-hidden /></button>
                  <button className="btn danger sm" onClick={remove}><Trash2 aria-hidden />Delete</button>
                  <button className="btn secondary sm" onClick={() => setPreview((p) => !p)}>{preview ? <><PenLine aria-hidden />Edit</> : <><Eye aria-hidden />Preview</>}</button>
                  <button className="btn secondary sm" onClick={print}><Printer aria-hidden />Print / PDF</button>
                  <button className="btn sm" onClick={save} disabled={busy || !dirty}><Save aria-hidden />Save</button>
                </div>
              </div>
              {error && <div className="card-pad" style={{ paddingBottom: 0 }}><div className="notice error">{error} {error.includes("Reload") && <button className="btn secondary sm" onClick={() => { setDirty(false); get<Case>(`/api/cases/${c.id}`).then(setC); setError(""); }}>Reload</button>}</div></div>}
              {preview ? <div className="report-frame"><CaseReport c={c} /></div> : (
                <div className="card-pad stack">
                  <div className="case-details">
                    <label className="field">Title<input value={c.title} maxLength={200} onChange={(e) => edit({ title: e.target.value })} /></label>
                    <label className="field">Labels<input value={c.labels} maxLength={1000} placeholder="Comma separated, e.g. ISP, outage, Riverside" onChange={(e) => edit({ labels: e.target.value })} /></label>
                    <label className="field">Summary<textarea rows={4} value={c.summary || ""} maxLength={20000} onChange={(e) => edit({ summary: e.target.value })}
                      placeholder="Opens the report. What happened or what is being asked, who is affected and what you need from the reader (e.g. the ISP, the client or the support team)." /></label>
                  </div>
                  <datalist id="case-groups">{groups.map((g) => <option key={g} value={g} />)}</datalist>
                  {c.blocks.length === 0 && <p className="muted small" style={{ margin: 0 }}>No content yet. Add notes or images here, or use “Add to case” on alarms, sites, AI summaries and AI conversations.</p>}
                  {c.blocks.map((b, i) => {
                    const kind = blockKind(b);
                    const Icon = kind.icon;
                    return (
                      <div key={b.id} className={`case-block kind-${b.kind === "evidence" ? b.source || "evidence" : b.kind}`}>
                        <div className="row" style={{ justifyContent: "space-between" }}>
                          <span className="kind"><Icon aria-hidden />{kind.label}{b.added_by && <span className="muted"> · added by {b.added_by}{b.added_at ? `, ${ago(b.added_at)}` : ""}</span>}</span>
                          <div className="row">
                            <button className="btn ghost sm icon" onClick={() => move(i, -1)} disabled={i === 0} aria-label="Move up"><ArrowUp aria-hidden /></button>
                            <button className="btn ghost sm icon" onClick={() => move(i, 1)} disabled={i === c.blocks.length - 1} aria-label="Move down"><ArrowDown aria-hidden /></button>
                            <button className="btn ghost sm icon" onClick={() => edit({ blocks: c.blocks.filter((_, n) => n !== i) })} aria-label="Remove item"><Trash2 aria-hidden /></button>
                          </div>
                        </div>
                        <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: 8 }}>
                          <input aria-label="Heading" placeholder="Heading" value={b.title} maxLength={300} onChange={(e) => editBlock(i, { title: e.target.value })} />
                          <input aria-label="Report section" placeholder="Report section, e.g. site name" list="case-groups" value={b.group} maxLength={300} onChange={(e) => editBlock(i, { group: e.target.value })} />
                        </div>
                        {b.kind === "text" ? (
                          <textarea rows={4} value={b.content} onChange={(e) => editBlock(i, { content: e.target.value })} aria-label="Notes" placeholder="Findings, actions taken, next steps…" />
                        ) : (
                          <>
                            <div className={`case-preview ${b.kind === "image" ? "image" : ""}`}>
                              {b.kind === "image" && !safeImage(b.content) ? <p className="error-text">Invalid image data</p> : <div className="report embedded"><EvidenceView block={b} /></div>}
                            </div>
                            <textarea rows={2} value={b.note || ""} maxLength={20000} onChange={(e) => editBlock(i, { note: e.target.value })} aria-label="Analyst note"
                              placeholder={b.kind === "image" ? "Caption or what to look at in this image (printed with it)" : "Analyst note: why this matters, what you concluded (printed with it)"} />
                            {b.kind === "evidence" && (
                              <details className="raw">
                                <summary className="xs muted">Source data</summary>
                                <textarea rows={8} value={b.content} onChange={(e) => editBlock(i, { content: e.target.value })} aria-label="Source data"
                                  style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-sm)", marginTop: 8 }} />
                              </details>
                            )}
                          </>
                        )}
                      </div>
                    );
                  })}
                  <div className="row">
                    <button className="btn secondary sm" onClick={() => edit({ blocks: [...c.blocks, { id: newBlockId(), kind: "text", title: "Notes", group: "", content: "", note: "" }] })}><Plus aria-hidden />Notes</button>
                    <label className="btn secondary sm"><ImagePlus aria-hidden />Image<input type="file" accept={IMAGE_TYPES.join(",")} hidden onChange={(e) => { addImage(e.target.files?.[0]); e.target.value = ""; }} /></label>
                    <span className="muted xs">Images up to 2 MB are stored with the case.</span>
                  </div>
                </div>
              )}
            </section>
          )}
        </div>
      </div>
      {c && <div className="print-only"><CaseReport c={c} id="case-print" /></div>}
    </>
  );
}
