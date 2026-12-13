import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

import type { ThreadFile } from "@/features/phones/api"
import { InlineAttachment } from "@/features/phones/components/InlineAttachment"
import { resetShownPictures } from "@/features/phones/media/shown-pictures"
import { ChatFiles } from "./ChatFiles"

beforeEach(() => resetShownPictures())

// pd-chat C (4 Dec 2026), synthetic files only: a chat's files beside the conversation.
const files = vi.hoisted(() => ({ items: [] as unknown[] }))
vi.mock("@/features/phones/api", async (orig) => ({
  ...(await orig<typeof import("@/features/phones/api")>()),
  getThreadFiles: async () => ({ thread_key: "t", items: files.items, complete: true, messages_shown: files.items.length }),
}))
const blur = vi.hoisted(() => ({ on: true }))
vi.mock("@/features/phones/media/use-media-blur", () => ({ useMediaBlur: () => ({ on: blur.on }) }))
vi.mock("@/features/phones/media/MediaViewer", () => ({
  MediaViewer: ({ fileUid, blurred, onShowInChat, onReveal, onBlur }: { fileUid: string; blurred: boolean; onShowInChat: () => void; onReveal?: () => void; onBlur?: () => void }) => (
    <div data-testid="viewer" data-file={fileUid} data-blurred={String(blurred)}>
      <button type="button" onClick={onShowInChat}>Show it in the chat</button>
      {blurred && <button type="button" onClick={onReveal}>Show</button>}
      {!blurred && onBlur && <button type="button" onClick={onBlur}>Blur again</button>}
    </div>
  ),
}))

const time = { instant: "2024-01-06T03:02:00Z", row: "10:02 PM", full: "Fri 5 Jan 2024, 10:02:00 PM", offset_present: true }
const file = (i: number, over: Partial<ThreadFile> = {}): ThreadFile => ({
  event_uid: `ev${i}`, record_uid: `r${i}`, time, from: null, direction: "incoming", file_uid: `f${i}`, filename: `IMG_${i}.jpg`, category: "Image",
  verification: null, size: 1000, taken: null, ...over,
})

function show(onChoose = vi.fn()) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ChatFiles caseId="c" filter={{ case_id: "c" }} threadKey="t" zone="UTC" chosen={null} onChoose={onChoose} onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return onChoose
}

describe("files in a chat", () => {
  it("keeps pictures blurred until one is opened, and opening it stays in the chat and scrolls to its message", async () => {
    files.items = [file(1), file(2), file(3, { file_uid: null, filename: "PTT-1.opus", category: null, verification: "missing" })]
    const onChoose = show()
    const thumbs = await screen.findAllByRole("button", { name: /^Picture sent/ })
    expect(thumbs).toHaveLength(2)
    for (const t of thumbs) expect(t.querySelector("img")!.className).toContain("blur-md")
    expect(screen.getByTestId("viewer")).toHaveAttribute("data-blurred", "true")
    fireEvent.click(thumbs[1])
    expect(onChoose).toHaveBeenLastCalledWith(expect.objectContaining({ file_uid: "f2" }), false)
    expect(thumbs[1].querySelector("img")!.className).not.toContain("blur-md")
    expect(thumbs[0].querySelector("img")!.className).toContain("blur-md")
    fireEvent.click(within(screen.getByTestId("viewer")).getByRole("button", { name: "Show it in the chat" }))
    expect(onChoose).toHaveBeenLastCalledWith(expect.objectContaining({ event_uid: "ev1" }), true)
    // the voice note the report names but the production does not hold is listed once, under its own tab, plainly
    fireEvent.click(screen.getByRole("tab", { name: /^Audio and voice notes/ }))
    expect(screen.getAllByTestId("file-missing")).toHaveLength(1)
    expect(document.body.textContent).not.toMatch(/cannot be shown here/i)
  })

  it("blurs a shown picture again with one press, and it stays blurred when opened again until Show (the call notes)", async () => {
    blur.on = true
    files.items = [file(1), file(2)]
    show()
    const thumbs = await screen.findAllByRole("button", { name: /^Picture sent/ })
    const viewer = () => screen.getByTestId("viewer")
    fireEvent.click(within(viewer()).getByRole("button", { name: "Show" }))
    expect(viewer()).toHaveAttribute("data-blurred", "false")
    expect(thumbs[0].querySelector("img")!.className).not.toContain("blur-md")
    fireEvent.click(within(viewer()).getByRole("button", { name: "Blur again" }))
    expect(viewer()).toHaveAttribute("data-blurred", "true")
    expect(thumbs[0].querySelector("img")!.className).toContain("blur-md")
    // opening it again is not a Show: the choice holds
    fireEvent.click(thumbs[0])
    expect(viewer()).toHaveAttribute("data-blurred", "true")
    expect(thumbs[0].querySelector("img")!.className).toContain("blur-md")
    fireEvent.click(within(viewer()).getByRole("button", { name: "Show" }))
    expect(viewer()).toHaveAttribute("data-blurred", "false")
  })

  it("shows a voice note only the production's folders hold, from there, with where it came from (cf-phonefix 13 Dec)", async () => {
    files.items = [file(4, { file_uid: null, filename: "PTT-4.opus", category: null, verification: "in_folders", entry: { extraction_id: "e1", relpath: "files/Audio/PTT-4.opus" } })]
    const onChoose = show()
    fireEvent.click(await screen.findByRole("tab", { name: /^Audio and voice notes/ }))
    expect(screen.queryByTestId("file-missing")).toBeNull()
    expect(screen.getByLabelText("Listen to PTT-4.opus")).toHaveAttribute("src", "/api/phones/media-entry/content?case_id=c&extraction_id=e1&relpath=files%2FAudio%2FPTT-4.opus")
    expect(screen.getByText("From the production's folders. The report's list of files does not include it.")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Show its message" }))
    expect(onChoose).toHaveBeenLastCalledWith(expect.objectContaining({ event_uid: "ev4" }), true)
  })

  it("shows pictures unblurred where the person's blur setting is off", async () => {
    blur.on = false
    files.items = [file(1)]
    show()
    const [thumb] = await screen.findAllByRole("button", { name: /^Picture sent/ })
    expect(thumb.querySelector("img")!.className).not.toContain("blur")
    expect(screen.getByTestId("viewer")).toHaveAttribute("data-blurred", "false")
  })
})

describe("a picture in a message", () => {
  it("stays blurred until pressed where the blur setting is on, then opens beside the chat", () => {
    blur.on = true
    const onOpen = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <InlineAttachment caseId="c" attachment={{ file_uid: "f9", filename: "IMG_9.jpg", category: "Image", verification: null, mechanism: "" }} onOpenPicture={onOpen} />
      </QueryClientProvider>,
    )
    const thumb = screen.getByRole("button", { name: "Show the blurred picture IMG_9.jpg" })
    expect(thumb.querySelector("img")!.className).toContain("blur-md")
    fireEvent.click(thumb)
    expect(onOpen).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: "Show the picture IMG_9.jpg beside the chat" }))
    expect(onOpen).toHaveBeenCalledWith("f9")
  })
  it("blurs again with one press, a 44 px target, and stays blurred until pressed again (the call notes)", () => {
    blur.on = true
    render(
      <QueryClientProvider client={new QueryClient()}>
        <InlineAttachment caseId="c" attachment={{ file_uid: "f8", filename: "IMG_8.jpg", category: "Image", verification: null, mechanism: "" }} onOpenPicture={vi.fn()} />
      </QueryClientProvider>,
    )
    expect(screen.queryByRole("button", { name: "Blur IMG_8.jpg again" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Show the blurred picture IMG_8.jpg" }))
    const again = screen.getByRole("button", { name: "Blur IMG_8.jpg again" })
    expect(again.className).toContain("min-h-11")
    fireEvent.click(again)
    const thumb = screen.getByRole("button", { name: "Show the blurred picture IMG_8.jpg" })
    expect(thumb.querySelector("img")!.className).toContain("blur-md")
    expect(screen.queryByRole("button", { name: "Blur IMG_8.jpg again" })).toBeNull()
  })

  it("says why a file is not shown: deleted on the phone, not in the report, or not read by Loupe (the call notes)", () => {
    const att = (kind: "deleted_on_phone" | "not_in_report" | "not_read", label: string, words: string) => ({
      file_uid: kind === "not_in_report" ? "f7" : null, filename: "IMG_7.jpg", category: "Image", verification: "missing", mechanism: "", absence: { kind, label, words } })
    const cases = [
      att("deleted_on_phone", "Deleted on the phone", "The report marks it as deleted, and it holds no copy of the file."),
      att("not_in_report", "Not in the report", "The report refers to this file but does not include a copy of it."),
      att("not_read", "Loupe did not read this file", "The report includes this file, but Loupe did not keep or show it."),
    ]
    for (const a of cases) {
      const { unmount } = render(
        <QueryClientProvider client={new QueryClient()}><InlineAttachment caseId="c" attachment={a} /></QueryClientProvider>,
      )
      const box = screen.getByTestId("attachment-missing")
      expect(box).toHaveAttribute("data-absence", a.absence.kind)
      expect(box).toHaveTextContent(`${a.absence.label}. IMG_7.jpg. ${a.absence.words}`)
      // a listed file the production lacks is not offered as a picture to open
      expect(screen.queryByRole("button", { name: /picture/ })).toBeNull()
      expect(box.textContent).not.toMatch(/extraction|import/i)
      unmount()
    }
  })
})
