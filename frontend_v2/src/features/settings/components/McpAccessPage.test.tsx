import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, expect, it, vi } from "vitest"
import type { ApiTokenRecord } from "@/features/auth/auth.types"
import { McpAccessPage } from "./McpAccessPage"

const api = vi.hoisted(() => ({
  listApiTokens: vi.fn(),
  createApiToken: vi.fn(),
  revokeApiToken: vi.fn(),
}))

vi.mock("@/features/auth/api", () => ({ authAPI: api }))

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/settings/mcp"]}>
        <McpAccessPage />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

const sampleActive: ApiTokenRecord = {
  id: "tok-1",
  name: "Antigravity Laptop",
  token_prefix: "loupe_pat_abc12345",
  scopes: "mcp:read",
  state: "active",
  created_at: "2026-12-08T10:00:00Z",
  expires_at: "2027-03-08T10:00:00Z",
  last_used_at: null,
  revoked_at: null,
}

beforeEach(() => {
  vi.clearAllMocks()
  api.listApiTokens.mockResolvedValue([])
})

it("shows the MCP server URL, empty state, and placeholder config before a key is created", async () => {
  renderPage()
  expect((screen.getByLabelText("Loupe MCP server URL") as HTMLInputElement).value).toMatch(/\/api\/mcp$/)
  await screen.findByText(/No access keys yet/)
  expect(screen.getByTestId("mcp-setup-snippet").textContent).toContain("loupe_pat_YOUR_ACCESS_KEY")
})

it("creates an access key, displays the secret once, populates client snippets, and hides it on dismiss", async () => {
  const createdToken = "loupe_pat_secret_once_1234567890"
  api.createApiToken.mockResolvedValueOnce({
    token: createdToken,
    record: sampleActive,
  })
  api.listApiTokens.mockResolvedValueOnce([]).mockResolvedValueOnce([sampleActive])

  renderPage()
  await screen.findByText(/No access keys yet/)

  fireEvent.change(screen.getByLabelText("Key name"), { target: { value: "Antigravity Laptop" } })
  fireEvent.change(screen.getByLabelText("Expires in"), { target: { value: "30" } })
  fireEvent.click(screen.getByRole("button", { name: "Create access key" }))

  expect((await screen.findByTestId("created-mcp-token")).textContent).toBe(createdToken)
  expect(api.createApiToken).toHaveBeenCalledWith("Antigravity Laptop", 30)
  expect(screen.getByTestId("mcp-setup-snippet").textContent).toContain(createdToken)

  // Switch to Claude Code CLI format
  fireEvent.click(screen.getByRole("tab", { name: "Claude Code CLI" }))
  expect(screen.getByTestId("mcp-setup-snippet").textContent).toContain("claude mcp add --transport http loupe")
  expect(screen.getByTestId("mcp-setup-snippet").textContent).toContain(createdToken)

  // Switch to Other MCP client format
  fireEvent.click(screen.getByRole("tab", { name: "Other MCP client" }))
  expect(screen.getByTestId("mcp-setup-snippet").textContent).toContain(`Authorization: Bearer ${createdToken}`)

  // Dismiss hides the secret
  fireEvent.click(screen.getByRole("button", { name: "Done, hide key" }))
  await waitFor(() => expect(screen.queryByTestId("created-mcp-token")).toBeNull())
  expect(screen.getByTestId("mcp-setup-snippet").textContent).not.toContain(createdToken)
})

it("requires confirmation before revoking an active key and refreshes the list", async () => {
  const revokedRecord: ApiTokenRecord = {
    ...sampleActive,
    state: "revoked",
    revoked_at: "2026-12-08T12:00:00Z",
  }
  api.listApiTokens.mockResolvedValueOnce([sampleActive]).mockResolvedValueOnce([revokedRecord])
  api.revokeApiToken.mockResolvedValueOnce({ revoked: true, record: revokedRecord })

  renderPage()
  await screen.findByText("Antigravity Laptop")

  fireEvent.click(screen.getByRole("button", { name: "Revoke" }))
  expect(api.revokeApiToken).not.toHaveBeenCalled()

  fireEvent.click(screen.getByRole("button", { name: "Confirm revoke" }))
  await waitFor(() => expect(api.revokeApiToken).toHaveBeenCalledWith("tok-1"))
  expect((await screen.findByRole("status")).textContent).toContain("Revoked")
  await screen.findByText("Revoked")
})

it("surfaces server errors cleanly in an alert", async () => {
  api.createApiToken.mockRejectedValueOnce(new Error("Two-step sign-in is required first."))
  renderPage()
  await screen.findByText(/No access keys yet/)

  fireEvent.change(screen.getByLabelText("Key name"), { target: { value: "Cursor" } })
  fireEvent.click(screen.getByRole("button", { name: "Create access key" }))

  expect((await screen.findByRole("alert")).textContent).toContain("Two-step sign-in is required first.")
})
