/**
 * The colour legend's closing words, or null when a row needs someone (pd-list C; task walk 8 Dec, T01: "Nothing for
 * you to do." stood beside a failed ZIP and read as the whole list's state). The words are about the colours only.
 */
export function legendAsksNothing(files: { status: string }[], phoneNeedsSomeone: boolean): string | null {
  if (phoneNeedsSomeone || files.some((f) => f.status === "failed")) return null
  return "The colours ask nothing of you."
}
