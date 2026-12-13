import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { get, put } from "./api";
import { useToast } from "./components/ui";
import type { Case } from "./types";

/** The case that "Add to case" buttons across the hub add evidence to. */
interface CaseState {
  activeId: number | null;
  setActiveId: (id: number | null) => void;
  addEvidence: (title: string, group: string, data: unknown) => Promise<void>;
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

  const addEvidence = useCallback(async (title: string, group: string, data: unknown) => {
    if (!activeId) { toast("Open a case under Cases first; evidence is added to the open case."); return; }
    try {
      const c = await get<Case>(`/api/cases/${activeId}`);
      c.blocks.push({ kind: "evidence", title, group: group || "", content: JSON.stringify(data, null, 2) });
      await put(`/api/cases/${activeId}`, c);
      setVersion((v) => v + 1);
      toast(`Added to “${c.title}”`);
    } catch (e) {
      toast(`Could not add to the case: ${(e as Error).message}`);
    }
  }, [activeId, toast]);

  return <Ctx.Provider value={{ activeId, setActiveId, addEvidence, version }}>{children}</Ctx.Provider>;
}
