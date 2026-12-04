/**
 * Where the Phones list and the phone report's Evidence row send people (pd-list). The sibling screens of the 3 Dec
 * redesign are linked only once their page is in this build, so a link never lands on an address that is not there;
 * until then each falls back to the screen that answers the same question today.
 */
const has = (files: Record<string, unknown>) => Object.keys(files).length > 0
const HAS_COMPLETE = has(import.meta.glob("/src/features/phones/**/{Compare,Complete,IsItComplete,Completeness,PhoneComplete}*Page.tsx"))
const HAS_BETWEEN = has(import.meta.glob("/src/features/phones/**/Between*Page.tsx"))
const HAS_ADD = has(import.meta.glob("/src/features/phones/add/AddPhonePage.tsx"))

const c = (caseId: string) => `/cases/${encodeURIComponent(caseId)}`

export const phoneHref = (caseId: string, ext: string) => `${c(caseId)}/phones/${encodeURIComponent(ext)}`
export const phonesHref = (caseId: string) => `${c(caseId)}/phones`
/** "Is it complete?" for one phone (pd-trust); the phone's own page until that page is in the build. */
export const completeHref = (caseId: string, ext: string) => (HAS_COMPLETE ? `${phoneHref(caseId, ext)}/complete` : phoneHref(caseId, ext))
/** Set up, where owners are decided (pd-trust). */
export const setUpHref = (caseId: string, ext?: string) => `${c(caseId)}/phones/set-up${ext ? `?phone=${encodeURIComponent(ext)}` : ""}`
/** Search every phone (pd-search). */
export const searchHref = (caseId: string, q: string) => `${c(caseId)}/phones/search${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`
/** Several phones read together (pd-multi; "All phones together" until it gives its own). */
export const togetherHref = (caseId: string, ids: string[]) => `${c(caseId)}/phones?all=1${ids.length ? `&phones=${ids.map(encodeURIComponent).join(",")}` : ""}`
/** Every conversation between the owners of two phones (pd-search); the two-phone comparison until that page is in. */
export const betweenHref = (caseId: string, a: string, b: string) =>
  HAS_BETWEEN ? `${c(caseId)}/phones/between?phones=${encodeURIComponent(a)},${encodeURIComponent(b)}` : `${c(caseId)}/phones?compare=${encodeURIComponent(a)},${encodeURIComponent(b)}`
/** Add a phone report, or watch one being read (pd-list B). */
export const addHref = (caseId: string, report?: string) =>
  HAS_ADD ? `${c(caseId)}/phones/add${report ? `?report=${encodeURIComponent(report)}` : ""}` : `${c(caseId)}/evidence?add=phone`
