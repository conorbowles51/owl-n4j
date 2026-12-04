import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import { InlineAttachment } from "@/features/phones/components/InlineAttachment"

// pd-chat B (4 Dec 2026), synthetic recordings only: a voice note plays in its bubble with what is said beneath.
const derived = vi.hoisted(() => ({ items: [] as unknown[] }))
vi.mock("@/features/phones/api", async (orig) => ({
  ...(await orig<typeof import("@/features/phones/api")>()),
  getDerivedTexts: async () => ({ items: derived.items }),
}))
vi.mock("@/features/phones/media/MediaPlayer", () => ({ MediaPlayer: ({ label }: { label: string }) => <audio aria-label={label} /> }))

const reading = (over: Record<string, unknown> = {}) => ({
  id: "d1", file_uid: "a1", kind: "transcript", state: "done", text: "half now. half on Friday.", model: "m", model_version: "1",
  segments: [{ start: 0, end: 2.5, text: " half now." }, { start: 2.5, end: 5, text: " half on Friday." }], error: null,
  created_at: null, finished_at: null, machine_generated: true, label: null, in_use: true, ...over,
})

function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InlineAttachment caseId="c" attachment={{ file_uid: "a1", filename: "PTT-1.opus", category: "Audio", verification: null, mechanism: "" }} withTranscript />
    </QueryClientProvider>,
  )
}

function play(audio: HTMLMediaElement, at: number, paused = false) {
  Object.defineProperty(audio, "currentTime", { configurable: true, value: at })
  Object.defineProperty(audio, "paused", { configurable: true, value: paused })
  act(() => void audio.dispatchEvent(new Event(paused ? "pause" : "timeupdate")))
}

describe("a voice note in the chat", () => {
  it("marks the line being said while it plays, and Loupe's reading is labelled as such", async () => {
    derived.items = [reading()]
    show()
    const lines = await screen.findByTestId("voice-transcript-lines")
    expect(screen.getByText("Read by Loupe · not checked")).toBeInTheDocument()
    expect(lines.querySelector("[aria-current]")).toBeNull()
    const audio = screen.getByLabelText("Listen to PTT-1.opus") as HTMLMediaElement
    play(audio, 3)
    expect(lines.querySelector("[aria-current]")).toHaveTextContent("half on Friday.")
    play(audio, 1)
    expect(lines.querySelector("[aria-current]")).toHaveTextContent("half now.")
    play(audio, 1, true)
    expect(lines.querySelector("[aria-current]")).toBeNull()
  })

  it("shows a person's correction as the words, with Loupe's reading kept in sight beneath", async () => {
    derived.items = [reading({ corrected_text: "half now, half on Friday the 9th.", corrected_by: "Synthetic Reviewer", effective_text: "half now, half on Friday the 9th." })]
    show()
    expect(await screen.findByText("half now, half on Friday the 9th.")).toBeInTheDocument()
    expect(screen.getByText("corrected by Synthetic Reviewer")).toBeInTheDocument()
    expect(screen.getByTestId("voice-transcript-original")).toHaveTextContent("As Loupe read it: half now. half on Friday.")
  })
})
