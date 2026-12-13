import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import type { StreamRow, Translation } from "../schemas"
import { changedWords, markWords, originalWords, progressWords, restShort, restWords, splitDoubtful } from "./words"

const english = vi.hoisted(() => ({
  saveLine: vi.fn(async () => ({ id: "tr1" })),
  undoLine: vi.fn(async () => ({ id: "tr1", english: "x" })),
  lineIsRight: vi.fn(async () => ({ id: "tr1" })),
  previewRule: vi.fn(async () => ({ source_word: "taller", machine_english: "workshop", english: "garage", lines: 9, left: 0, items: [] as { translation_id: string; event_uid: string; original: string; before: string; after: string }[] })),
  makeRule: vi.fn(async () => ({ rule_id: "r1", changed: 9, left: 0, source_word: "taller", english: "garage" })),
  undoRule: vi.fn(),
  getTranslationReview: vi.fn(),
  getTranslationSetting: vi.fn(),
  setTranslationSetting: vi.fn(),
  getEnglishView: vi.fn(),
  setEnglishMode: vi.fn(),
}))
vi.mock("./api", async (orig) => ({ ...(await orig<object>()), ...english }))
const phones = vi.hoisted(() => ({ getTranslations: vi.fn(async () => ({})), createExport: vi.fn(async () => ({ export_id: "e1" })), getExport: vi.fn(), setMyEnglish: vi.fn(async () => ({ mode: "beside", shown: true, basis: "mine", cleared: 0 })), getTranslationView: vi.fn(async () => ({ shown: false, mode: "off", basis: "case", case: { shown: false, mode: "off", set_by: null, set_at: null }, mine: null, set_by: null, set_at: null })), setCaseEnglishMode: vi.fn(async () => ({ shown: true, mode: "only", set_by: "Synthetic Person", set_at: null })) }))
vi.mock("../api", async (orig) => ({ ...(await orig<object>()), ...phones }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { id: "case-1", title: "Synthetic case" } }) }))
vi.mock("@/features/cases/hooks/use-case-permissions", () => ({ useCasePermissions: () => ({ canEdit: true }) }))
vi.mock("@/features/phones/common", () => ({ PhonePageHeader: ({ page }: { page: string }) => <div>Phones / {page}</div> }))

const machine = { kind: "machine", words: "Machine", was: null, doubts: [] }
function tr(over: Partial<Translation> = {}): Translation {
  return { id: "tr1", source_type: "message", source_key: "m1", state: "done", outcome: "translated", text: "Tomorrow at 8 at the workshop", segments: [], error: null, detected_language: "es", detected_language_name: "Spanish", detected_confidence: 0.9, model: "opus-mt-es-en", model_id: null, model_version: "r1", weights_sha256: null, label: null, language_words: null, outcome_words: null, provider_words: null, stale: false, stale_words: null, machine_generated: true, effective_text: "Tomorrow at 8 at the workshop", mark: machine, ...over } as Translation
}
const row = (t: Translation) => ({ event_uid: "m1", record_uid: "r1", kind: "message", body: "Mañana a las 8 en el taller", copies: { count: 1, record_uids: [] }, translation: t }) as unknown as StreamRow

async function cell(t: Translation, canEdit = true) {
  const { EnglishCell } = await import("./EnglishCell")
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <EnglishCell caseId="case-1" row={row(t)} canEdit={canEdit} />
    </QueryClientProvider>,
  )
}

describe("English words", () => {
  it("says how many have English and what translating the rest costs, or nothing when all have it", () => {
    expect(restWords({ messages_with_text: 88, with_english: 62, waiting: 0, to_translate: 26, chars: 900, seconds: 20, duration_words: "about 20 seconds", cost_usd: 0 })).toBe(
      "62 of 88 messages have English. Translating the other 26 takes about 20 seconds on this server, at no charge.",
    )
    expect(restWords({ messages_with_text: 2, with_english: 2, waiting: 0, to_translate: 0, chars: 0, seconds: 0, duration_words: "", cost_usd: 0 })).toBeNull()
    // at phone width the same three facts in one short line
    expect(restShort({ messages_with_text: 88, with_english: 62, waiting: 0, to_translate: 26, chars: 900, seconds: 20, duration_words: "about 20 seconds", cost_usd: 0 })).toBe("26 without English: about 20 seconds, no charge.")
    expect(restShort({ messages_with_text: 2, with_english: 2, waiting: 0, to_translate: 0, chars: 0, seconds: 0, duration_words: "", cost_usd: 0 })).toBeNull()
  })

  it("after Translate, says how far it has got, from the count read again (task walk T05)", () => {
    const r = { messages_with_text: 78, with_english: 38, waiting: 40, to_translate: 0, chars: 0, seconds: 0, duration_words: "", cost_usd: 0 }
    expect(progressWords(undefined, 17)).toBe("17 messages are being translated on this server. Each line shows its English when it is ready.")
    expect(progressWords(r, 78)).toBe("38 of 78 messages have English. 40 still being translated on this server; each line shows its English when it is ready.")
    expect(progressWords({ ...r, with_english: 78, waiting: 0 }, 78)).toBe("78 of 78 messages have English. Translating is finished.")
    expect(progressWords({ ...r, with_english: 71, waiting: 0, to_translate: 7 }, 78)).toBe("71 of 78 messages have English. 7 could not be translated yet.")
  })

  it("finds the one changed stretch of words, and refuses a rewrite", () => {
    expect(changedWords("Tomorrow at 8 at the workshop", "Tomorrow at 8 at the garage")).toEqual({ from: "workshop", to: "garage" })
    expect(changedWords("Do you have the wool?", "Do you have the money?")).toEqual({ from: "wool", to: "money" })
    expect(changedWords("same", "same")).toBeNull()
    expect(changedWords("a b c d e f", "z y x w v u")).toBeNull()
  })

  it("underlines doubtful words whole, any case, and lists the original's words once", () => {
    expect(splitDoubtful("The Workshop and workshops", ["workshop"])).toEqual([
      { text: "The ", doubtful: false },
      { text: "Workshop", doubtful: true },
      { text: " and workshops", doubtful: false },
    ])
    expect(originalWords("¿Ya tienes la lana? La lana, sí")).toEqual(["Ya", "tienes", "la", "lana", "sí"])
  })

  it("names whose English a line shows", () => {
    expect(markWords(tr())).toBe("Machine")
    expect(markWords(tr({ mark: undefined, origin: { state: "corrected", words: null, confirmed: true }, corrected_by: "Synthetic Person" }))).toBe("Corrected by Synthetic Person")
  })
})

describe("EnglishCell", () => {
  beforeEach(() => vi.clearAllMocks())

  it("a corrected line keeps the machine's English visible, struck through, with Undo", async () => {
    await cell(tr({ effective_text: "Do you have the money yet?", corrected_text: "Do you have the money yet?", text: "Do you have the wool yet?", mark: { kind: "person", words: "Corrected by Synthetic Person", was: "Do you have the wool yet?", doubts: [] } }))
    expect(screen.getByText("Do you have the money yet?")).toBeInTheDocument()
    // cf-trans B: a small pencil, whose words say who corrected it and keep the machine's English
    expect(document.querySelector('[data-sign="pencil"]')).toHaveAttribute("title", "Corrected by Synthetic Person. The machine's English, kept: “Do you have the wool yet?”.")
    expect(screen.getByTestId("machine-kept")).toHaveTextContent("Corrected by Synthetic Person. Machine's English: Do you have the wool yet?")
    expect(screen.getByTestId("machine-kept").querySelector("s")).toHaveTextContent("Do you have the wool yet?")
    expect(screen.queryByText(/^Machine$/)).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Undo" }))
    await waitFor(() => expect(english.undoLine).toHaveBeenCalledWith("case-1", "tr1"))
  })

  it("an unsure line underlines the word and offers It is right", async () => {
    await cell(tr({ mark: { kind: "unsure", words: "Machine, unsure of “taller”", was: null, doubts: [{ es: "taller", en: "workshop", p: 0.08 }] } }))
    expect(screen.queryByText("Machine, unsure of “taller”")).toBeNull()
    expect(document.querySelector("[data-doubtful]")).toHaveTextContent("workshop")
    expect(document.querySelector("[data-doubtful]")).toHaveAttribute("title", expect.stringContaining("unsure of this word"))
    fireEvent.click(screen.getByRole("button", { name: "It is right" }))
    await waitFor(() => expect(english.lineIsRight).toHaveBeenCalledWith("case-1", "tr1"))
  })

  it("correcting one word offers it for every line of the case that uses it, and saves a word rule", async () => {
    const t = tr({ mark: { kind: "unsure", words: "Machine, unsure of “taller”", was: null, doubts: [{ es: "taller", en: "workshop", p: 0.08 }] } })
    phones.getTranslations.mockResolvedValue({ m1: t } as never)
    await cell(t)
    fireEvent.click(screen.getByRole("button", { name: "Correct" }))
    fireEvent.change(screen.getByLabelText("Correct this line"), { target: { value: "Tomorrow at 8 at the garage" } })
    const offer = await screen.findByText("Translate “taller” as “garage” in all 9 lines of this case that use it. You can see and undo each one.")
    expect(within(offer.closest("label")!).getByRole("checkbox")).toBeChecked()
    fireEvent.click(screen.getByRole("button", { name: "Save" }))
    await waitFor(() => expect(english.makeRule).toHaveBeenCalledWith("case-1", "taller", "workshop", "garage"))
    expect(english.saveLine).not.toHaveBeenCalled()
    expect(await screen.findByText("“taller” is now “garage” in 9 lines of this case.")).toBeInTheDocument()
  })

  it("unticking the offer corrects only this line", async () => {
    await cell(tr({ mark: { kind: "unsure", words: "Machine, unsure of “taller”", was: null, doubts: [{ es: "taller", en: "workshop", p: 0.08 }] } }))
    fireEvent.click(screen.getByRole("button", { name: "Correct" }))
    fireEvent.change(screen.getByLabelText("Correct this line"), { target: { value: "Tomorrow at 8 at the garage" } })
    fireEvent.click(await screen.findByRole("checkbox"))
    fireEvent.click(screen.getByRole("button", { name: "Save" }))
    await waitFor(() => expect(english.saveLine).toHaveBeenCalledWith("case-1", "tr1", "Tomorrow at 8 at the garage"))
    expect(english.makeRule).not.toHaveBeenCalled()
  })

  it("a person who can only view sees no Correct", async () => {
    await cell(tr(), false)
    expect(screen.getByText("Tomorrow at 8 at the workshop")).toBeInTheDocument()
    expect(screen.queryByText("Machine")).toBeNull() // cf-trans B: no badge on the machine's own English
    expect(document.querySelector("[data-sign]")).toBeNull()
    expect(screen.queryByRole("button", { name: "Correct" })).toBeNull()
  })
})

describe("EnglishSwitch", () => {
  it("turning English on or off changes nothing in the header but the switch's own word", async () => {
    const { EnglishSwitch } = await import("./EnglishSwitch")
    const shown = async (mode: string) => {
      english.getEnglishView.mockResolvedValue({ mode, shown: mode !== "off" })
      const { container, unmount } = render(
        <QueryClientProvider client={new QueryClient()}>
          <MemoryRouter>
            <div data-testid="bar">
              <EnglishSwitch caseId="case-1" threadKey="k1" />
            </div>
          </MemoryRouter>
        </QueryClientProvider>,
      )
      await waitFor(() => expect(screen.getByTestId("english-mode")).toHaveValue(mode))
      const parts = Array.from(container.querySelectorAll("[data-testid=bar] > *")).map((e) => e.tagName)
      unmount()
      return parts
    }
    const on = await shown("beside")
    const off = await shown("off")
    expect(on).toEqual(off)
    expect(await shown("only")).toEqual(off)
  })
})

describe("EnglishSwitch for every chat (cf-trans C)", () => {
  it("offers this chat or every chat for the person, and every chat goes to their own choice, not the case's", async () => {
    const { EnglishSwitch } = await import("./EnglishSwitch")
    english.getEnglishView.mockResolvedValue({ mode: "off", shown: false, basis: "case", case: { shown: false, mode: "off", set_by: null, set_at: null }, mine: null })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <EnglishSwitch caseId="case-1" threadKey="k1" />
      </QueryClientProvider>,
    )
    const box = screen.getByTestId("english-mode")
    await waitFor(() => expect(box).toHaveAttribute("data-basis", "case"))
    expect(within(box).getByRole("group", { name: "This chat, for me" })).toBeInTheDocument()
    expect(within(box).getByRole("option", { name: "The case's default (English off)" })).toBeInTheDocument()
    fireEvent.change(box, { target: { value: "all:only" } })
    await waitFor(() => expect(phones.setMyEnglish).toHaveBeenCalledWith("case-1", "only"))
    expect(english.setEnglishMode).not.toHaveBeenCalled()
    fireEvent.change(box, { target: { value: "all:case" } })
    await waitFor(() => expect(phones.setMyEnglish).toHaveBeenLastCalledWith("case-1", null))
    fireEvent.change(box, { target: { value: "beside" } })
    await waitFor(() => expect(english.setEnglishMode).toHaveBeenCalledWith("case-1", "k1", "beside"))
  })

  it("names the columns Original and English translation, with no word about machines", async () => {
    const { EnglishHeading, EnglishFooter } = await import("./EnglishSwitch")
    render(<EnglishHeading mode="beside" />)
    const h = screen.getByTestId("english-heading")
    expect(within(h).getByText("Original")).toBeInTheDocument()
    expect(within(h).getByText("English translation")).toBeInTheDocument()
    expect(h).not.toHaveTextContent(/machine|as written/i)
    english.getTranslationSetting.mockResolvedValue(undefined)
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><EnglishFooter caseId="case-1" /></MemoryRouter></QueryClientProvider>)
    // the one footer line still says, once, that the English is a model's and what the pencil means
    expect(screen.getByTestId("english-footer")).toHaveTextContent("English translations are made by a translation model on this server. A pencil marks English a person corrected")
  })
})

describe("The case's default English (cf-trans C)", () => {
  it("someone who can edit sets what people see until they choose; a viewer cannot", async () => {
    const { TranslationSettingCard } = await import("./TranslationSetting")
    english.getTranslationSetting.mockResolvedValue({ mode: "every", words: "", set_by: null, set_at: null, default: true, untranslated: { messages: 0, chars: 0 }, estimate: { seconds: 0, cost_usd: 0, words: "" }, choices: [] })
    const { unmount } = render(<QueryClientProvider client={new QueryClient()}><TranslationSettingCard caseId="case-1" /></QueryClientProvider>)
    const off = await screen.findByRole("radio", { name: "Off" })
    await waitFor(() => expect(off).toBeChecked())
    fireEvent.click(screen.getByRole("radio", { name: "In place of the original" }))
    await waitFor(() => expect(phones.setCaseEnglishMode).toHaveBeenCalledWith("case-1", "only"))
    unmount()
    render(<QueryClientProvider client={new QueryClient()}><TranslationSettingCard caseId="case-1" canEdit={false} /></QueryClientProvider>)
    expect(await screen.findByTestId("english-default")).toBeDisabled()
  })
})

describe("TranslationsPage", () => {
  const review = {
    counts: { translated: 1410, corrected_by_person: 20, changed_by_rule: 7, checked: 3, unsure: 41, not_scored_yet: 0, words_to_check: 3, languages: ["Spanish"] },
    words: { open: [{ es: "taller", machine_english: "workshop", lines: 9 }], open_total: 1, rules: [{ rule_id: "r1", es: "lana", machine_english: "wool", english: "money", lines: 23, left: 0, by: "Synthetic Person", at: null }] },
    unsure: { total: 41, offset: 0, zone: "America/New_York", items: [{ translation_id: "t9", event_uid: "e9", thread_key: "k1", extraction_id: "x1", original: "Ese jale ya quedó", english: "That pull is done", doubts: [], word: "jale", where: "PH4 · chat with Toño · Thu, Apr 18, 2024, 11:02:00 PM EDT" }] },
    setting: { mode: "every", words: "", set_by: null, set_at: null, default: true, untranslated: { messages: 0, chars: 0 }, estimate: { seconds: 0, cost_usd: 0, words: "" }, choices: [] },
    chats: { total: 1, items: [{ thread_key: "k1", extraction_id: "x1", tag: "PH1", title: "Rafa Q", lines: 88, unsure: 3, unchecked: 60 }] },
  }

  async function page() {
    english.getTranslationReview.mockResolvedValue(review)
    const { default: TranslationsPage } = await import("./TranslationsPage")
    const { Routes, Route } = await import("react-router-dom")
    return render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/cases/case-1/phones/translations"]}>
          <Routes>
            <Route path="/cases/:id/phones/translations" element={<TranslationsPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it("shows the counts, a word rule with Undo, a word to fix once, the unsure lines and the export warning", async () => {
    await page()
    const counts = await screen.findByTestId("translation-counts")
    expect(counts).toHaveTextContent("1,410")
    expect(counts).toHaveTextContent("27corrected by a person, 7 of them by a word rule")
    expect(screen.getByTestId("word-rule")).toHaveTextContent("lana")
    // the word was doubted in 9 lines; the rule would change every line with it (15): that number shows first
    english.previewRule.mockResolvedValueOnce({ source_word: "taller", machine_english: "workshop", english: "garage", lines: 15, left: 2, items: [{ translation_id: "t1", event_uid: "e1", original: "Mañana en el taller", before: "Tomorrow at the workshop", after: "Tomorrow at the garage" }] })
    expect(screen.getByRole("button", { name: "See the lines it changes" })).toBeDisabled()
    fireEvent.change(screen.getByLabelText("Your English for taller"), { target: { value: "garage" } })
    fireEvent.click(screen.getByRole("button", { name: "See the lines it changes" }))
    expect(await screen.findByText("“taller” as “garage” changes 15 lines. 2 lines use the word with other English and stay as they are.")).toBeInTheDocument()
    // each line it changes can be read first, the machine's English struck through beside the new English
    expect(screen.getByTestId("rule-lines")).toHaveTextContent("Mañana en el tallerTomorrow at the workshop Tomorrow at the garage")
    expect(english.makeRule).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: "Change 15 lines" }))
    await waitFor(() => expect(english.makeRule).toHaveBeenCalledWith("case-1", "taller", "workshop", "garage"))
    expect(screen.getByText("Lines the machine was unsure of · 41")).toBeInTheDocument()
    expect(screen.getByTestId("unsure-line")).toHaveTextContent("Machine, unsure of “jale”")
    expect(screen.getByTestId("unchecked-warning")).toHaveTextContent("60 lines in this export are the machine's English, not checked by a person; 3 of them are “machine, unsure”.")
    fireEvent.click(screen.getByRole("button", { name: "Export PDF" }))
    await waitFor(() => expect(phones.createExport).toHaveBeenCalledWith("case-1", { case_id: "case-1", threads: ["k1"] }, { title: "Spanish and English: PH1 chat with Rafa Q", counsel: true, language: "both" }, "pdf"))
    // cf-trans D: English only, from the same chat
    fireEvent.click(screen.getByRole("radio", { name: "English only" }))
    fireEvent.click(screen.getByRole("button", { name: "Export PDF" }))
    await waitFor(() => expect(phones.createExport).toHaveBeenLastCalledWith("case-1", { case_id: "case-1", threads: ["k1"] }, { title: "English translation: PH1 chat with Rafa Q", counsel: true, language: "english" }, "pdf"))
  })
})
