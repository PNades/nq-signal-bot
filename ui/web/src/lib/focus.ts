// The panel's focus account (owner 2026-11-15): the account the top-bar switcher points at. Pages that filter by account
// follow it (Performance from stage 3). It is a viewing choice only: it never changes which accounts trade. Kept per
// browser (localStorage), a per-viewer convenience.
import { createContext, useContext } from "react";

const KEY = "creamflow.focusAccount";

export function readFocus(): string | null {
  try { return localStorage.getItem(KEY); } catch { return null; }
}
export function writeFocus(name: string | null) {
  try { if (name) localStorage.setItem(KEY, name); else localStorage.removeItem(KEY); } catch { /* storage blocked */ }
}

export interface FocusState {
  focus: string | null; setFocus: (name: string) => void;
  /** A page whose numbers still belong to another account (its data for the new focus is loading) holds the top-bar
   *  switcher's label on that account; null lets it follow the focus. So the name and the numbers under it change in
   *  the same frame (design pass 2026-11-30, owner: never one account's name over another's numbers). Set from a layout
   *  effect, so the held label is in place before the frame is painted. */
  holdLabel: (name: string | null) => void;
}
export const FocusContext = createContext<FocusState>({ focus: null, setFocus: () => {}, holdLabel: () => {} });
export const useFocusAccount = () => useContext(FocusContext);
