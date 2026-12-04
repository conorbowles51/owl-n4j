/**
 * Shared parts of the phone screens (pd-found, redesign of 3 Dec 2026). Use these; never copy them. The guide is
 * headless/phones-design/PARTS.md.
 */
export { PhoneTag } from "./PhoneTag"
export { PhoneName } from "./PhoneName"
export { tagPhone, responseTag, withResponseTags, phoneTagText, switcherText, colourIndex, OWNER_NOT_KNOWN, OWNER_SUGGESTED, type TaggedPhone } from "./phone-tag"
export { useCasePhoneTags, type CasePhoneTags } from "./use-phone-tags"
export { ReadByLoupe } from "./ReadByLoupe"
export { readByLoupeWords, readByLoupeExplanation, READ_BY_LOUPE, type LoupeReading, type LoupeReadingState } from "./read-by-loupe"
export { StatusPill } from "./StatusPill"
export { readStatusOf, readingProgressWords, READ_STATUS_WORDS, READ_STATUS_MEANING, type ReadStatus } from "./read-status"
export { TimesIn } from "./TimesIn"
export { timesInChoices, VIEW_ZONE_CHANGED } from "./times-in-words"
export { useViewZone, type ViewZone } from "./use-view-zone"
export { PhonePageHeader } from "./PhonePageHeader"
export { swapPhoneInPath } from "./header-path"
export { formatWhen, formatDate, formatDayLong, formatDateSpan, parseDayWords, parseReportStamp } from "@/lib/evidence-time"
export { phoneFactsQuery, factsTile, type FactsSection, type FactsTile, type FactsPart, type PhoneFactsCounts, type PhoneFactsShape, type PhoneFactsOwner, type PhoneFactsCompleteness, type PhoneFactsStop, type PhoneFactsPeople, type FactsPerson, type FactsOtherPhone, type FactsDay, type FactsWeek, type FactsGap, type PhoneFactsCheckRow, type FactsMediaKind, type FactsMediaSource, type FactsMediaCount } from "./facts"
export { NarrowCaseBar } from "./NarrowCaseBar"
export { useKeptScroll, KEPT_SCROLL_WAIT_MS } from "./use-kept-scroll"
export { useNarrowPhoneShell, isConversationPath, OPEN_SIDE_MENU } from "./narrow-shell"
