import type { FolderDeleteSummary } from "./folders.api"
import { ApiError } from "@/lib/api-client"

const n = (value: number) => value.toLocaleString("en-US")
const files = (count: number) => `${n(count)} file${count === 1 ? "" : "s"}`

/** What the delete removes, in words: every file in the folder and its subfolders, as the server counts them. With
 * Deleted items switched on (server setting DELETED_ITEMS_ENABLED, on by default) the files are kept 30 days and can be restored. */
export function describeFolderDelete(summary: FolderDeleteSummary, deletedItems = false) {
  const where =
    summary.subfolder_count > 0
      ? `in this folder and its ${n(summary.subfolder_count)} subfolder${summary.subfolder_count === 1 ? "" : "s"}`
      : "in this folder"
  if (summary.file_count === 0) return `There are no files ${where}.`
  const hidden = summary.file_count - summary.listed_file_count
  return (
    (deletedItems
      ? `The folder and ${files(summary.file_count)} ${where} will be moved to Deleted items (the case owner or an ` +
        "admin can restore them for 30 days, then they are removed for good). Restoring the folder brings back its " +
        "subfolders and every file in its place."
      : `${files(summary.file_count)} ${where} will be permanently deleted from disk and database.`) +
    (hidden > 0
      ? ` ${n(hidden)} of them ${hidden === 1 ? "is an internal copy or phone thread document" : "are internal copies or phone thread documents"} not listed in Evidence.`
      : "")
  )
}

/** What stays after a delete, said in both delete dialogs (Deleted items switched on). */
export const WHAT_DELETE_KEEPS =
  "Names, links and search text found only in these files are hidden with them and come back with a restore. " +
  "Names also found in other files stay, because those files still mention them. The record of who deleted what is kept."

/** A refused Delete Folder in plain words; the folder is kept. */
export function folderDeleteRefusal(error: Error) {
  // The server says why and who can delete it (backend services/evidence_delete_rights.py); a bare or internal
  // refusal ("Access denied", "User does not have ... permission") gets the general sentence.
  if (error instanceof ApiError && error.status === 403)
    return error.message && !/^(Access denied|User does not have|User is not a member)/.test(error.message)
      ? `${error.message} The folder and its files were kept.`
      : "Your account cannot delete this folder, so the folder and its files were kept. Ask the case owner to delete it."
  return `${error.message || "The folder could not be deleted."} The folder and its files were kept.`
}
