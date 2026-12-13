import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { post } from "./api";
import { useToast } from "./components/ui";
import type { EvidenceSource } from "./report";

/** The case that "Add to case" buttons across the hub add evidence to. */
interface CaseState {
  activeId: number | null;
  setActiveId: (id: number | null) => void;
  /** Adds a snapshot of what the user is looking at. ``group`` is the report section, usually the site. */
  addEvidence: (source: EvidenceSource, title: string, group: string, data: object) => Promise<void>;
  version: number;
}

const Ctx = createContext<CaseState>(null as unknown as CaseState);
export const useCases = () => useContext(Ctx);
const KEY = "hub.activeCase";

export function CaseProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const [activeId, setActive] = useState<number | null>(() => Number(localStorage.getItem(KEY)) || null);
  const [version, setVersion] = useState(0);
  const setActiveId = useCallback((id: number | null) => {
    setActive(id);
    if (id) localStorage.setItem(KEY, String(id)); else localStorage.removeItem(KEY);
  }, []);

  const addEvidence = useCallback(async (source: EvidenceSource, title: string, group: string, data: object) => {
    if (!activeId) { toast("Open a case under Cases first; evidence is added to the open case."); return; }
    try {
      // Appended on the server, so it never collides with edits to the case in progress.
      const r = await post<{ title: string; blocks: number }>(`/api/cases/${activeId}/evidence`, { source, title, group: group || "", data });
      setVersion((v) => v + 1);
      toast(`Added to “${r.title}” (${r.blocks} item${r.blocks === 1 ? "" : "s"})`);
    } catch (e) {
      toast(`Could not add to the case: ${(e as Error).message}`);
    }
  }, [activeId, toast]);

  return <Ctx.Provider value={{ activeId, setActiveId, addEvidence, version }}>{children}</Ctx.Provider>;
}
