import type { ParticipantLabelData } from "../schemas"

/**
 * One participant as 03 section 3.3 writes it; the same text as the server's ``labels.label_text`` so the row, copy
 * and export agree.
 */

export const NO_NAME = "(no name on this phone)"
const APP_WORDS: Record<string, string> = {
  whatsapp: "WhatsApp", telegram: "Telegram", signal: "Signal", facebook: "Facebook", messenger: "Messenger",
  instagram: "Instagram", skype: "Skype", viber: "Viber", snapchat: "Snapchat", wechat: "WeChat", line: "LINE",
  apple: "Apple", google: "Google",
}

export function identifierText(id: ParticipantLabelData["identifier"]): string | null {
  if (!id) return null
  // the messaging app's own sender of notices, as the server writes it (labels.identifier_text)
  if (id.kind === "app_user" && (id.display ?? "").trim().toLowerCase() === "system message") return "System Message (the app's own notices)"
  if (id.kind === "app_user") {
    const app = APP_WORDS[(id.subkind ?? "").split("_")[0].toLowerCase()] ?? APP_WORDS[(id.app ?? "").toLowerCase()]
    return app ? `${app} id ${id.display}` : `app id ${id.display}`
  }
  // the phone's own Bluetooth identity from the report header (cb-coloc-rest B)
  if (id.subkind === "bluetooth_address") return `Bluetooth address ${id.display}`
  if (id.subkind === "bluetooth_name") return `Bluetooth name ${id.display}`
  return id.display
}

/**
 * The same words as labelText for a row on screen, with the owner's phone named by its tag: "Owner of PH1: Priya
 * Halloran (+1 717-555-0211)" (pd-found A, UXP-17). Copied text and exports keep labelText's full phone label, which
 * the row's hover also shows.
 */
export function labelTextOnScreen(l: ParticipantLabelData | null | undefined): string {
  return l?.is_owner && l.phone_tag ? labelText({ ...l, phone_label: l.phone_tag }) : labelText(l)
}

export function labelText(l: ParticipantLabelData | null | undefined): string {
  if (!l) return "(sender not recorded)"
  const ident = identifierText(l.identifier)
  const name = l.name
  // the app's sender of notices, its name said once
  if (ident && l.identifier?.kind === "app_user" && ["", "system message"].includes((name ?? "").trim().toLowerCase()) && (l.identifier.display ?? "").trim().toLowerCase() === "system message") return ident
  if (l.is_owner) {
    let who = `Owner of ${l.phone_label ?? "this phone"}`
    if (l.owner_basis === "manual") who += " [Owner set by a person]"
    if (!ident) return `${who}${name ? `: ${name}` : ""} (number not in the extraction)`
    return name ? `${who}: ${name} (${ident})` : `${who} (${ident})`
  }
  if (!ident) return `${name ?? NO_NAME} (no identifier recorded)`
  return `${name ?? NO_NAME} (${ident})`
}
