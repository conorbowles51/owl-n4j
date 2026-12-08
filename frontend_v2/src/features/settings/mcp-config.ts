import { copyInGesture } from "@/lib/copy-text"

export type McpClientFormat = "json" | "claude-code" | "headers"

export interface ExpiryOption {
  value: string
  label: string
  days: number | null
}

export const EXPIRY_OPTIONS: readonly ExpiryOption[] = [
  { value: "30", label: "30 days", days: 30 },
  { value: "90", label: "90 days (recommended)", days: 90 },
  { value: "365", label: "1 year", days: 365 },
  { value: "never", label: "No expiry", days: null },
]

export const PLACEHOLDER_TOKEN = "loupe_pat_YOUR_ACCESS_KEY"

export function getMcpEndpointUrl(origin?: string): string {
  const base = (origin ?? (typeof window !== "undefined" ? window.location.origin : "")).replace(/\/+$/, "")
  return base ? `${base}/api/mcp` : "/api/mcp"
}

export function buildMcpJsonConfig(url: string, token: string): string {
  return JSON.stringify(
    {
      mcpServers: {
        loupe: {
          url,
          headers: {
            Authorization: `Bearer ${token}`,
          },
        },
      },
    },
    null,
    2
  )
}

export function buildClaudeCodeCommand(url: string, token: string): string {
  return `claude mcp add --transport http loupe "${url}" --header "Authorization: Bearer ${token}"`
}

export function buildHeaderSnippet(url: string, token: string): string {
  return `URL: ${url}\nHeader: Authorization: Bearer ${token}`
}

export function buildSnippet(format: McpClientFormat, url: string, token: string): string {
  if (format === "claude-code") return buildClaudeCodeCommand(url, token)
  if (format === "headers") return buildHeaderSnippet(url, token)
  return buildMcpJsonConfig(url, token)
}

export function formatTokenDate(iso: string | null | undefined): string {
  if (!iso) return "Never"
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return iso
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(parsed)
}

export function copyTextWithFallback(text: string): boolean {
  if (copyInGesture({ text })) {
    return true
  }
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    void navigator.clipboard.writeText(text).catch(() => {})
    return true
  }
  return false
}
