import { LoadProgress } from "@/features/financial/components/LoadProgress"
import { useMemo, useState } from "react"
import { Plus, Search, FolderOpen, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { EmptyState } from "@/components/ui/empty-state"
import { useArchiveCase, useCases, useUnarchiveCase } from "../hooks/use-cases"
import { useCaseManagementStore } from "../case-management.store"
import { useAuthStore } from "@/features/auth/hooks/use-auth"
import { isSuperAdminUser } from "@/features/auth/auth.types"
import { CaseListItem } from "./CaseListItem"
import { CreateCaseDialog } from "./CreateCaseDialog"
import { DeletedCasesDialog } from "./DeletedCasesDialog"
import { useDeletedItemsEnabled } from "../hooks/use-deleted-items"
import type { Case } from "@/types/case.types"

interface CaseListSidebarProps {
  onDeleteCase: (c: Case) => void
}

export function CaseListSidebar({ onDeleteCase }: CaseListSidebarProps) {
  const [search, setSearch] = useState("")
  const [createOpen, setCreateOpen] = useState(false)
  const [showArchived, setShowArchived] = useState(false)
  const [deletedOpen, setDeletedOpen] = useState(false)
  const deletedItems = useDeletedItemsEnabled()
  const { selectedCaseId, setSelectedCaseId, viewMode, setViewMode, sortBy, setSortBy } =
    useCaseManagementStore()
  const user = useAuthStore((s) => s.user)
  const isSuperAdmin = isSuperAdminUser(user)

  const { data: cases, isLoading } = useCases(
    isSuperAdmin ? viewMode : undefined,
    showArchived
  )
  const archiveCase = useArchiveCase()
  const unarchiveCase = useUnarchiveCase()

  const filtered = useMemo(() => {
    let list = cases?.filter(
      (c) =>
        c.title.toLowerCase().includes(search.toLowerCase()) ||
        c.description?.toLowerCase().includes(search.toLowerCase())
    )
    if (list && sortBy === "next_deadline") {
      list = [...list].sort((a, b) => {
        if (!a.next_deadline_date && !b.next_deadline_date) return 0
        if (!a.next_deadline_date) return 1
        if (!b.next_deadline_date) return -1
        return a.next_deadline_date.localeCompare(b.next_deadline_date)
      })
    }
    return list
  }, [cases, search, sortBy])

  return (
    <div className="flex h-full flex-col bg-panel text-foreground">
      {/* Header */}
      <div className="flex items-center gap-2 border-b border-border px-3 py-2" data-tour="case-list">
        <FolderOpen className="size-4 text-primary" />
        <span className="font-display text-sm font-semibold tracking-[-0.02em]">Cases</span>
        <div className="flex-1" />
        <Button
          variant="primary"
          size="sm"
          onClick={() => setCreateOpen(true)}
        >
          <Plus className="size-3.5" />
          New
        </Button>
      </div>

      {/* View mode toggle (super admin only) */}
      {isSuperAdmin && (
        <div className="flex border-b border-border">
          <button
            onClick={() => setViewMode("my_cases")}
            className={`flex-1 px-3 py-1.5 text-xs font-medium transition-colors ${
              viewMode === "my_cases"
                ? "border-b-2 border-primary text-foreground"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            My Cases
          </button>
          <button
            onClick={() => setViewMode("all_cases")}
            className={`flex-1 px-3 py-1.5 text-xs font-medium transition-colors ${
              viewMode === "all_cases"
                ? "border-b-2 border-primary text-foreground"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            All Cases
          </button>
        </div>
      )}

      {/* Search + Sort */}
      <div className="space-y-2 border-b border-border px-3 py-2">
        <div className="relative">
          <Search className="absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search cases..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-8 pl-7 text-xs"
          />
        </div>
        <Select value={sortBy} onValueChange={(v) => setSortBy(v as "updated_at" | "next_deadline")}>
          <SelectTrigger className="h-7 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="updated_at">Last Updated</SelectItem>
            <SelectItem value="next_deadline">Next Deadline</SelectItem>
          </SelectContent>
        </Select>
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          <Checkbox
            checked={showArchived}
            onCheckedChange={(checked) => setShowArchived(Boolean(checked))}
          />
          Archived
        </label>
        {deletedItems && (
          <Button
            variant="ghost"
            size="sm"
            className="h-7 w-full justify-start gap-2 px-1 text-xs text-muted-foreground"
            onClick={() => setDeletedOpen(true)}
          >
            <Trash2 className="size-3.5" />
            Deleted items
          </Button>
        )}
      </div>

      {/* Case list */}
      <div className="flex-1 overflow-auto px-2 py-1.5">
        {isLoading ? (
          <div className="flex justify-center py-8">
            <LoadProgress caseId={null} page="cases/sidebar" />
          </div>
        ) : !filtered?.length ? (
          <EmptyState
            icon={FolderOpen}
            title="No cases"
            description={
              search ? "No matches found" : "Create a case to get started"
            }
            className="py-8"
          />
        ) : (
          <div className="space-y-0.5">
            {filtered.map((c) => (
              <CaseListItem
                key={c.id}
                caseData={c}
                isSelected={selectedCaseId === c.id}
                onSelect={() => setSelectedCaseId(c.id)}
                onDelete={
                  c.is_owner || isSuperAdmin
                    ? () => onDeleteCase(c)
                    : undefined
                }
                onArchiveToggle={
                  c.is_owner || isSuperAdmin
                    ? () => {
                        if (c.archived) {
                          unarchiveCase.mutate(c.id)
                        } else {
                          archiveCase.mutate(c.id)
                        }
                      }
                    : undefined
                }
              />
            ))}
          </div>
        )}
      </div>

      <CreateCaseDialog open={createOpen} onOpenChange={setCreateOpen} />
      {deletedItems && <DeletedCasesDialog open={deletedOpen} onOpenChange={setDeletedOpen} />}
    </div>
  )
}
