import type { EvidenceSort } from "./utils/preferences"
import { fetchAPI } from "@/lib/api-client"
import { LONG_REQUEST_MS } from "./deleted-items"
import type {
  FolderTreeNode,
  FolderContentsResponse,
  FolderProfile,
  EffectiveProfile,
} from "@/types/evidence.types"

export interface FolderContentsParams {
  sort_by?: EvidenceSort["sort_by"]
  sort_direction?: EvidenceSort["sort_direction"]
  limit?: number
  offset?: number
  search?: string
  status?: string
  type?: string
}

export interface EvidenceFileLocation {
  file_id: string
  folder_id: string | null
  ancestor_ids: string[]
  file_offset: number
  file_limit: number
}

export const FILE_PAGE_SIZE = 250

export interface FolderDeleteSummary {
  /** Every file the delete removes. */
  file_count: number
  /** Of those, the files Evidence lists (the rest are internal copies and phone thread documents). */
  listed_file_count: number
  subfolder_count: number
  /** Why this person may not delete the folder, in plain words, or null when they may. */
  refused?: string | null
}

export const foldersAPI = {
  getFileLocation: (caseId: string, fileId: string, signal?: AbortSignal, sort: Partial<EvidenceSort> = {}) =>
    fetchAPI<EvidenceFileLocation>(
      `/api/evidence-folders/files/${encodeURIComponent(fileId)}/location?${new URLSearchParams({ case_id: caseId, limit: String(FILE_PAGE_SIZE), ...sort })}`,
      { signal },
    ),
  getTree: async (caseId: string) => {
    const res = await fetchAPI<{ tree: FolderTreeNode[] }>(
      `/api/evidence-folders/tree?case_id=${caseId}`
    )
    return res.tree
  },

  getContents: (
    caseId: string,
    folderId: string | null,
    params: FolderContentsParams = {},
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams({ case_id: caseId })
    if (params.limit) qs.set("limit", String(params.limit))
    if (params.offset) qs.set("offset", String(params.offset))
    if (params.search) qs.set("search", params.search)
    if (params.status && params.status !== "all") qs.set("status", params.status)
    if (params.sort_by) qs.set("sort_by", params.sort_by)
    if (params.sort_direction) qs.set("sort_direction", params.sort_direction)
    if (params.type) qs.set("type", params.type)
    return fetchAPI<FolderContentsResponse>(
      `/api/evidence-folders/${folderId || "root"}/contents?${qs}`, { signal }
    )
  },

  search: (caseId: string, query: string, scope: "case" | "subtree", folderId: string | null, params: FolderContentsParams, signal?: AbortSignal) => {
    const qs = new URLSearchParams({ case_id: caseId, query, scope })
    if (scope === "subtree" && folderId) qs.set("folder_id", folderId)
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && key !== "search") qs.set(key, String(value))
    }
    return fetchAPI<Pick<FolderContentsResponse, "files" | "file_total" | "file_limit" | "file_offset">>(
      `/api/evidence-folders/search?${qs}`, { signal },
    )
  },

  create: (caseId: string, name: string, parentId?: string | null) =>
    fetchAPI<{ id: string; name: string; parent_id: string | null }>(
      "/api/evidence-folders",
      {
        method: "POST",
        body: { case_id: caseId, name, parent_id: parentId || null },
      }
    ),

  rename: (folderId: string, name: string) =>
    fetchAPI<{ id: string; name: string }>(`/api/evidence-folders/${folderId}`, {
      method: "PUT",
      body: { name },
    }),

  /** What deleting the folder removes: every file in it and its subfolders (the tree's count is direct files only). */
  deleteSummary: (folderId: string, caseId: string) =>
    fetchAPI<FolderDeleteSummary>(
      `/api/evidence-folders/${encodeURIComponent(folderId)}/delete-summary?case_id=${encodeURIComponent(caseId)}`
    ),

  delete: (folderId: string, caseId: string) =>
    fetchAPI<{ deleted_files: number; deleted_folders: number }>(
      `/api/evidence-folders/${folderId}?case_id=${caseId}`,
      // A folder of thousands of files takes minutes; the server allows an hour (nginx /api), so the app waits too.
      { method: "DELETE", timeout: LONG_REQUEST_MS }
    ),

  move: (folderId: string, newParentId: string | null) =>
    fetchAPI<{ id: string; name: string; parent_id: string | null; moved?: number }>(
      `/api/evidence-folders/${folderId}/move`,
      { method: "PUT", body: { new_parent_id: newParentId } }
    ),

  getProfile: (folderId: string) =>
    fetchAPI<FolderProfile>(`/api/evidence-folders/${folderId}/profile`),

  updateProfile: (
    folderId: string,
    data: {
      context_instructions?: string | null
      mandatory_instructions?: string[]
      profile_overrides?: Record<string, unknown> | null
    }
  ) =>
    fetchAPI<FolderProfile>(`/api/evidence-folders/${folderId}/profile`, {
      method: "PUT",
      body: data,
    }),

  getEffectiveProfile: (folderId: string, caseId: string) =>
    fetchAPI<EffectiveProfile>(
      `/api/evidence-folders/${folderId}/effective-profile?case_id=${caseId}`
    ),

  processFolder: (
    folderId: string,
    caseId: string,
    recursive = true,
    reprocessCompleted = false
  ) =>
    fetchAPI<{ job_ids: string[]; file_count: number; message: string }>(
      `/api/evidence-folders/${folderId}/process`,
      {
        method: "POST",
        body: { case_id: caseId, recursive, reprocess_completed: reprocessCompleted },
      }
    ),

  moveFile: (fileId: string, newFolderId: string | null) =>
    fetchAPI<{ id: string; folder_id: string | null; moved?: number }>(
      `/api/evidence-folders/files/${fileId}/move?new_folder_id=${newFolderId || ""}`,
      { method: "PUT" }
    ),

  moveFilesBatch: (fileIds: string[], newFolderId: string | null) =>
    fetchAPI<{ moved: number; folder_id: string | null }>(
      `/api/evidence-folders/files/move-batch?new_folder_id=${newFolderId || ""}`,
      { method: "PUT", body: fileIds }
    ),
}
