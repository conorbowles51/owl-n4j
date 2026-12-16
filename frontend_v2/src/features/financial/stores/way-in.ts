import { create } from "zustand"
import { useFinancialStore } from "./financial.store"

/** The ways in to the Embezzlement review besides a brief (fraud plan U1B F to I). */
export type WayIn = "person" | "account" | "stated" | "production"
export type WayInSubject = { partyId?: string | null; name?: string; accountId?: string }
type Request = { caseId: string; way: WayIn; subject: WayInSubject; at: number }

/** What was asked to open, from a person's or an account's page. Kept in memory only: a reload starts plain. */
export const useWayIn = create<{ request: Request | null; clear: () => void }>((set) => ({
  request: null,
  clear: () => set({ request: null }),
}))

/** Open the Embezzlement review on this person or account. */
export function openWayIn(caseId: string, way: WayIn, subject: WayInSubject = {}) {
  const at = (useWayIn.getState().request?.at ?? 0) + 1
  useWayIn.setState({ request: { caseId, way, subject, at } })
  useFinancialStore.getState().setMainView("embezzlement")
}
