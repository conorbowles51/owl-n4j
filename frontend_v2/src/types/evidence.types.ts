export interface TranscriptSegment {
  id: string
  start: number
  end: number
  speaker: string
  text: string
}

export interface TranscriptSpeakerSettings {
  speakers: Record<string, string>
  merges: Record<string, string>
}

export interface EvidenceReadingVersion {
  id: string
  status: string
  created_at: string | null
  reading_mode: string
}

export interface EvidenceFile {
  transcript_review?: import('@/features/evidence/transcripts.api').TranscriptSummary
  reading_versions?: EvidenceReadingVersion[]
  id: string
  original_filename: string
  stored_path: string
  /** When the daily check found the stored file gone; absent or null while it is there. */
  file_missing_since?: string | null
  /** The name's claim against the first bytes: match, mismatch, unknown, empty, no_file, or null if not read yet. */
  file_type_stated?: string | null
  file_type_detected?: string | null
  file_type_match?: string | null
  file_type_words?: string | null
  /** Held from model reading until a person releases it: null, "held" or "released". */
  reading_hold?: string | null
  reading_hold_reason?: string | null
  reading_hold_detail?: string | null
  reading_released_by?: string | null
  reading_released_at?: string | null
  malware_scan?: string | null
  size: number
  sha256: string
  status: string
  processing_stale?: boolean
  search_pending_chunks?: number
  /** Processed, but no page held text the reading could find (a scan OCR could not read, a blank file). */
  no_text?: boolean
  /** Processed, but some parts were not read for people, places and facts; says which and how to read them. */
  partly_read?: string | null
  from_triage?: boolean
  duplicate_of?: string | null
  created_at: string
  processed_at?: string | null
  last_error?: string | null
  /** last_error in plain words, from the server; the stored text stays in last_error */
  failure_reason?: string | null
  summary?: string | null
  transcription?: string | null
  transcription_segments?: TranscriptSegment[]
  transcription_speakers?: Record<string, string>
  transcription_speaker_merges?: Record<string, string>
  entity_count?: number
  engine_job_id?: string | null
}

export interface IngestionResult {
  file_id: string
  status: string
  entities_extracted: number
  relationships_extracted: number
  processing_time_ms: number
}

// Processing Profiles
export interface SpecialEntityType {
  name: string
  description?: string | null
}

export interface ProcessingProfile {
  name: string
  description?: string
  context_instructions?: string | null
  mandatory_instructions?: string[]
  special_entity_types?: SpecialEntityType[]
}

export interface ProfileSaveData {
  name: string
  description?: string | null
  context_instructions?: string | null
  mandatory_instructions?: string[]
  special_entity_types?: SpecialEntityType[]
}

// Background Tasks
export interface TaskFile {
  file_id?: string
  filename: string
  status: string
  error?: string | null
}

export interface TaskProgress {
  total: number
  completed: number
  failed?: number
}

export interface BackgroundTask {
  id: string
  task_name: string
  task_type: string
  status: "pending" | "running" | "completed" | "failed" | "cancelled"
  case_id?: string
  owner?: string
  progress?: TaskProgress
  files?: TaskFile[]
  error?: string | null
  metadata?: Record<string, unknown>
  created_at: string
  updated_at?: string | null
  started_at?: string | null
  completed_at?: string | null
}

// Filesystem
export interface FilesystemItem {
  name: string
  path: string
  type: "file" | "directory"
  size?: number
  modified?: string
}

// Video Frames
export interface VideoFrame {
  frame_number: number
  filename: string
  timestamp: number
  timestamp_str: string
}

// Ingestion Logs
export interface IngestionLog {
  timestamp: string
  level: string
  message: string
  file?: string
  [key: string]: unknown
}

// Wiretap
export interface WiretapCheckResult {
  is_wiretap: boolean
  folder_path: string
  subfolders?: string[]
  file_count?: number
}

// Financial route check -- what uploaded files are, before processing is paid for.
// `outcome` is typed as `string` rather than as the union in
// `features/evidence/utils/financial-route.ts` on purpose: this is the wire, and
// a service deployed ahead of this bundle can send a word this build has never
// heard of. `coerceOutcome` narrows it at the edge, where the unknown case can
// be handled, instead of the type claiming a guarantee the network cannot make.
export interface FileRouteCheck {
  file_id: string
  file_name: string | null
  claimants: string[]
  detected_format: string | null
  outcome: string
  blocks_document_processing: boolean
  reason: string | null
}

export interface RouteCheckSummary {
  checked: number
  native: number
  blocking: number
  outcomes: Record<string, number>
}

export interface RouteCheckResponse {
  case_id: string
  files: FileRouteCheck[]
  summary: RouteCheckSummary
}

// LLM Config
export interface LLMModel {
  id: string
  name: string
  provider: string
  description?: string
  pros?: string[]
  cons?: string[]
  context_window?: number
  supports_agent?: boolean
  supports_structured_output?: boolean
  provider_configured?: boolean
  /** Page images may be sent to it (the server's image-capability check). */
  reads_images?: boolean
}

export interface AIWorkloadModelChainEntry {
  provider: string
  model_id: string
}

export interface AIWorkloadModelConfig {
  provider: string
  model_id: string
  /** Statement page images: the models tried in order; the first whose reading proves is used. */
  chain?: AIWorkloadModelChainEntry[]
  /** Statement page images: ON, only DeepSeek reads (OpenAI failover switched off, nothing sent to OpenAI). */
  deepseek_only?: boolean
  deepseek_only_changed_by?: string
  deepseek_only_changed_at?: string
}

export interface AIModelPolicy {
  revision: number
  configuration: Record<string, AIWorkloadModelConfig>
  workloads: Record<string, { label: string; description: string; group: string }>
  providers: Record<string, boolean>
}

// Evidence Summary
export interface EvidenceSummary {
  has_summary: boolean
  summary?: string | null
  filename?: string
}

export interface EvidenceTextSearchHit {
  id: string
  start_char: number
  end_char: number
  snippet: string
  highlight_start: number
  highlight_end: number
  page_number: number | null
  /** where the words are in a recording, in seconds */
  start_seconds?: number | null
  /** where they are in a picture: left, top, right, bottom, as fractions of it */
  box?: number[] | null
  location_label: string | null
  /** What read the text of this hit, when its place records it. */
  reader?: string | null
  /** "phone_record" on a line of a phone conversation, which names its record (02 section 9.7) */
  location_kind?: string | null
  record_uid?: string | null
  extraction_id?: string | null
}

export interface EvidenceTextSearchDocument {
  evidence_id: string
  document_name: string
  /** "phone_text" for a conversation written from a phone's records */
  source_type?: string | null
  folder_path: string
  total_matches: number
  shown_matches: number
  matches_truncated: boolean
  matches: EvidenceTextSearchHit[]
}

export interface EvidenceTextSearchResponse {
  query: string
  total_matches: number
  total_documents: number
  case_documents: number
  searchable_documents: number
  document_limit: number
  document_offset: number
  returned_documents: number
  has_more_documents: boolean
  documents: EvidenceTextSearchDocument[]
}

export interface EvidenceDocumentMatchesResponse {
  query: string
  evidence_id: string
  total_matches: number
  returned_matches: number
  offset: number
  limit: number
  has_more: boolean
  matches: EvidenceTextSearchHit[]
}

// Folder types
export interface EvidenceFolder {
  id: string
  case_id: string
  name: string
  parent_id: string | null
  disk_path: string | null
  file_count: number
  subfolder_count: number
  has_profile: boolean
  created_at: string | null
  updated_at: string | null
}

export interface FolderTreeNode {
  id: string
  name: string
  parent_id: string | null
  file_count: number
  subfolder_count: number
  has_profile: boolean
  children: FolderTreeNode[]
}

export interface FolderContentsResponse {
  folder: {
    id: string
    name: string
    parent_id: string | null
    has_profile: boolean
  } | null
  breadcrumbs: { id: string; name: string }[]
  folders: EvidenceFolder[]
  files: EvidenceFileRecord[]
  file_total: number
  file_limit: number
  file_offset: number
}

export interface EvidenceFileRecord {
  /** "phone_extraction" for a phone report (features/evidence/phone-entities.ts) */
  source_type?: string | null
  transcript_review?: import('@/features/evidence/transcripts.api').TranscriptSummary
  reading_versions?: EvidenceReadingVersion[]
  folder_path?: { id: string; name: string }[]
  id: string
  case_id: string
  folder_id: string | null
  original_filename: string
  stored_path: string
  /** When the daily check found the stored file gone; absent or null while it is there. */
  file_missing_since?: string | null
  /** The name's claim against the first bytes: match, mismatch, unknown, empty, no_file, or null if not read yet. */
  file_type_stated?: string | null
  file_type_detected?: string | null
  file_type_match?: string | null
  file_type_words?: string | null
  /** Held from model reading until a person releases it: null, "held" or "released". */
  reading_hold?: string | null
  reading_hold_reason?: string | null
  reading_hold_detail?: string | null
  reading_released_by?: string | null
  reading_released_at?: string | null
  malware_scan?: string | null
  size: number
  sha256: string
  status: "unprocessed" | "processing" | "processed" | "failed"
  processing_stale: boolean
  search_pending_chunks?: number
  /** Processed, but no page held text the reading could find (a scan OCR could not read, a blank file). */
  no_text?: boolean
  /** Processed, but some parts were not read for people, places and facts; says which and how to read them. */
  partly_read?: string | null
  from_triage?: boolean
  is_duplicate: boolean
  duplicate_of: string | null
  is_relevant: boolean
  owner: string | null
  created_at: string | null
  processed_at: string | null
  last_error: string | null
  failure_reason?: string | null
  legacy_id: string | null
  summary: string | null
  transcription: string | null
  transcription_segments: TranscriptSegment[]
  transcription_speakers: Record<string, string>
  transcription_speaker_merges: Record<string, string>
  entity_count: number | null
  relationship_count: number | null
  last_processed_folder_id: string | null
}

// Folder profiles
export interface FolderProfile {
  context_instructions: string | null
  mandatory_instructions: string[]
  profile_overrides: ProfileOverrides | null
}

export interface ProfileOverrides {
  special_entity_types?: { name: string; description?: string | null }[]
}

export interface ProfileChainLink {
  scope?: "case" | "folder"
  folder_id: string | null
  folder_name: string
  context_instructions: string | null
  mandatory_instructions?: string[]
  profile_overrides: ProfileOverrides | null
  source_profile_name?: string | null
}

export interface EffectiveProfile {
  chain: ProfileChainLink[]
  effective_context: string
  effective_mandatory_instructions: string[]
  effective_special_entity_types: { name: string; description?: string }[]
  merged_context: string
  merged_overrides: ProfileOverrides
}

// Job progress (from WebSocket)
export interface JobProgressMessage {
  job_id: string
  status: string
  progress: number
  message: string
  /** Phone readings: the step and its true counts, published every second (01 section 10). */
  stage?: string
  counts?: Record<string, number>
  error_message?: string
}

export type PipelineStage =
  | "pending"
  | "extracting_text"
  | "generating_document_summary"
  | "chunking"
  | "extracting_entities"
  | "consolidating_entities"
  | "resolving_entities"
  | "resolving_relationships"
  | "generating_summaries"
  | "writing_graph"
  // phone readings (01 section 10.3; 07 section 5 Intake)
  | "verifying_source"
  | "capturing"
  | "reconciling"
  | "interpreting"
  | "building_views"
  | "completed"
  | "failed"

export interface EvidenceJob {
  pause_requested?: boolean
  paused?: boolean
  resumable?: boolean
  resume_generation?: number
  cancel_requested?: boolean
  cancelled_at?: string | null
  id: string
  case_id: string
  batch_id: string | null
  job_type?: string
  evidence_file_id?: string | null
  file_name: string
  status: PipelineStage
  progress: number
  message?: string
  error_message: string | null
  entity_count: number
  relationship_count: number
  file_size: number
  mime_type: string | null
  sha256: string | null
  created_at: string
  updated_at: string
  /** The engine's run state; a phone reading keeps its stage, counts and outcome under `phone`. */
  pipeline_state?: { phone?: PhoneJobState; [key: string]: unknown }
  /** Live from the progress channel (phone readings). */
  stage?: string
  counts?: Record<string, number>
  received_at?: number
}

export interface PhoneJobState {
  stage?: string
  stage_started_at?: string
  changed_at?: string
  counts?: Record<string, number>
  message?: string
  state?: string
  records?: number
  files?: number
  outcome?: string
  already_in_case?: boolean
  difference_count?: number
  file_outcomes?: Record<string, number>
  failure_code?: string
  failure_stage?: string
  reference?: string
  cancel_requested?: boolean
  cancelled?: boolean
  extraction_id?: string
}

// Profile templates
export interface ProfileTemplate {
  id: string
  name: string
  description: string
  context_instructions: string
  profile_overrides?: ProfileOverrides
}

export interface CaseProcessingProfile {
  source_profile_name: string | null
  source_profile_exists: boolean
  context_instructions: string | null
  mandatory_instructions: string[]
  special_entity_types: SpecialEntityType[]
}
