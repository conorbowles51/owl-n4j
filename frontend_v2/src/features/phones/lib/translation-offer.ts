import type { StreamRow } from "../schemas"

// A call notice the app writes as a message ("Incoming Call", "Missed video call") and the app's own system lines
// are not words a person wrote: no translation is offered for them (lx-walkfix F: 205 such lines on one phone of the
// walked case each said "Not translated yet. Translate.").
const CALL_NOTICE = /^(incoming|outgoing|missed|cancell?ed|rejected|declined|unanswered)( voice| video)? call$/i

function fromTheApp(row: StreamRow) {
  return row.from?.identifier?.kind === "app_user" && (row.from.identifier.display ?? "").trim().toLowerCase() === "system message"
}

/** Whether the English panel offers a translation for a row: a message with words a person wrote. */
export function offersTranslation(row: StreamRow) {
  return !!row.body?.trim() && row.kind !== "call" && row.kind !== "record" && !CALL_NOTICE.test(row.body.trim()) && !fromTheApp(row)
}
