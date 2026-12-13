/**
 * Which language a chat's PDF prints (cf-trans D): the original only, the English only, or both, side by side in the
 * chat's order or as two parts in one file (the original, then the English). Every choice covers the same messages;
 * English a person corrected prints as corrected, with a pencil, and is listed at the end with who corrected it.
 */
export type ExportLanguage = "original" | "english" | "both" | "sections"

export const EXPORT_LANGUAGES: { value: ExportLanguage; words: string }[] = [
  { value: "both", words: "Both, side by side" },
  { value: "sections", words: "Both, the original first and then the English" },
  { value: "original", words: "Original only" },
  { value: "english", words: "English only" },
]

/** The cover title's first words for each choice. */
export function languageTitle(language: ExportLanguage, from = "Spanish"): string {
  return language === "original" ? from : language === "english" ? "English translation" : `${from} and English`
}
