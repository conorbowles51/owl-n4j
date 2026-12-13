import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, describe, expect, it, vi } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"

/** The English panel (lx-transview) with the server stubbed. Synthetic data only. */
const api = vi.hoisted(() => ({
  editTranslation: vi.fn(),
  getTranslations: vi.fn(),
  replaceInThread: vi.fn(),
  markTranslationsReviewed: vi.fn(),
  translateMessage: vi.fn(),
}))
vi.mock("../api", async (orig) => ({ ...(await orig<object>()), ...api }))

import { EnglishCell, EnglishPanelHeader } from "./EnglishPanel"
import type { StreamRow } from "../schemas"

const tr = (id: string, text: string, extra: object = {}) => ({
  id, source_type: "message", source_key: id, state: "done", outcome: "translated", text, segments: [], error: null,
  detected_language: "es", detected_language_name: "Spanish", detected_confidence: 0.9, model: "m", model_id: null,
  model_version: "1", weights_sha256: null, label: "Machine translation (local, m 1)", language_words: null,
  outcome_words: null, provider_words: null, stale: false, stale_words: null, machine_generated: true,
  corrected_text: null, effective_text: text, origin: { state: "machine", words: "Not yet confirmed.", confirmed: false }, ...extra,
})
const row = (id: string, body: string, translation: object | null) =>
  ({ event_uid: id, record_uid: `r-${id}`, kind: "message", body, translation }) as unknown as StreamRow

function mount(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><TooltipProvider>{node}</TooltipProvider></QueryClientProvider>)
}

describe("English panel", () => {
  afterEach(() => vi.clearAllMocks())

  it("saves a line corrected in place on Enter with no dialog, moves to the next line, and keeps the machine translation shown", async () => {
    api.editTranslation.mockResolvedValue({ id: "t1", decision_id: "d1" })
    api.getTranslations.mockResolvedValue({ m1: tr("t1", "See you tomorow", { corrected_text: "See you tomorrow", effective_text: "See you tomorrow", origin: { state: "corrected", words: "Corrected by Synthetic Person", confirmed: true } }) })
    mount(
      <>
        <EnglishCell caseId="c1" row={row("m1", "Hasta mañana", tr("t1", "See you tomorow"))} />
        <EnglishCell caseId="c1" row={row("m2", "Adiós", tr("t2", "Goodbye"))} />
      </>,
    )
    const [first, second] = screen.getAllByRole("textbox", { name: "English translation of this message" })
    first.focus()
    fireEvent.change(first, { target: { value: "See you tomorrow" } })
    fireEvent.keyDown(first, { key: "Enter" })
    expect(document.activeElement).toBe(second)
    await waitFor(() => expect(api.editTranslation).toHaveBeenCalledWith("c1", "t1", "See you tomorrow"))
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(await screen.findByTestId("machine-kept")).toHaveTextContent("Machine's English, kept: See you tomorow")
    // cf-trans B: a corrected line carries a pencil that says who corrected it, and no "Machine" badge anywhere
    const pencil = document.querySelector('[data-sign="pencil"]')
    expect(pencil).toHaveAttribute("aria-label", expect.stringContaining("Corrected by Synthetic Person"))
    expect(screen.queryByText("Machine")).toBeNull()
  })

  it("Escape puts a line back and saves nothing; an unchanged line saves nothing", async () => {
    mount(<EnglishCell caseId="c1" row={row("m1", "Hola", tr("t1", "Hello"))} />)
    const box = screen.getByRole("textbox", { name: "English translation of this message" })
    fireEvent.change(box, { target: { value: "Hi there" } })
    fireEvent.keyDown(box, { key: "Escape" })
    fireEvent.blur(box)
    expect(box).toHaveValue("Hello")
    expect(api.editTranslation).not.toHaveBeenCalled()
  })

  it("the machine's own English carries no badge and no sign (cf-trans B)", () => {
    mount(<EnglishCell caseId="c1" row={row("m1", "Hola", tr("t1", "Hello"))} />)
    expect(screen.queryByText("Machine")).toBeNull()
    expect(document.querySelector("[data-sign]")).toBeNull()
    expect(screen.queryByText(/above/)).toBeNull()
  })

  it("a translation of an earlier text is not editable and says so", () => {
    mount(<EnglishCell caseId="c1" row={row("m1", "Hola", tr("t1", "Hello", { stale: true, stale_words: "Made from an earlier text." }))} />)
    expect(screen.queryByRole("textbox")).toBeNull()
    expect(screen.queryByText("Out of date")).toBeNull()
    expect(screen.getByText(/made before the original's text was corrected, so it may not match/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Translate the corrected text" })).toBeInTheDocument()
  })

  it("a message not translated says why and can be asked again or from a named language", () => {
    mount(<EnglishCell caseId="c1" row={row("m1", "ok ok", tr("t1", "", { outcome: "unsure", outcome_words: "Not recognised with confidence; not translated.", asks_again: true }))} />)
    expect(screen.getByText("Not recognised with confidence; not translated.")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Try translating again" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Translate from a language you choose" })).toBeInTheDocument()
  })

  it("find and replace shows every change first, then replaces in each message and says how many", async () => {
    const preview = { find: "packet", replacement: "package", messages: 2, hits: 3, left_out_out_of_date: 1,
      items: [{ translation_id: "t1", event_uid: "m1", before: "the packet", after: "the package", hits: 1 }, { translation_id: "t2", event_uid: "m2", before: "packet packet", after: "package package", hits: 2 }] }
    api.replaceInThread.mockResolvedValueOnce(preview).mockResolvedValueOnce({ ...preview, saved: 2 })
    mount(<EnglishPanelHeader caseId="c1" threadKey="th" mine="case" onMine={vi.fn()} selection={{ rows: [], all: false }} />)
    expect(screen.queryByRole("textbox", { name: "Find in the English" })).toBeNull() // folded until asked for
    fireEvent.click(screen.getByRole("button", { name: "Find and replace" }))
    fireEvent.change(screen.getByRole("textbox", { name: "Find in the English" }), { target: { value: "packet" } })
    fireEvent.change(screen.getByRole("textbox", { name: "Replace with" }), { target: { value: "package" } })
    fireEvent.click(screen.getByRole("button", { name: "Show the changes" }))
    await waitFor(() => expect(api.replaceInThread).toHaveBeenCalledWith("c1", "th", "packet", "package", false, false, true))
    expect(await screen.findByTestId("replace-preview")).toHaveTextContent('"packet" is in the English of 2 messages (3 times).')
    expect(screen.getByTestId("replace-preview")).toHaveTextContent("1 translation is left out: made from an earlier text of a corrected message.")
    fireEvent.click(screen.getByRole("button", { name: "Replace in 2 messages" }))
    await waitFor(() => expect(api.replaceInThread).toHaveBeenLastCalledWith("c1", "th", "packet", "package", false, true, true))
    expect(await screen.findByTestId("english-note")).toHaveTextContent("Replaced in 2 messages. Each keeps its machine translation.")
  })

  it("finds whole words unless the person unticks it, so part of a longer word is changed only when asked", async () => {
    const none = { find: "aces", replacement: "do", messages: 0, hits: 0, left_out_out_of_date: 0, items: [] }
    api.replaceInThread.mockResolvedValue(none)
    mount(<EnglishPanelHeader caseId="c1" threadKey="th" mine="case" onMine={vi.fn()} selection={{ rows: [], all: false }} />)
    fireEvent.click(screen.getByRole("button", { name: "Find and replace" }))
    expect(screen.getByRole("checkbox", { name: "Whole words only" })).toBeChecked()
    fireEvent.change(screen.getByRole("textbox", { name: "Find in the English" }), { target: { value: "aces" } })
    fireEvent.click(screen.getByRole("button", { name: "Show the changes" }))
    await waitFor(() => expect(api.replaceInThread).toHaveBeenLastCalledWith("c1", "th", "aces", "", false, false, true))
    expect(await screen.findByTestId("replace-preview")).toHaveTextContent('"aces" is not a whole word in this conversation\'s English. Untick Whole words only to find it inside longer words.')
    fireEvent.click(screen.getByRole("checkbox", { name: "Whole words only" }))
    fireEvent.click(screen.getByRole("button", { name: "Show the changes" }))
    await waitFor(() => expect(api.replaceInThread).toHaveBeenLastCalledWith("c1", "th", "aces", "", false, false, false))
    expect(await screen.findByTestId("replace-preview")).toHaveTextContent(`"aces" is not in this conversation's English.`)
  })

  it("marks the English of the ticked stretch reviewed, or of the whole conversation when all is selected", async () => {
    api.markTranslationsReviewed.mockResolvedValue({ asked: 2, marked: 2, left_out: { not_in_case: 0, not_current: 0, out_of_date: 0 } })
    const rows = [row("m1", "Hola", tr("t1", "Hello")), row("m2", "Sí", tr("t2", "Yes")), row("m3", "ok", null)]
    const { rerender } = mount(<EnglishPanelHeader caseId="c1" threadKey="th" mine="case" onMine={vi.fn()} selection={{ rows, all: false }} />)
    fireEvent.click(screen.getByRole("button", { name: "Mark the English of 2 messages reviewed" }))
    await waitFor(() => expect(api.markTranslationsReviewed).toHaveBeenCalledWith("c1", { ids: ["t1", "t2"] }))
    expect(await screen.findByTestId("english-note")).toHaveTextContent("Marked the English of 2 messages reviewed.")
    rerender(<QueryClientProvider client={new QueryClient()}><TooltipProvider><EnglishPanelHeader caseId="c1" threadKey="th" mine="case" onMine={vi.fn()} selection={{ rows: [], all: true }} /></TooltipProvider></QueryClientProvider>)
    fireEvent.click(screen.getByRole("button", { name: "Mark all English here reviewed" }))
    await waitFor(() => expect(api.markTranslationsReviewed).toHaveBeenLastCalledWith("c1", { threadKey: "th" }))
  })

  it("the choice for every conversation is the person's own, and the header no longer explains machine translation", () => {
    const on = vi.fn()
    mount(<EnglishPanelHeader caseId="c1" threadKey="th" mine="case" onMine={on} selection={{ rows: [], all: false }} />)
    fireEvent.change(screen.getByRole("combobox", { name: /English in every conversation, for me/ }), { target: { value: "beside" } })
    expect(on).toHaveBeenCalledWith("beside")
    expect(screen.queryByText(/machine translation unless marked/)).toBeNull()
    expect(screen.queryByRole("button", { name: /reviewed/ })).toBeNull() // shown once messages are ticked
  })

  it("a person who can only view chooses their own English too, and has no editing tools", () => {
    mount(<EnglishPanelHeader caseId="c1" threadKey="th" mine="case" onMine={vi.fn()} selection={{ rows: [], all: true }} canEdit={false} />)
    expect(screen.getByRole("combobox", { name: /English in every conversation, for me/ })).toBeEnabled()
    expect(screen.queryByRole("button")).toBeNull()
  })
})
