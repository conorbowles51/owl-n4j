import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

import type { ThreadFile } from "@/features/phones/api"
import { InlineAttachment } from "@/features/phones/components/InlineAttachment"
import { ChatFiles } from "./ChatFiles"

// pd-chat C (4 Dec 2026), synthetic files only: a chat's files beside the conversation.
const files = vi.hoisted(() => ({ items: [] as unknown[] }))
vi.mock("@/features/phones/api", async (orig) => ({
  ...(await orig<typeof import("@/features/phones/api")>()),
  getThreadFiles: async () => ({ thread_key: "t", items: files.items, complete: true, messages_shown: files.items.length }),
}))
const blur = vi.hoisted(() => ({ on: true }))
vi.mock("@/features/phones/media/use-media-blur", () => ({ useMediaBlur: () => ({ on: blur.on }) }))
vi.mock("@/features/phones/media/MediaViewer", () => ({
  MediaViewer: ({ fileUid, blurred, onShowInChat }: { fileUid: string; blurred: boolean; onShowInChat: () => void }) => (
    <div data-testid="viewer" data-file={fileUid} data-blurred={String(blurred)}>
      <button type="button" onClick={onShowInChat}>Show it in the chat</button>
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
})
