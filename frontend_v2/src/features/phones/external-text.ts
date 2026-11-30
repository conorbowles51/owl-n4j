import type { ExternalProcessing } from "./api"

/** What a phone's Outside services decision means, in words. Only a recorded withdrawal reads "Not allowed"; with no
 * decision, the phone's files stay with Loupe, and its messages are still read by Loupe's AI features, because the
 * decision does not cover model reading (Neil, 1 Nov 2026). */
export function decisionText(state: ExternalProcessing): string {
  const by = `${state.decided_by ? ` by ${state.decided_by}` : ""}${state.reason ? `: ${state.reason}` : ""}`
  if (state.external_processing) return `Allowed${by}.`
  if (!state.decided_at) return "No decision: its files and addresses do not go to outside services. Loupe's AI features still read its messages."
  return `Not allowed${by}. Loupe's AI features still read its messages.`
}
