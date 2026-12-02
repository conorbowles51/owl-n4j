import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

const api = vi.hoisted(() => ({ mediaObjectUrl: vi.fn() }))
vi.mock("../api", async (orig) => ({ ...(await orig<object>()), ...api }))
import { MediaPlayer } from "./MediaPlayer"

// A voice note the browser cannot play falls back to the copy made on the server; when that fails too, the person
// is told and can save the original, rather than facing a silent player (lx-chatreader C).
describe("MediaPlayer", () => {
  it("plays the server's copy when the original fails, and says so when the copy fails too", async () => {
    api.mediaObjectUrl.mockResolvedValue({ url: "blob:copy", type: "audio/mp4" })
    const { container } = render(<MediaPlayer caseId="c" fileUid="f" original={{ url: "/api/phones/media/f/content?case_id=c", type: "audio/ogg" }} label="Listen to a.opus" />)
    fireEvent.error(container.querySelector("audio")!)
    await waitFor(() => expect(container.querySelector("audio")?.getAttribute("src")).toBe("blob:copy"))
    expect(api.mediaObjectUrl).toHaveBeenCalledWith("c", "f", expect.anything(), "converted")
    expect(screen.getByRole("note")).toHaveTextContent("Playing a converted copy. The original file is unchanged.")
    fireEvent.error(container.querySelector("audio")!)
    expect(await screen.findByRole("alert")).toHaveTextContent("could not play this file or the copy made of it")
    expect(screen.getByRole("link", { name: "Save the original" })).toHaveAttribute("href", "/api/phones/media/f/content?case_id=c")
  })
})
