import { useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, Copy, KeyRound, ShieldCheck, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { ScrollArea } from "@/components/ui/scroll-area"
import { authAPI } from "@/features/auth/api"
import type { ApiTokenRecord, CreatedApiToken } from "@/features/auth/auth.types"
import {
  buildSnippet,
  copyTextWithFallback,
  EXPIRY_OPTIONS,
  formatTokenDate,
  getMcpEndpointUrl,
  PLACEHOLDER_TOKEN,
  type McpClientFormat,
} from "../mcp-config"
import { SettingsNav } from "./SettingsNav"

const FORMAT_TABS: readonly { id: McpClientFormat; label: string; hint: string }[] = [
  {
    id: "json",
    label: "Antigravity / Cursor / Claude Desktop",
    hint: "Paste into your client's MCP configuration file (mcp_config.json or claude_desktop_config.json).",
  },
  {
    id: "claude-code",
    label: "Claude Code CLI",
    hint: "Run this command once in your terminal to register Loupe as an HTTP MCP server.",
  },
  {
    id: "headers",
    label: "Other MCP client",
    hint: "Use Streamable HTTP with this server URL and Authorization header.",
  },
]

const STATE_STYLES: Record<ApiTokenRecord["state"], string> = {
  active: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/30",
  expired: "bg-amber-500/12 text-amber-700 dark:text-amber-300 border-amber-500/30",
  revoked: "bg-muted text-muted-foreground border-border/70",
}

const STATE_LABELS: Record<ApiTokenRecord["state"], string> = {
  active: "Active",
  expired: "Expired",
  revoked: "Revoked",
}

export function McpAccessPage() {
  const queryClient = useQueryClient()
  const serverUrl = getMcpEndpointUrl()

  const [name, setName] = useState("")
  const [expiryValue, setExpiryValue] = useState("90")
  const [format, setFormat] = useState<McpClientFormat>("json")
  const [created, setCreated] = useState<CreatedApiToken | null>(null)
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [actionError, setActionError] = useState("")
  const [statusMessage, setStatusMessage] = useState("")

  const createdPanelRef = useRef<HTMLDivElement | null>(null)

  const tokensQuery = useQuery({
    queryKey: ["auth", "api-tokens"],
    queryFn: () => authAPI.listApiTokens(),
  })

  useEffect(() => {
    if (created && createdPanelRef.current) {
      createdPanelRef.current.focus()
      if (typeof createdPanelRef.current.scrollIntoView === "function") {
        createdPanelRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" })
      }
    }
  }, [created])

  const createMutation = useMutation({
    mutationFn: async () => {
      const selected = EXPIRY_OPTIONS.find((opt) => opt.value === expiryValue) ?? EXPIRY_OPTIONS[1]
      return authAPI.createApiToken(name.trim(), selected.days)
    },
    onSuccess: (result) => {
      setCreated(result)
      setName("")
      setActionError("")
      setStatusMessage(`Access key "${result.record.name}" created. Copy it now before leaving this page.`)
      void queryClient.invalidateQueries({ queryKey: ["auth", "api-tokens"] })
    },
    onError: (err) => {
      setStatusMessage("")
      setActionError(err instanceof Error ? err.message : "Could not create the access key.")
    },
  })

  const revokeMutation = useMutation({
    mutationFn: (tokenId: string) => authAPI.revokeApiToken(tokenId),
    onSuccess: (result) => {
      setConfirmRevokeId(null)
      setActionError("")
      if (created?.record.id === result.record.id) {
        setCreated(null)
      }
      setStatusMessage(`Revoked "${result.record.name}". Any assistant using that key can no longer read your cases.`)
      void queryClient.invalidateQueries({ queryKey: ["auth", "api-tokens"] })
    },
    onError: (err) => {
      setStatusMessage("")
      setActionError(err instanceof Error ? err.message : "Could not revoke that access key.")
    },
  })

  const handleCreate = (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim()) {
      setActionError("Give this key a name so you remember where it is used.")
      return
    }
    setActionError("")
    createMutation.mutate()
  }

  const handleCopy = (id: string, text: string) => {
    if (copyTextWithFallback(text)) {
      setCopiedId(id)
      window.setTimeout(() => {
        setCopiedId((current) => (current === id ? null : current))
      }, 2000)
    }
  }

  const activeTokenForSnippet = created?.token ?? PLACEHOLDER_TOKEN
  const activeSnippet = buildSnippet(format, serverUrl, activeTokenForSnippet)
  const activeTabMeta = FORMAT_TABS.find((t) => t.id === format) ?? FORMAT_TABS[0]

  const tokens = tokensQuery.data ?? []
  const sortedTokens = [...tokens].sort((a, b) => {
    const rank = (s: ApiTokenRecord["state"]) => (s === "active" ? 0 : s === "expired" ? 1 : 2)
    return rank(a.state) - rank(b.state)
  })

  return (
    <ScrollArea className="h-full bg-background">
      <div className="mx-auto max-w-2xl space-y-6 p-6">
        <div>
          <h1 className="font-display text-lg font-semibold">Settings</h1>
          <p className="text-xs text-muted-foreground">Connect an external AI assistant to your Loupe cases</p>
        </div>

        <SettingsNav />

        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Connect via MCP (read-only)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-xs leading-relaxed text-muted-foreground">
              Create a personal access key to connect Antigravity, Claude Desktop, Claude Code, Cursor, or another MCP
              client directly to Loupe. The connected assistant can search and read the exact cases you have permission
              to view (documents, graph, timeline, map, financial ledger, phones, and casework), and generate reports
              or charts in your own workspace.
            </p>

            <div className="flex items-start gap-2.5 rounded-md border border-border/70 bg-muted/35 p-3 text-xs text-muted-foreground">
              <ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <div>
                <span className="font-medium text-foreground">Read-only access.</span> External assistants cannot edit,
                delete, or add case records. Revoking a key disconnects that assistant immediately.
              </div>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="mcp-server-url" className="text-xs font-medium text-foreground">
                Your Loupe MCP server URL
              </label>
              <div className="flex items-center gap-2">
                <Input
                  id="mcp-server-url"
                  readOnly
                  value={serverUrl}
                  className="font-mono text-xs"
                  aria-label="Loupe MCP server URL"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => handleCopy("url", serverUrl)}
                  className="shrink-0 gap-1.5"
                >
                  {copiedId === "url" ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
                  {copiedId === "url" ? "Copied" : "Copy URL"}
                </Button>
              </div>
            </div>

            <form onSubmit={handleCreate} className="space-y-3 border-t border-border/60 pt-4">
              <div className="text-xs font-medium text-foreground">Create a new access key</div>
              <div className="grid gap-3 sm:grid-cols-[1fr_170px]">
                <div className="space-y-1">
                  <label htmlFor="mcp-key-name" className="text-xs text-muted-foreground">
                    Key name
                  </label>
                  <Input
                    id="mcp-key-name"
                    aria-label="Key name"
                    placeholder="e.g. Antigravity on work laptop"
                    maxLength={120}
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="mcp-key-expiry" className="text-xs text-muted-foreground">
                    Expires in
                  </label>
                  <select
                    id="mcp-key-expiry"
                    aria-label="Expires in"
                    value={expiryValue}
                    onChange={(event) => setExpiryValue(event.target.value)}
                    className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-xs text-foreground shadow-xs focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                  >
                    {EXPIRY_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {actionError && (
                <p role="alert" className="text-xs text-destructive">
                  {actionError}
                </p>
              )}
              {statusMessage && (
                <p role="status" className="text-xs text-emerald-600 dark:text-emerald-400">
                  {statusMessage}
                </p>
              )}

              <Button type="submit" variant="primary" size="sm" disabled={createMutation.isPending || !name.trim()}>
                {createMutation.isPending ? "Creating..." : "Create access key"}
              </Button>
            </form>
          </CardContent>
        </Card>

        {created && (
          <div
            ref={createdPanelRef}
            tabIndex={-1}
            aria-label="New access key"
            className="rounded-lg border-2 border-amber-500/50 bg-amber-500/8 p-4 space-y-4 outline-none"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1">
                <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
                  <KeyRound className="size-4 text-amber-600 dark:text-amber-400" />
                  Save your new key for &ldquo;{created.record.name}&rdquo;
                </div>
                <p className="text-xs text-muted-foreground">
                  Copy this key or the ready-to-paste setup below now. For security, Loupe will not display the full key
                  again once you dismiss this box.
                </p>
              </div>
              <Button type="button" variant="outline" size="sm" onClick={() => setCreated(null)}>
                Done, hide key
              </Button>
            </div>

            <div className="flex items-center gap-2">
              <code
                data-testid="created-mcp-token"
                className="flex-1 overflow-x-auto rounded-md border border-border bg-background px-3 py-2 font-mono text-xs text-foreground select-all"
              >
                {created.token}
              </code>
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => handleCopy("token", created.token)}
                className="shrink-0 gap-1.5"
              >
                {copiedId === "token" ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
                {copiedId === "token" ? "Copied" : "Copy key"}
              </Button>
            </div>
          </div>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-sm">
              {created ? `Client setup for "${created.record.name}"` : "Client setup snippet"}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {!created && (
              <p className="text-xs text-muted-foreground">
                Create an access key above to fill this snippet automatically, or replace{" "}
                <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px]">{PLACEHOLDER_TOKEN}</code> with an
                existing key you saved.
              </p>
            )}

            <div role="tablist" aria-label="MCP client format" className="flex flex-wrap gap-1.5">
              {FORMAT_TABS.map((tab) => {
                const selected = tab.id === format
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setFormat(tab.id)}
                    className={
                      selected
                        ? "rounded-md border border-border bg-background px-2.5 py-1.5 text-xs font-medium text-foreground shadow-xs"
                        : "rounded-md border border-transparent bg-muted/50 px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
                    }
                  >
                    {tab.label}
                  </button>
                )
              })}
            </div>

            <p className="text-xs text-muted-foreground">{activeTabMeta.hint}</p>

            <div className="relative">
              <pre
                data-testid="mcp-setup-snippet"
                className="overflow-x-auto rounded-md border border-border bg-muted/40 p-3 font-mono text-xs text-foreground"
              >
                <code>{activeSnippet}</code>
              </pre>
              <div className="mt-2 flex justify-end">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => handleCopy(`snippet-${format}`, activeSnippet)}
                  className="gap-1.5"
                >
                  {copiedId === `snippet-${format}` ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
                  {copiedId === `snippet-${format}` ? "Copied setup" : "Copy setup"}
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Your access keys</CardTitle>
          </CardHeader>
          <CardContent>
            {tokensQuery.isLoading ? (
              <p className="text-xs text-muted-foreground">Loading your access keys...</p>
            ) : tokensQuery.isError ? (
              <p role="alert" className="text-xs text-destructive">
                {tokensQuery.error instanceof Error ? tokensQuery.error.message : "Could not load your access keys."}
              </p>
            ) : sortedTokens.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No access keys yet. Create one above to connect an external assistant to your cases.
              </p>
            ) : (
              <div className="divide-y divide-border/60">
                {sortedTokens.map((item) => {
                  const isConfirming = confirmRevokeId === item.id
                  return (
                    <div key={item.id} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-medium text-foreground">{item.name}</span>
                          <span
                            className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium ${STATE_STYLES[item.state]}`}
                          >
                            {STATE_LABELS[item.state]}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground tabular-nums">
                          <code className="font-mono">{item.token_prefix}...</code>
                          <span>Created {formatTokenDate(item.created_at)}</span>
                          <span>Expires {item.expires_at ? formatTokenDate(item.expires_at) : "Never"}</span>
                          <span>Last used {formatTokenDate(item.last_used_at)}</span>
                        </div>
                      </div>

                      {item.state === "active" && (
                        <div className="flex shrink-0 items-center gap-1.5">
                          {isConfirming ? (
                            <>
                              <Button
                                type="button"
                                variant="danger"
                                size="sm"
                                disabled={revokeMutation.isPending}
                                onClick={() => revokeMutation.mutate(item.id)}
                              >
                                {revokeMutation.isPending ? "Revoking..." : "Confirm revoke"}
                              </Button>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                disabled={revokeMutation.isPending}
                                onClick={() => setConfirmRevokeId(null)}
                              >
                                Cancel
                              </Button>
                            </>
                          ) : (
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => setConfirmRevokeId(item.id)}
                              className="gap-1.5 text-destructive hover:text-destructive"
                            >
                              <Trash2 className="size-3.5" />
                              Revoke
                            </Button>
                          )}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </ScrollArea>
  )
}
