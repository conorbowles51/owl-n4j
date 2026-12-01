import type { ComponentType } from "react"

/**
 * lx-transview's side panel beside a conversation (lx-chatreader E). The Conversations page renders this component
 * in its own column when it is set and a conversation is open; null shows nothing. lx-transview owns this value.
 */
export const TranslationPanelSlot: ComponentType<{ caseId: string; threadKey: string }> | null = null
