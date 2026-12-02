/** Office documents (Word, Excel, PowerPoint and their OpenDocument and older forms) open in the viewer as a PDF
 * copy the server makes with LibreOffice (backend services/office_view.py). Must match OFFICE_SUFFIXES there. */
export const OFFICE_EXTS = [".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".ods", ".ppt", ".pptx", ".odp"]

export const OFFICE_COPY_NOTICE =
  "You are reading a PDF copy made for viewing, so page numbers are the copy's. The original file is unchanged, and Download gives you the original."
