import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

const item = (over: Record<string, unknown>) => ({
  file_uid: "f1", extraction_id: "e1", phone_label: "C1", category: "Image", filename: "synthetic-a.jpg", size: 10,
  taken_or_sent: { instant: "2024-01-05T22:06:00Z", full: "x", basis: "message_time" }, verification: "match",
  verification_words: "Intact: matches its stated hash", missing: false, deleted_state: null, is_carved: false, message_count: 1,
  thumbnail_url: null, when: { instant: "2024-01-05T22:06:00Z", basis: "message_time" }, source: "chats", source_words: "Sent or received in a chat",
  ...over,
})
const ITEMS = [
  item({}),
  item({ file_uid: "f2", filename: "IMG_0002.JPG", source: "camera", source_words: "Taken with this phone's camera", message_count: 0, deleted_state: "Deleted", when: { instant: "2024-01-20T10:00:00Z", basis: "file_time" } }),
  item({ file_uid: "f3", filename: "clip.mp4", category: "Video", source: "camera", duration_s: 21, when: { instant: "2024-02-02T10:00:00Z", basis: "file_time" } }),
  item({ file_uid: "f4", filename: "PTT-20240203-WA0001.opus", category: "Audio", source: "chats", duration_s: 42, when: { instant: "2024-02-03T10:00:00Z", basis: "message_time" } }),
  item({ file_uid: "f5", filename: "Screenshot_1.png", source: "screenshot", source_words: "A screenshot", when: { instant: "2024-02-04T10:00:00Z", basis: "file_time" } }),
  item({ file_uid: "f6", filename: "PTT-gone.opus", category: "Audio", missing: true, verification: "missing", source: "other", when: { instant: null, basis: "none" } }),
]
const kindCounts = (key: string, count: number, cats: string) => ({
  key, label: key === "all" ? "All" : key[0].toUpperCase() + key.slice(1), categories: cats.split(","), count, link: "", list: { screen: "media" },
  deleted: { count: 1, link: "", list: { screen: "media" } },
  sources: [
    { key: "camera", label: "Taken with the camera", count: 2, link: "", list: { screen: "media" }, deleted: { count: 1, link: "", list: { screen: "media" } } },
    { key: "chats", label: "Sent or received in chats", count: 2, link: "", list: { screen: "media" }, deleted: { count: 0, link: "", list: { screen: "media" } } },
    { key: "web", label: "Saved from the web", count: 0, link: "", list: { screen: "media" }, deleted: { count: 0, link: "", list: { screen: "media" } } },
  ],
})
const FACTS = { extraction_id: "e1", state: "ingested", tiles: [], media: { kinds: [kindCounts("all", 4138, "Image,Video,Audio"), kindCounts("pictures", 3940, "Image"), kindCounts("video", 112, "Video"), kindCounts("audio", 86, "Audio")] } }

const api = vi.hoisted(() => ({
  getMediaIndex: vi.fn(),
  getMediaWindow: vi.fn(),
  getMediaDetail: vi.fn(),
  mediaObjectUrl: vi.fn().mockRejectedValue(new Error("not in a browser")),
  getDerivedTexts: vi.fn().mockResolvedValue({ file_uid: "f1", items: [] }),
  requestDerivedText: vi.fn().mockResolvedValue({ id: "d1", state: "queued" }),
  correctDerivedText: vi.fn().mockResolvedValue({ id: "d1", decision_id: "x" }),
  confirmDerivedText: vi.fn().mockResolvedValue({ id: "d1", decision_id: "y" }),
  describeDeriveBatch: vi.fn().mockResolvedValue({ kind: "transcript", in_scope: 0, eligible: 0, noun: "voice notes and videos", left_out: { already_read: 0, not_in_production: 0, empty_placeholder: 0 } }),
  getDeriveBatches: vi.fn().mockResolvedValue({ case_id: "c", items: [] }),
  acceptDerivedText: vi.fn().mockResolvedValue({ id: "a1", read_by: "Read by Whisper base 20250625, accepted by Synthetic Reviewer" }),
  getTranslations: vi.fn().mockResolvedValue({}),
  translateDerivedText: vi.fn(),
  getSettings: vi.fn().mockResolvedValue({ case_id: "c", time_zone: null, effective: { name: "UTC", basis: "default", note: null }, updated_at: null, updated_by: null, media_blur: { default_on: false, basis: "not_criminal", words: "Off by default: this is not a criminal case.", set: null } }),
  describeImageIndex: vi.fn().mockResolvedValue({ images: 0, eligible: 0, indexed: 0, indexed_contents: 0, waiting: 0, left_out: { not_in_population: 0, not_in_production: 0, empty_placeholder: 0, could_not_open: 0, could_not_open_by_reason: {} }, uncategorised_files: 0, model_installed: true, model_words: null, model: "siglip2-base-patch16-224", model_id: "m", revision_short: "75de2d5", population_words: "" }),
  getImageIndexJobs: vi.fn().mockResolvedValue({ case_id: "c", items: [] }),
  checkMediaDownload: vi.fn(),
  requestOriginals: vi.fn(),
  getOriginals: vi.fn().mockResolvedValue({ items: [] }),
}))
vi.mock("../api", async (orig) => ({ ...(await orig<object>()), ...api }))
vi.mock("../common", async (orig) => ({
  ...(await orig<object>()),
  PhonePageHeader: ({ page }: { page?: string }) => <div data-testid="header">{page}</div>,
  useViewZone: () => ({ zone: "UTC", caseZone: "UTC", own: null }),
  phoneFactsQuery: (c: string, e: string, s: string) => ({ queryKey: ["phone-facts", c, e, s], queryFn: async () => FACTS }),
}))
vi.mock("@/features/pattern/components/CollectBar", () => ({ CollectBar: ({ links }: { links: { target_type: string; target_id: string }[] }) => <div data-testid="add-to">{links.map((l) => `${l.target_type}:${l.target_id}`).join(",")}</div> }))
vi.mock("../collect-targets", () => ({ useCollectTargets: () => ({ targets: [{ kind: "dossier", id: "p1", label: "Synthetic Person" }, { kind: "note", id: "n1", label: "A note" }], note: null, loading: false, error: null }) }))
import MediaPage, { DerivedTexts } from "./MediaPage"
import { badgesOf, gridRows, kindOf, whereFromWords } from "./media-words"
import { memberFromElement } from "@/features/corroborate/item-target"

const DETAIL = {
  file_uid: "f1", extraction_id: "e1", category: "Image", local_path: "files\\Image\\synthetic-a.jpg", filename: "synthetic-a.jpg", size: 1_200_000,
  hashes: { sha256: "ab" }, verification: "match", verification_words: "Intact: matches its stated hash", missing: false, missing_words: null,
  deleted_state: null, is_carved: false, message_count: 1, device_path: "/private/var/mobile/Library/SMS/Attachments/a/synthetic-a.jpg",
  source: "chats", source_words: "Sent or received in a chat", made_at: null,
  taken: { text: "2024:01:05 21:52:07", words: "Fri, Jan 5, 2024, 9:52 PM", basis_words: "by the phone's clock, from the file's own data" },
  position: { latitude: 38.9, longitude: -76.9, words: "38.90000, -76.90000, from the file's own data" },
  messages: [{ record_uid: "a1", message_record_uid: "m1", kind: "message", instant: "2024-01-05T22:06:00Z", mechanism: "attachment_extracted_path", mechanism_words: "the attachment's extracted path", app: "WhatsApp", direction: "outgoing", from: ["Synthetic Priya"], to: ["Synthetic Nell"] }],
}

// the grid is a virtual list: it renders the rows that fit its measured size, which the test DOM leaves at 0
const sized = { offsetHeight: 800, offsetWidth: 1100, clientHeight: 800, clientWidth: 1100 }
const saved: Record<string, PropertyDescriptor | undefined> = {}
beforeAll(() => {
  for (const [k, v] of Object.entries(sized)) {
    saved[k] = Object.getOwnPropertyDescriptor(HTMLElement.prototype, k)
    Object.defineProperty(HTMLElement.prototype, k, { configurable: true, get: () => v })
  }
})
afterAll(() => {
  for (const [k, d] of Object.entries(saved)) {
    if (d) Object.defineProperty(HTMLElement.prototype, k, d)
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[k]
  }
})

beforeEach(() => {
  api.getMediaIndex.mockResolvedValue({ total: 6, no_time_count: 1, missing: 1, by_category: {}, verification: {}, months: [{ month: "2024-01", label: "January 2024", count: 812 }, { month: "2024-02", label: "February 2024", count: 760 }], no_when: 1 })
  api.getMediaWindow.mockResolvedValue({ offset: 0, limit: 200, items: ITEMS })
  api.getMediaDetail.mockResolvedValue(DETAIL)
})

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname}{l.search}</p>
}
const page = (entry = "/cases/c/phones/e1/records/media") => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/cases/:id/phones/:extraction/records/media" element={<><MediaPage /><Where /></>} />
        <Route path="/cases/:id/phones/:extraction/records/conversations" element={<Where />} />
      </Routes>
    </MemoryRouter>
  </QueryClientProvider>,
)
const grid = () => screen.findByRole("region", { name: "Pictures, video and audio, newest month last" })

describe("Pictures, video and audio (pd-media)", () => {
  it("has one line of controls: kind tabs with the phone's counts, where from, deleted only and one search", async () => {
    page()
    const line = screen.getByRole("group", { name: "Choose what to show" })
    expect(await within(line).findByRole("radio", { name: "All 4,138" })).toHaveAttribute("aria-checked", "true")
    expect(within(line).getByRole("radio", { name: "Pictures 3,940" })).toBeInTheDocument()
    expect(within(line).getByRole("radio", { name: "Video 112" })).toBeInTheDocument()
    expect(within(line).getByRole("radio", { name: "Audio 86" })).toBeInTheDocument()
    const from = within(line).getByLabelText("Where from") as HTMLSelectElement
    expect([...from.options].map((o) => o.text)).toEqual(["From anywhere", "Taken with the camera (2)", "Sent or received in chats (2)"])
    expect(within(line).getByLabelText("Deleted, recovered only (1)")).toBeInTheDocument()
    expect(within(line).getByRole("searchbox", { name: "Find words seen in pictures or said in audio" })).toBeInTheDocument()
    // nothing else sits between the line and the first picture
    expect(screen.queryByRole("group", { name: "Also narrowed by" })).toBeNull()
    expect(screen.queryByText(/Phones|Category|State|Thumbnails|Blur pictures/)).toBeNull()
  })

  it("each control narrows the list on the server and lives in the address", async () => {
    page()
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenCalledWith({ case_id: "c", phones: ["e1"], categories: ["Image", "Video", "Audio"] }, 0, 200))
    fireEvent.click(await screen.findByRole("radio", { name: "Pictures 3,940" }))
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenLastCalledWith({ case_id: "c", phones: ["e1"], categories: ["Image"] }, 0, 200))
    fireEvent.change(screen.getByLabelText("Where from"), { target: { value: "camera" } })
    expect(api.getMediaWindow).not.toHaveBeenCalledWith(expect.objectContaining({ from_instant: expect.anything() }), 0, 200)
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenLastCalledWith({ case_id: "c", phones: ["e1"], categories: ["Image"], sources: ["camera"] }, 0, 200))
    fireEvent.click(screen.getByLabelText(/Deleted, recovered only/))
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenLastCalledWith({ case_id: "c", phones: ["e1"], categories: ["Image"], sources: ["camera"], deleted: true }, 0, 200))
    const box = screen.getByRole("searchbox", { name: "Find words seen in pictures or said in audio" })
    fireEvent.change(box, { target: { value: "cash only" } })
    fireEvent.submit(box.closest("form")!)
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenLastCalledWith({ case_id: "c", phones: ["e1"], categories: ["Image"], sources: ["camera"], deleted: true, words: "cash only" }, 0, 200))
    expect(screen.getByTestId("where").textContent).toBe("/cases/c/phones/e1/records/media?category=Image&source=camera&deleted=only&q=cash+only")
    expect(api.getMediaIndex).toHaveBeenLastCalledWith(expect.objectContaining({ words: "cash only", months: true }))
  })

  it("opens what a phone count links to: several categories and not-in-a-chat show as chips that can be removed", async () => {
    page("/cases/c/phones/e1/records/media?category=Image,Video&linked=0")
    const chips = await screen.findByRole("group", { name: "Also narrowed by" })
    expect(within(chips).getByText("Only pictures and video")).toBeInTheDocument()
    expect(within(chips).getByText("Not sent or received in a chat")).toBeInTheDocument()
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenCalledWith({ case_id: "c", phones: ["e1"], categories: ["Image", "Video"], linked_to_message: false }, 0, 200))
    fireEvent.click(within(chips).getByRole("button", { name: "Remove: Not sent or received in a chat" }))
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenLastCalledWith({ case_id: "c", phones: ["e1"], categories: ["Image", "Video"] }, 0, 200))
  })

  it("a chat's attachments link keeps its chat as a chip and asks for that chat's files", async () => {
    page(`/cases/c/phones/e1/records/media?${new URLSearchParams({ thread: "t1", thread_title: "Synthetic thread" })}`)
    expect(await screen.findByText('Files in the chat "Synthetic thread"')).toBeInTheDocument()
    await waitFor(() => expect(api.getMediaWindow).toHaveBeenCalledWith(expect.objectContaining({ thread_key: "t1" }), 0, 200))
  })

  it("groups by month with the server's month counts and shows badges for video, voice note, deleted, screenshot and a missing file", async () => {
    page()
    const g = await grid()
    expect(await within(g).findByRole("heading", { name: "January 2024" })).toBeInTheDocument()
    expect(within(g).getByText("812")).toBeInTheDocument()
    expect(within(g).getByRole("heading", { name: "February 2024" })).toBeInTheDocument()
    expect(within(g).getByRole("heading", { name: "No time recorded" })).toBeInTheDocument()
    expect(within(g).getByText("Video 0:21")).toBeInTheDocument()
    expect(within(g).getByText("Voice note 0:42")).toBeInTheDocument()
    expect(within(g).getByText("Deleted")).toBeInTheDocument()
    expect(within(g).getByText("Screenshot")).toBeInTheDocument()
    // the missing voice note shows once, as missing, never as a broken picture
    expect(within(g).getAllByText("File missing")).toHaveLength(1)
    expect(within(g).getAllByText("Not in the report")).toHaveLength(1)
    expect(within(g).getByRole("button", { name: /^Picture IMG_0002\.JPG\. Taken with this phone's camera, saved on the phone 2024-01-20$/ })).toBeInTheDocument()
  })

  it("each tile names its file for Corroborate (lx-corrorest D)", async () => {
    page()
    const g = await grid()
    expect(memberFromElement(await within(g).findByRole("button", { name: /^Picture synthetic-a\.jpg/ }))).toEqual({ type: "media_file", id: "f1", label: "synthetic-a.jpg" })
  })

  it("a visible picture asks for the server's small preview; video and audio tiles fetch nothing", async () => {
    api.mediaObjectUrl.mockClear()
    page()
    await within(await grid()).findByText("Video 0:21")
    await waitFor(() => expect(api.mediaObjectUrl).toHaveBeenCalledWith("c", "f1", expect.anything(), "thumbnail"))
    const asked = api.mediaObjectUrl.mock.calls.map((c) => c[1])
    expect(asked).not.toContain("f3")
    expect(asked).not.toContain("f4")
    expect(asked).not.toContain("f6")
  })

  it("the chosen file shows where it came from, when and where it was taken, its record, and Show it in the chat lands on the message", async () => {
    page()
    fireEvent.click(await within(await grid()).findByRole("button", { name: /^Picture synthetic-a\.jpg/ }))
    const panel = await screen.findByRole("complementary", { name: "Chosen file" })
    expect(await within(panel).findByText("Sent by Synthetic Priya to Synthetic Nell on WhatsApp, Fri, Jan 5, 2024, 10:06 PM")).toBeInTheDocument()
    expect(within(panel).getByText("Fri, Jan 5, 2024, 9:52 PM, by the phone's clock, from the file's own data")).toBeInTheDocument()
    expect(within(panel).getByText("38.90000, -76.90000, from the file's own data")).toBeInTheDocument()
    expect(within(panel).getByText("/private/var/mobile/Library/SMS/Attachments/a/synthetic-a.jpg")).toBeInTheDocument()
    expect(within(panel).getByRole("button", { name: "Download" })).toBeInTheDocument()
    expect(within(panel).getByTestId("add-to")).toHaveTextContent("phone_file:f1")
    fireEvent.click(within(panel).getByRole("link", { name: "Show it in the chat" }))
    expect(await screen.findByTestId("where")).toHaveTextContent("/cases/c/phones/e1/records/conversations?record=m1")
  })

  it("a file the report names but does not hold says so in the panel and offers no download", async () => {
    api.getMediaDetail.mockResolvedValue({ ...DETAIL, file_uid: "f6", missing: true, missing_words: "The report refers to a file that is not in the production.", messages: [] })
    page("/cases/c/phones/e1/records/media?file=f6")
    const panel = await screen.findByRole("complementary", { name: "Chosen file" })
    expect(await within(panel).findByText("The report refers to a file that is not in the production.")).toBeInTheDocument()
    expect(within(panel).queryByRole("button", { name: "Download" })).toBeNull()
    expect(within(panel).queryByRole("link", { name: "Show it in the chat" })).toBeNull()
  })

  it("words read from the picture wear Read by Loupe until a person confirms them; a correction keeps Loupe's reading visible", async () => {
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f1", items: [
      { id: "d1", file_uid: "f1", kind: "ocr", state: "done", text: "CASH ONIY", corrected_text: "CASH ONLY", corrected_by: "Synthetic Reviewer", effective_text: "CASH ONLY", origin: { state: "corrected", words: "Corrected by Synthetic Reviewer", confirmed: true }, segments: [], label: "x", machine_generated: true },
    ] })
    page("/cases/c/phones/e1/records/media?file=f1")
    const panel = await screen.findByRole("complementary", { name: "Chosen file" })
    const words = await within(panel).findByText("Words in the picture")
    const box = words.closest("div.rounded-lg") as HTMLElement
    expect(within(box).getAllByText("CASH ONLY").length).toBeGreaterThan(0)
    expect(within(box).getByText("As Loupe read it:")).toBeInTheDocument() // the machine's reading stays visible
    expect(within(box).getAllByText("Corrected by Synthetic Reviewer").length).toBeGreaterThan(0)
    expect(within(box).queryByText("Read by Loupe · not checked")).toBeNull()
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f1", items: [] })
  })

  it("a reading that found no words says so, never an empty line", async () => {
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f1", items: [
      { id: "d2", file_uid: "f1", kind: "ocr", state: "done", text: "", effective_text: "", origin: { state: "machine", words: null, confirmed: false }, segments: [], label: "x", machine_generated: true },
    ] })
    page("/cases/c/phones/e1/records/media?file=f1")
    const panel = await screen.findByRole("complementary", { name: "Chosen file" })
    const words = await within(panel).findByText("Words in the picture")
    expect(within(words.closest("div.rounded-lg") as HTMLElement).getByText("No words were found in it.")).toBeInTheDocument()
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f1", items: [] })
  })

  it("moves to the next and previous file with the buttons and the arrow keys", async () => {
    page("/cases/c/phones/e1/records/media?file=f1")
    const panel = await screen.findByRole("complementary", { name: "Chosen file" })
    await within(await grid()).findByText("Video 0:21")
    expect(within(panel).getByRole("button", { name: "Previous" })).toBeDisabled()
    fireEvent.click(within(panel).getByRole("button", { name: "Next" }))
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("file=f2"))
    fireEvent.keyDown(window, { key: "ArrowLeft" })
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("file=f1"))
  })

  it("More holds blur, the zip download and reading every file, each saying how much first", async () => {
    api.checkMediaDownload.mockResolvedValue({ count: 6, held: 5, not_in_production: 1, bytes: 2_500_000, refusal: null })
    api.requestOriginals.mockResolvedValue({ bundle_id: "b1", files_total: 6, state: "queued" })
    page()
    await within(await grid()).findByText("Video 0:21")
    fireEvent.click(screen.getByRole("button", { name: "More" }))
    const more = screen.getByRole("dialog", { name: "More for these files" })
    expect(within(more).getByLabelText("Blur pictures until opened")).not.toBeChecked()
    // at phone width the panel keeps to the screen (under the button it ran off a 390 px screen's left edge)
    expect(more).toHaveClass("fixed", "inset-x-4", "md:absolute", "md:right-0")
    fireEvent.click(within(more).getByRole("button", { name: "See the size of 6 files" }))
    expect(await within(more).findByText(/^6 files, .*as a zip with a list of every file's hashes\. 1 the report names are not in it; the list says so\.$/)).toBeInTheDocument()
    fireEvent.click(within(more).getByRole("button", { name: "Make the zip" }))
    await waitFor(() => expect(api.requestOriginals).toHaveBeenCalledWith(expect.objectContaining({ categories: ["Image", "Video", "Audio"] }), [], "Pictures, video and audio shown"))
    expect(await within(more).findByText(/^Making the zip of 6 files\./)).toBeInTheDocument()
  })
})

describe("Media helpers (pd-media)", () => {
  it("knows a kind tab from a link's categories, and none for another set", () => {
    expect(kindOf([])).toBe("all")
    expect(kindOf(["Audio", "Image", "Video"])).toBe("all")
    expect(kindOf(["Image"])).toBe("pictures")
    expect(kindOf(["Image", "Video"])).toBeNull()
    expect(kindOf(["Document"])).toBeNull()
  })

  it("badges say video and voice note lengths only when known", () => {
    expect(badgesOf(item({ category: "Video" }) as never)).toEqual(["Video"])
    expect(badgesOf(item({ category: "Audio", filename: "a.mp3" }) as never)).toEqual(["Audio"])
    expect(badgesOf(item({ category: "Audio", filename: "PTT-1.opus", duration_s: 62 }) as never)).toEqual(["Voice note 1:02"])
  })

  it("rows put a month heading before its files and the files with no time last", () => {
    const rows = gridRows(ITEMS as never, 2, "UTC", new Map([["2024-01", 812]]), 1)
    expect(rows.map((r) => r.kind === "month" ? `${r.title} ${r.count}` : (r as { items: { file_uid: string }[] }).items.map((i) => i.file_uid).join("+")))
      .toEqual(["January 2024 812", "f1+f2", "February 2024 null", "f3+f4", "f5", "No time recorded 1", "f6"])
  })

  it("says who sent a file to whom on which app, or where it came from when no message carried it", () => {
    expect(whereFromWords(DETAIL as never, "UTC")).toBe("Sent by Synthetic Priya to Synthetic Nell on WhatsApp, Fri, Jan 5, 2024, 10:06 PM")
    expect(whereFromWords({ ...DETAIL, messages: [], message_count: 0, source_words: "Taken with this phone's camera" } as never, "UTC")).toBe("Taken with this phone's camera")
    expect(whereFromWords({ ...DETAIL, message_count: 3 } as never, "UTC")).toMatch(/\. Also in 2 more messages$/)
  })
})

describe("Readings of a file (03 8.3, 05 17.4 and 17.5, 07 4.6)", () => {
  it("offers both readings for a file the report left uncategorised, and says its contents decide (05 17.4)", async () => {
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f9", items: [] })
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DerivedTexts caseId="c" fileUid="f9" category="Uncategorized" />
      </QueryClientProvider>,
    )
    expect(await screen.findByText("The report does not say what kind of file this is; its contents decide which reading works.")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Transcribe this audio" }))
    expect(api.requestDerivedText).toHaveBeenCalledWith("c", "f9", "transcript")
    expect(screen.getByRole("button", { name: "Read text in this image" })).toBeInTheDocument()
  })

  it("corrects machine text with a reason, keeps the machine original shown, and confirms it (07 4.6, M-6)", async () => {
    const base = { id: "d1", file_uid: "f9", kind: "transcript" as const, state: "done" as const, text: "SYNTHETIC MACHINE WORDS", model: "Whisper", model_version: "base 20250625", segments: [], error: null, created_at: null, finished_at: null, machine_generated: true as const, label: "Machine-generated by Whisper base 20250625 on Tuesday, November 3, 2026. The original is above." }
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f9", items: [{ ...base, effective_text: base.text, origin: { state: "machine", confirmed: false, words: "Machine-generated by Whisper base 20250625 on Tuesday, November 3, 2026, not yet confirmed" } }] })
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DerivedTexts caseId="c" fileUid="f9" category="Audio" />
      </QueryClientProvider>,
    )
    expect(await screen.findByText(/not yet confirmed$/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "I checked it against the audio: confirm" }))
    await waitFor(() => expect(api.confirmDerivedText).toHaveBeenCalledWith("c", "d1"))
    fireEvent.click(screen.getByRole("button", { name: "Correct this text" }))
    const save = screen.getByRole("button", { name: "Save correction" })
    fireEvent.change(screen.getByRole("textbox", { name: "Corrected text" }), { target: { value: "SYNTHETIC PERSON WORDS" } })
    expect(save).toBeDisabled() // a correction needs a reason
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f9", items: [{ ...base, corrected_text: "SYNTHETIC PERSON WORDS", effective_text: "SYNTHETIC PERSON WORDS", origin: { state: "corrected", confirmed: true, words: "Corrected by Synthetic Reviewer on Tuesday, November 3, 2026: heard it" } }] })
    fireEvent.change(screen.getByRole("textbox", { name: "Reason, in your own words" }), { target: { value: "heard it" } })
    fireEvent.click(save)
    await waitFor(() => expect(api.correctDerivedText).toHaveBeenCalledWith("c", "d1", "SYNTHETIC PERSON WORDS", "heard it"))
    expect(await screen.findByText("Corrected by Synthetic Reviewer on Tuesday, November 3, 2026: heard it")).toBeInTheDocument()
    expect(screen.getByText("SYNTHETIC PERSON WORDS")).toBeInTheDocument()
    expect(screen.getByText("SYNTHETIC MACHINE WORDS")).toBeInTheDocument() // the machine original stays shown
    expect(screen.getByText("Machine original, kept as it was read")).toBeInTheDocument()
  })

  it("uses an unconfirmed transcript in a dossier assessment only after it is confirmed or kept marked, as AI-assisted (CO-18, M-7)", async () => {
    api.mediaObjectUrl.mockResolvedValue({ url: "blob:synthetic", type: "audio/ogg" })
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f9", items: [{ id: "d1", file_uid: "f9", kind: "transcript", state: "done", text: "SYNTHETIC MACHINE WORDS", model: "Whisper", model_version: "base 20250625", segments: [], error: null, created_at: null, finished_at: null, machine_generated: true, label: "Machine-generated by Whisper base 20250625.", effective_text: "SYNTHETIC MACHINE WORDS", origin: { state: "machine", confirmed: false, words: "Machine-generated by Whisper base 20250625 on Tuesday, November 3, 2026, not yet confirmed" } }] })
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DerivedTexts caseId="c" fileUid="f9" category="Audio" filename="synthetic-note.ogg" />
      </QueryClientProvider>,
    )
    fireEvent.click(await screen.findByRole("button", { name: "Use in a dossier assessment" }))
    expect(screen.getByText("This transcript is machine-generated. Listen and confirm, or keep it marked.")).toBeInTheDocument()
    expect(await screen.findByLabelText("Listen to synthetic-note.ogg")).toHaveAttribute("src", "blob:synthetic")
    expect(within(screen.getByRole("combobox", { name: "Dossier" })).queryByRole("option", { name: "A note" })).toBeNull()
    fireEvent.change(screen.getByRole("combobox", { name: "Dossier" }), { target: { value: "p1" } })
    const add = screen.getByRole("button", { name: "Add to the assessment" })
    expect(add).toBeDisabled() // the prompt needs an answer first
    fireEvent.click(screen.getByRole("button", { name: "Keep it marked" }))
    expect(add).toBeEnabled()
    fireEvent.click(add)
    await waitFor(() => expect(api.acceptDerivedText).toHaveBeenCalledWith("c", "d1", "p1", "Statement"))
    expect(await screen.findByText("Added to the dossier: Read by Whisper base 20250625, accepted by Synthetic Reviewer")).toBeInTheDocument()
  })


  it("translates a transcript on the server and shows the translation under it, segment by segment, labelled (05 17.5)", async () => {
    const seg = [{ start: 0, end: 2.5, text: "SINTETICO PALABRAS UNO" }]
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f9", items: [{ id: "d7", file_uid: "f9", kind: "transcript", state: "done", text: "SINTETICO PALABRAS UNO", model: "Whisper", model_version: "base 20250625", segments: seg, error: null, created_at: null, finished_at: null, machine_generated: true, label: "Machine-generated by Whisper base 20250625.", effective_text: "SINTETICO PALABRAS UNO", origin: { state: "machine", confirmed: false, words: "Machine-generated, not yet confirmed" } }] })
    api.getTranslations.mockResolvedValue({})
    api.translateDerivedText.mockResolvedValue({ id: "t1", source_type: "derived_text", source_key: "d7", state: "done", outcome: "translated", text: "SYNTHETIC WORDS ONE", segments: [{ start: 65, end: 67, source: "SINTETICO PALABRAS UNO", text: "SYNTHETIC WORDS ONE" }], error: null, detected_language: "es", detected_language_name: "Spanish", detected_confidence: 0.9, model: "opus-mt-es-en", model_id: "Helsinki-NLP/opus-mt-es-en@c96e2c5", model_version: "c96e2c5, transformers 5.3.0", weights_sha256: "a".repeat(64), label: "Machine translation (local, opus-mt-es-en c96e2c5, transformers 5.3.0), not checked by a person. The original is above.", language_words: "Language identified by lingua 2.1.1 as Spanish (confidence 90%).", outcome_words: null, provider_words: "Made on this server. Nothing was sent to any outside service.", stale: false, stale_words: null, machine_generated: true })
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DerivedTexts caseId="c" fileUid="f9" category="Audio" />
      </QueryClientProvider>,
    )
    fireEvent.click(await screen.findByRole("button", { name: "Translate this transcript" }))
    await waitFor(() => expect(api.translateDerivedText).toHaveBeenCalledWith("c", "d7"))
    const translated = await screen.findByText("SYNTHETIC WORDS ONE")
    expect(translated.closest("li")?.textContent).toBe("1:05 SYNTHETIC WORDS ONE")
    expect(screen.getByText(/^Machine translation \(local, opus-mt-es-en c96e2c5, transformers 5\.3\.0\), not checked by a person\./)).toBeInTheDocument()
    expect(screen.getByText("Machine translation from Spanish")).toBeInTheDocument()
    // the original is shown first, the translation under it
    const original = screen.getByText("SINTETICO PALABRAS UNO")
    expect(original.compareDocumentPosition(translated) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Translate this transcript" })).not.toBeInTheDocument()
  })

  it("after a person corrects a translated transcript, its translation shows as made from an earlier text (05 17.5)", async () => {
    const item = { id: "d8", file_uid: "f9", kind: "transcript", state: "done", text: "SINTETICO DOS", model: "Whisper", model_version: "base 20250625", segments: [], error: null, created_at: null, finished_at: null, machine_generated: true, label: "Machine-generated by Whisper base 20250625.", effective_text: "SINTETICO DOS", origin: { state: "machine", confirmed: false, words: "Machine-generated, not yet confirmed" } }
    const done = { id: "t2", source_type: "derived_text", source_key: "d8", state: "done", outcome: "translated", text: "SYNTHETIC TWO", segments: [], error: null, detected_language: "es", detected_language_name: "Spanish", detected_confidence: 0.9, model: "opus-mt-es-en", model_id: null, model_version: "c96e2c5, transformers 5.3.0", weights_sha256: null, label: "Machine translation (local, opus-mt-es-en c96e2c5, transformers 5.3.0), not checked by a person. The original is above.", language_words: null, outcome_words: null, provider_words: null, stale: false, stale_words: null, machine_generated: true }
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f9", items: [item] })
    api.getTranslations.mockResolvedValue({ d8: done })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <DerivedTexts caseId="c" fileUid="f9" category="Audio" />
      </QueryClientProvider>,
    )
    expect(await screen.findByText("SYNTHETIC TWO")).toBeInTheDocument()
    // the person's correction is saved; the panel reads the machine texts again
    api.getDerivedTexts.mockResolvedValue({ file_uid: "f9", items: [{ ...item, corrected_text: "SINTETICO TRES", effective_text: "SINTETICO TRES", origin: { state: "corrected", confirmed: true, words: "Corrected by Synthetic Reviewer" } }] })
    api.getTranslations.mockResolvedValue({ d8: { ...done, stale: true, stale_words: "Made from an earlier text: the original has been corrected since." } })
    await client.invalidateQueries({ queryKey: ["phone-media-derived", "c", "f9"] })
    expect(await screen.findByText("Made from an earlier text: the original has been corrected since.")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Translate the corrected transcript" })).toBeInTheDocument()
  })
})
