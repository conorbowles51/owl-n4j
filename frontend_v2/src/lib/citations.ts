/**
 * The one parser for citations in answers, report sections, chat and summaries (backend twin:
 * backend/services/case_citations.py).
 *
 * - doc://<evidence_file_id>/<page>, or doc://<evidence_file_id> when no page was given (never page 1).
 *   doc://<evidence_file_id>/t<seconds> is a moment of a recording or a video.
 *   Older text names the file instead: doc://<url-encoded filename>[/<page>] and evidence://<filename>.
 * - txn://<transaction_id>: a ledger row; opens the Financial page on that row at its statement page.
 *   The Financial page payment links written before txn:// (/cases/<case>/financial?...&payment=<id>) are read as txn.
 * - rec://<record_uid>[#<field>]: a phone record (03 section 11.5).
 * - entity://<graph key>: a graph entity; opens the Graph page with that entity selected.
 */
const UUID_TEXT = "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
const UUID = new RegExp(`^${UUID_TEXT}$`)
const FINANCIAL_PATH = new RegExp(`^(?:https?://[^/]+)?/cases/(${UUID_TEXT})/financial\\?(\\S*)$`)
const PAYMENT_PARAM = new RegExp(`(?:^|&)payment=(${UUID_TEXT})(?:&|$)`)
// an app path written with a host: https://<any host>/cases/<id>/..., or https://cases/<id>/... (host dropped)
const APP_URL = new RegExp(`^https?://(?:[^/\\s]+/)*?(cases/${UUID_TEXT}(?:[/?#]\\S*)?)$`)

/**
 * The in-app path of a link a model wrote with a host, e.g. https://example.com/cases/<id>/financial?... or
 * https://cases/<id>/...: Loupe's own pages are never on another host, so the path is what was meant. Null otherwise.
 */
export function appPath(href: string | undefined | null): string | null {
  const match = APP_URL.exec((href ?? "").trim())
  return match ? `/${match[1]}` : null
}

export type Citation =
  | {
      scheme: "doc"
      href: string
      /** the evidence file id (lower case), or the filename when byName */
      target: string
      byName: boolean
      page?: number
      /** a moment of a recording, in seconds from its start */
      atSeconds?: number
      legacy: boolean
    }
  | { scheme: "txn"; href: string; target: string; legacy: boolean; linkedCaseId?: string }
  | { scheme: "rec"; href: string; target: string; field: string | null }
  | { scheme: "entity"; href: string; target: string }

function decode(value: string) {
  try {
    return decodeURIComponent(value)
  } catch {
    return value // older text can hold a literal percent sign
  }
}

export function parseCitation(href: string | undefined | null): Citation | null {
  if (!href) return null
  href = href.trim()
  if (href.startsWith("txn://")) {
    const target = href.slice(6).replace(/\/+$/, "")
    return UUID.test(target) ? { scheme: "txn", href, target: target.toLowerCase(), legacy: false } : null
  }
  if (href.startsWith("entity://")) {
    const key = decode(href.slice(9).replace(/\/+$/, "")).trim()
    return key && key.length <= 512 ? { scheme: "entity", href, target: key } : null
  }
  if (href.startsWith("rec://")) {
    const rest = href.slice(6)
    const hash = rest.indexOf("#")
    const uid = (hash >= 0 ? rest.slice(0, hash) : rest).replace(/\/+$/, "")
    if (!UUID.test(uid)) return null
    const field = hash >= 0 ? decode(rest.slice(hash + 1)) : ""
    return { scheme: "rec", href, target: uid.toLowerCase(), field: field || null }
  }
  if (href.startsWith("doc://") || href.startsWith("evidence://")) {
    const legacy = href.startsWith("evidence://")
    let rest = href.slice(legacy ? 11 : 6)
    let page: number | undefined
    let atSeconds: number | undefined
    if (!legacy) {
      const moment = /\/t(\d+(?:\.\d+)?)$/.exec(rest)
      if (moment) {
        rest = rest.slice(0, moment.index)
        atSeconds = Number(moment[1])
      }
      const suffix = moment ? null : /\/(\d*)$/.exec(rest)
      if (suffix) {
        rest = rest.slice(0, suffix.index)
        const value = Number(suffix[1])
        if (suffix[1] && Number.isSafeInteger(value) && value > 0) page = value
      }
    }
    const target = decode(rest).trim()
    if (!target) return null
    if (UUID.test(target)) return { scheme: "doc", href, target: target.toLowerCase(), byName: false, page, atSeconds, legacy }
    return { scheme: "doc", href, target, byName: true, page, atSeconds, legacy }
  }
  const path = FINANCIAL_PATH.exec(appPath(href) ?? href)
  if (path) {
    const payment = PAYMENT_PARAM.exec(path[2])
    if (payment)
      return { scheme: "txn", href, target: payment[1].toLowerCase(), legacy: true, linkedCaseId: path[1].toLowerCase() }
  }
  return null
}

/** True for every href the citation renderer handles: react-markdown must keep these schemes. */
export function isCitationHref(href: string) {
  return parseCitation(href) !== null
}

const LINK = /\]\(\s*<?((?:doc|txn|rec|entity|evidence):\/\/[^)>\s]*|(?:https?:\/\/[^)\s>]*?)?\/?cases\/[^)\s>]*)>?(?:\s+"[^"]*")?\s*\)/g
const DEFINITION = /^\s*\[[^\]]+\]:\s*<?((?:doc|txn|rec|entity|evidence):\/\/\S+?)>?\s*$/gm

/** Every citation href in Markdown text, in order, once each (inline links and reference definitions). */
export function citationHrefs(markdown: string | undefined | null): string[] {
  const out = new Set<string>()
  for (const pattern of [LINK, DEFINITION]) {
    pattern.lastIndex = 0
    for (const match of (markdown ?? "").matchAll(pattern)) if (parseCitation(match[1])) out.add(match[1].trim())
  }
  return [...out]
}

const INLINE_CITATION = /\[([^\]]+)\]\(\s*<?(?:doc|txn|rec|entity|evidence):\/\/[^)>]*>?\s*\)/g

/** Text for a one-line preview: each citation link as its words ("[a.pdf, p.1](doc://…)" reads "a.pdf, p.1"). The
 * Search box showed a graph summary's link markup as written (17 Nov, lx-demo Lena Marsh). */
export function citationsAsWords(text: string | undefined | null): string {
  return (text ?? "").replace(INLINE_CITATION, "$1")
}

/** The doc:// citation of a file at a page or a moment, or of the file alone when neither is known. */
export function docHref(evidenceFileId: string, page?: number | null, atSeconds?: number | null) {
  if (atSeconds !== undefined && atSeconds !== null) return `doc://${evidenceFileId}/t${atSeconds}`
  return page ? `doc://${evidenceFileId}/${page}` : `doc://${evidenceFileId}`
}

/** Where a citation points, as words after the file's name: ", p.4", ", 01:15", or nothing. */
export function placeWords(page?: number, atSeconds?: number) {
  if (atSeconds === undefined) return page === undefined ? "" : `, p.${page}`
  const two = (n: number) => String(n).padStart(2, "0")
  const whole = Math.floor(atSeconds)
  const hours = Math.floor(whole / 3600)
  return `, ${hours ? `${hours}:` : ""}${two(Math.floor((whole % 3600) / 60))}:${two(whole % 60)}`
}

/** A doc:// citation by filename, for sources that carry no file id. */
export function docHrefByName(filename: string, page?: number | null) {
  const name = encodeURIComponent(filename)
  return page ? `doc://${name}/${page}` : `doc://${name}`
}

/** The key that groups citations of one file (its id, or its name when cited by name). */
export function documentKey(citation: Citation & { scheme: "doc" }) {
  return citation.byName ? `name:${citation.target}` : `id:${citation.target}`
}

/** The Graph page with one entity selected. */
export function entityPath(caseId: string, key: string) {
  return `/cases/${encodeURIComponent(caseId)}/graph?${new URLSearchParams({ entity: key })}`
}

/** The Financial page on one payment: the payment's details open at its statement page. */
export function paymentPath(caseId: string, transactionId: string) {
  return `/cases/${encodeURIComponent(caseId)}/financial?${new URLSearchParams({ view: "transactions", payment: transactionId })}`
}
