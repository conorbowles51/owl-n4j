import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { PartlyReadNotice } from "./PartlyReadNotice"
import sidebarSource from "./EvidenceContextSidebar.tsx?raw"

const NOTE =
  "1 of 3 parts of this file were not fully read for people, places and facts (page 2): the model's answer could not be read. " +
  "The file's text is kept and searchable; processing the file again reads those parts again."

describe("PartlyReadNotice", () => {
  it("says which parts of a processed file were not read, in the file side panel", () => {
    // 23 Nov: one chunk's unreadable answer failed the whole file; now the file is kept and its unread parts named
    expect(sidebarSource).toContain("{!isFailed && <PartlyReadNotice file={file} />}")
    render(<PartlyReadNotice file={{ partly_read: NOTE }} />)
    expect(screen.getByTestId("partly-read").textContent).toBe(NOTE)
  })

  it("shows nothing for a file read whole", () => {
    const { container } = render(<PartlyReadNotice file={{ partly_read: null }} />)
    expect(container.textContent).toBe("")
  })
})
