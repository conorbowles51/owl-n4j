import { useEvidenceMoves, useEvidenceDropTarget } from "../hooks/use-evidence-moves"
import type { MoveSource } from "../utils/move-targets"
import {
  ChevronRight,
  Folder,
  FolderOpen,
  FolderPlus,
  FolderInput,
  Settings,
  Play,
  Pencil,
  Trash2,
} from "lucide-react"
import { Badge } from "@/components/ui/badge"
import {
  ContextMenu,
  ContextMenuTrigger,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
} from "@/components/ui/context-menu"
import { cn } from "@/lib/cn"
import { useEvidenceStore } from "../evidence.store"
import { EVIDENCE_KIND_TONE, evidenceKind, kindHover } from "../utils/evidence-kind"
import { useRenameFolder } from "../hooks/use-folder-mutations"
import { useProcessFolder } from "../hooks/use-process-folder"
import { useGuardedProcess } from '../hooks/use-guarded-process'
import { ProcessHoldDialog } from './ProcessHoldDialog'
import { toast } from "sonner"
import { useState } from "react"
import { AddToTheoryDialog } from "@/features/theory/AddToTheory"
import type { GroupInput } from "@/features/theory/api"
import { foldersAPI } from "../folders.api"
import type { FolderTreeNode as FolderTreeNodeType } from "@/types/evidence.types"

interface FolderTreeNodeProps {
  node: FolderTreeNodeType
  depth: number
  caseId: string
  onCreateFolder: (parentId: string | null) => void
  onDeleteFolder: (id: string, name: string, fileCount: number) => void
  onEditProfile: (folderId: string) => void
}

export function FolderTreeNode({
  node,
  depth,
  caseId,
  onCreateFolder,
  onDeleteFolder,
  onEditProfile,
}: FolderTreeNodeProps) {
  const {
    currentFolderId,
    setCurrentFolder,
    expandedFolderIds,
    toggleFolderExpand,
    expandFolder,
  } = useEvidenceStore()

  const moves = useEvidenceMoves()
  const drop = useEvidenceDropTarget(node.id, true)
  const source: MoveSource = { kind: "folder", id: node.id, name: node.name, parent_id: node.parent_id }
  const renameMutation = useRenameFolder(caseId)
  const processGate = useGuardedProcess(caseId)
  const processMutation = useProcessFolder(caseId, processGate)

  const isExpanded = expandedFolderIds.has(node.id)
  const [theoryGroup, setTheoryGroup] = useState<GroupInput | null>(null)

  // A folder to a theory (lx-theorybuild A): every file directly in it, read page by page, never cut.
  const addFolderToTheory = async () => {
    const files: { id: string; name: string }[] = []
    try {
      for (let offset = 0; ; offset += 250) {
        const page = await foldersAPI.getContents(caseId, node.id, { limit: 250, offset })
        files.push(...page.files.map((f) => ({ id: f.id, name: f.original_filename })))
        if (page.files.length === 0 || files.length >= page.file_total) break
      }
    } catch (e) {
      toast.error(`The folder could not be read: ${e instanceof Error ? e.message : "it failed"}`)
      return
    }
    if (!files.length) {
      toast.error("This folder holds no files directly; add its subfolders one by one.")
      return
    }
    setTheoryGroup({
      group_type: "evidence_selection",
      members: files.map((f) => ({ type: "evidence", id: f.id, label: f.name })),
      how: { folder: node.name, folder_id: node.id, subfolders: "not included" },
      words: `the ${files.length} files in the folder ${node.name} (not its subfolders)`,
    })
  }
  const kind = evidenceKind(node.name)
  const kindTone = kind ? EVIDENCE_KIND_TONE[kind.kind] : null
  const isActive = currentFolderId === node.id
  const hasChildren = node.children.length > 0

  const handleClick = () => {
    setCurrentFolder(node.id)
    expandFolder(node.id)
  }

  const handleChevronClick = (e: React.MouseEvent) => {
    e.stopPropagation()
    toggleFolderExpand(node.id)
  }

  const handleRename = () => {
    const newName = window.prompt("Rename folder", node.name)
    if (newName && newName.trim() && newName.trim() !== node.name) {
      renameMutation.mutate(
        { folderId: node.id, name: newName.trim() },
        {
          onSuccess: () => toast.success(`Renamed to "${newName.trim()}"`),
          onError: (err) => toast.error(err.message),
        }
      )
    }
  }

  const handleProcess = () => {
    processMutation.mutate(
      { folderId: node.id, recursive: true },
      {
        onSuccess: (data) => {
          if (data.held) return
          toast.success(`Processing ${data.file_count} files from "${node.name}"`)
          useEvidenceStore.getState().openSidebarTo("processing")
        },
        onError: (err) => toast.error(err.message),
      }
    )
  }

  const paddingLeft = depth * 12 + 4

  return (
    <div>
      <ProcessHoldDialog gate={processMutation.gate} />
      {theoryGroup && <AddToTheoryDialog caseId={caseId} surface="evidence" group={theoryGroup} onClose={() => setTheoryGroup(null)} />}
      <ContextMenu>
        <ContextMenuTrigger asChild>
          <button
            aria-label={node.name}
            {...drop}
            draggable={Boolean(moves?.canMove)}
            onDragStart={(event) => moves?.startDrag(event, source)}
            onDragEnd={() => moves?.endDrag()}
            onClick={handleClick}
            className={cn(
              "data-[drop-active=true]:bg-primary/15 data-[drop-active=true]:outline-2 data-[drop-active=true]:outline-primary group flex w-full items-center gap-1 rounded-md py-1 pr-2 text-sm transition-colors",
              isActive
                ? "bg-amber-500/10 text-amber-500 font-medium"
                : "text-foreground/80 hover:bg-muted hover:text-foreground"
            )}
            style={{ paddingLeft: `${paddingLeft}px` }}
          >
            {/* Chevron */}
            <span
              onClick={handleChevronClick}
              className={cn(
                "flex size-4 shrink-0 items-center justify-center rounded transition-transform",
                hasChildren ? "visible" : "invisible"
              )}
            >
              <ChevronRight
                className={cn(
                  "size-3 text-muted-foreground transition-transform duration-200",
                  isExpanded && "rotate-90"
                )}
              />
            </span>

            {/* Folder icon: coloured by what the folder holds (its name; the word is on the folder list). A folder
                with a processing profile keeps its mark, now as a dot beside the name. */}
            <span className="inline-flex shrink-0" title={kind ? kindHover(kind) : undefined}>
              {isExpanded ? (
                <FolderOpen className={cn("size-4 shrink-0", kindTone ? kindTone.text : node.has_profile ? "text-amber-500" : "text-slate-400")} />
              ) : (
                <Folder className={cn("size-4 shrink-0", kindTone ? kindTone.text : node.has_profile ? "text-amber-500" : "text-slate-400")} />
              )}
            </span>

            {/* Name */}
            <span className="truncate text-xs">{node.name}</span>
            {kindTone && node.has_profile && (
              <span aria-label="Has a processing profile" title="Has a processing profile" className="size-1.5 shrink-0 rounded-full bg-brand-500" />
            )}

            {/* File count badge */}
            {node.file_count > 0 && (
              <Badge
                variant="secondary"
                className="ml-auto shrink-0 text-[9px] px-1 py-0 h-4"
              >
                {node.file_count}
              </Badge>
            )}
          </button>
        </ContextMenuTrigger>

        <ContextMenuContent>
          <ContextMenuItem onClick={() => onCreateFolder(node.id)}>
            <FolderPlus className="size-4" />
            New Subfolder
          </ContextMenuItem>
          <ContextMenuItem onClick={() => onEditProfile(node.id)}>
            <Settings className="size-4" />
            Set Profile
          </ContextMenuItem>
          <ContextMenuItem onClick={handleProcess}>
            <Play className="size-4" />
            Process All
          </ContextMenuItem>
          <ContextMenuSeparator />
          <ContextMenuItem onClick={() => void addFolderToTheory()}>Add folder to theory…</ContextMenuItem>
          <ContextMenuItem disabled={!moves?.canMove} onClick={() => moves?.openMove(source)}><FolderInput className="size-4" />Move to…</ContextMenuItem>
          <ContextMenuItem onClick={handleRename}>
            <Pencil className="size-4" />
            Rename
          </ContextMenuItem>
          <ContextMenuItem
            variant="destructive"
            onClick={() => onDeleteFolder(node.id, node.name, node.file_count)}
          >
            <Trash2 className="size-4" />
            Delete
          </ContextMenuItem>
        </ContextMenuContent>
      </ContextMenu>

      {/* Recursive children */}
      {isExpanded && hasChildren && (
        <div>
          {node.children.map((child) => (
            <FolderTreeNode
              key={child.id}
              node={child}
              depth={depth + 1}
              caseId={caseId}
              onCreateFolder={onCreateFolder}
              onDeleteFolder={onDeleteFolder}
              onEditProfile={onEditProfile}
            />
          ))}
        </div>
      )}
    </div>
  )
}
