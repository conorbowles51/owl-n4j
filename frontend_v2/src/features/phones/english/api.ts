import { fetchAPI } from "@/lib/api-client"

/** Calls for English beside the original and fixing translations for counsel (pd-trans). */

export type EnglishMode = "beside" | "off" | "only"

export interface EnglishView {
  shown: boolean
  mode: EnglishMode
  /** whose choice decides: the person's for this conversation, theirs for every conversation, or the case's default */
  basis: "conversation" | "mine" | "case"
  case: { shown: boolean; mode?: EnglishMode; set_by: string | null; set_at: string | null }
  mine?: { shown: boolean; mode: EnglishMode; set_at: string } | null
}

export async function getEnglishView(caseId: string, threadKey: string) {
  return fetchAPI<EnglishView>(`/api/phones/translations/view?case_id=${encodeURIComponent(caseId)}&thread_key=${encodeURIComponent(threadKey)}`)
}

export async function setEnglishMode(caseId: string, threadKey: string, mode: EnglishMode) {
  return fetchAPI<EnglishView>("/api/phones/translations/view", { method: "PUT", body: { case_id: caseId, thread_key: threadKey, mode } })
}

export interface RestOfThread {
  messages_with_text: number
  with_english: number
  waiting: number
  to_translate: number
  chars: number
  seconds: number
  duration_words: string
  cost_usd: number
}

export async function getRestOfThread(caseId: string, threadKey: string) {
  return fetchAPI<RestOfThread>(`/api/phones/threads/translate/preview?case_id=${encodeURIComponent(caseId)}&thread_key=${encodeURIComponent(threadKey)}`)
}

export async function translateRest(caseId: string, threadKey: string) {
  return fetchAPI<{ queued: number }>("/api/phones/threads/translate", { method: "POST", body: { case_id: caseId, thread_key: threadKey } })
}

export async function saveLine(caseId: string, translationId: string, text: string) {
  return fetchAPI<{ id: string }>(`/api/phones/translations/${encodeURIComponent(translationId)}/line`, { method: "POST", body: { case_id: caseId, text } })
}

export async function undoLine(caseId: string, translationId: string) {
  return fetchAPI<{ id: string; english: string }>(`/api/phones/translations/${encodeURIComponent(translationId)}/undo`, { method: "POST", body: { case_id: caseId } })
}

export async function lineIsRight(caseId: string, translationId: string) {
  return fetchAPI<{ id: string }>(`/api/phones/translations/${encodeURIComponent(translationId)}/right`, { method: "POST", body: { case_id: caseId } })
}

export interface RulePreview {
  source_word: string
  machine_english: string
  english: string
  lines: number
  left: number
  items: { translation_id: string; event_uid: string; original: string; before: string; after: string }[]
}

export interface RuleMade {
  rule_id: string
  changed: number
  left: number
  source_word: string
  english: string
}

export async function previewRule(caseId: string, sourceWord: string, machineEnglish: string, english: string) {
  return fetchAPI<RulePreview>("/api/phones/translation-rules", { method: "POST", body: { case_id: caseId, source_word: sourceWord, machine_english: machineEnglish, english, apply: false }, read: true })
}

export async function makeRule(caseId: string, sourceWord: string, machineEnglish: string, english: string) {
  return fetchAPI<RuleMade>("/api/phones/translation-rules", { method: "POST", body: { case_id: caseId, source_word: sourceWord, machine_english: machineEnglish, english, apply: true } })
}

export async function undoRule(caseId: string, ruleId: string) {
  return fetchAPI<{ rule_id: string; undone: number; kept: number }>(`/api/phones/translation-rules/${encodeURIComponent(ruleId)}/undo`, { method: "POST", body: { case_id: caseId } })
}

export interface TranslationSetting {
  mode: "every" | "asked"
  words: string
  set_by: string | null
  set_at: string | null
  default: boolean
  untranslated: { messages: number; chars: number }
  estimate: { seconds: number; cost_usd: number; words: string }
  choices: { mode: "every" | "asked"; words: string }[]
}

export interface UnsureLine {
  translation_id: string
  event_uid: string
  thread_key: string | null
  extraction_id: string
  original: string
  english: string
  doubts: { es: string | null; en: string | null; p?: number | null }[]
  word: string | null
  where: string
}

export interface TranslationReview {
  counts: {
    translated: number
    corrected_by_person: number
    changed_by_rule: number
    checked: number
    unsure: number
    not_scored_yet: number
    words_to_check: number
    languages: string[]
  }
  words: {
    open: { es: string; machine_english: string; lines: number }[]
    open_total: number
    rules: { rule_id: string; es: string; machine_english: string; english: string; lines: number; left: number; by: string | null; at: string | null }[]
  }
  unsure: { total: number; offset: number; items: UnsureLine[]; zone: string }
  setting: TranslationSetting
  chats: { total: number; items: TranslatedChat[] }
}

export interface TranslatedChat {
  thread_key: string
  extraction_id: string
  tag: string
  title: string
  lines: number
  unsure: number
  unchecked: number
}

export async function getTranslationReview(caseId: string, limit = 4, threadKey?: string) {
  const t = threadKey ? `&thread_key=${encodeURIComponent(threadKey)}` : ""
  return fetchAPI<TranslationReview>(`/api/phones/translation-review?case_id=${encodeURIComponent(caseId)}&limit=${limit}${t}`)
}

export async function getTranslationSetting(caseId: string) {
  return fetchAPI<TranslationSetting>(`/api/phones/translations/setting?case_id=${encodeURIComponent(caseId)}`)
}

export async function setTranslationSetting(caseId: string, mode: "every" | "asked") {
  return fetchAPI<TranslationSetting>("/api/phones/translations/setting", { method: "PUT", body: { case_id: caseId, mode } })
}
