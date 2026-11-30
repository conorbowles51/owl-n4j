import { describe, expect, it } from "vitest"
import { timeLeftWords, transcriptionWords, translationWords } from "./automatic-words"

const t = { files: 212, done: 140, no_sound_track: 0, failed: 0, waiting: 50, left: 72, per_hour: 36, hours_left: 2, automatic: true, stopped_by_person: false, position: 2, cases_in_order: 5 }

describe("automatic reading on Set up", () => {
  it("says how many voice notes are transcribed and the time left at the measured pace", () => {
    expect(transcriptionWords(t)[0]).toBe("Voice notes and videos: 140 of 212 transcribed, about 2 hours left at the pace of the last hour.")
    expect(timeLeftWords(0.4)).toBe("under an hour left")
    expect(timeLeftWords(100)).toBe("about 4 days left")
  })
  it("counts files with no sound track apart and says when nothing finished in the last hour", () => {
    const w = transcriptionWords({ ...t, no_sound_track: 12, per_hour: 0, hours_left: null })
    expect(w[0]).toBe("Voice notes and videos: 140 of 200 transcribed.")
    expect(w[1]).toContain("This case is 2 of 5")
    expect(w[2]).toBe("12 files have no sound track, so there is nothing to transcribe.")
  })
  it("names a language with no translation model with its count", () => {
    const w = translationWords({ identified: 30, messages_with_text: 40, automatic: true, by_outcome: { web_page: 1 }, languages: [
      { language: "es", name: "Spanish", items: 20, translated: 18, waiting: 2, model_installed: true, how: null, words: null },
      { language: "ti", name: "Tigrinya", items: 12, translated: 0, waiting: 0, model_installed: false, how: null, words: "12 texts in Tigrinya: no translation model on this server" }] })
    expect(w).toContain("20 in Spanish: 18 translated, 2 waiting.")
    expect(w).toContain("12 texts in Tigrinya: no translation model on this server")
    expect(w.at(-1)).toContain("1 mail is written as a web page")
  })
})
