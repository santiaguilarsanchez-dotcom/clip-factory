// Types that mirror the Pydantic schemas in backend/app/schemas exactly.

export type ChannelPlatform = "youtube_shorts" | "tiktok" | "instagram_reels" | "other";
export type ChannelStatus = "active" | "paused" | "archived";
export type VerificationStatus = "pending" | "verified" | "expired" | "revoked" | "ambiguous";
export type SourceType = "local_file" | "creator_delivery" | "authorized_url" | "demo";
export type SourceStatus = "registered" | "verified" | "blocked" | "archived";
export type JobType =
  | "ingest_check"
  | "rights_audit"
  | "demo_pipeline"
  | "transcribe"
  | "clip_render"
  | "other";
export type JobStatus =
  | "received"
  | "analyzing"
  | "candidate"
  | "editing"
  | "review"
  | "approved"
  | "scheduled"
  | "published"
  | "rejected"
  | "error";
export type LogLevel = "debug" | "info" | "warning" | "error";

export const CHANNEL_PLATFORMS: ChannelPlatform[] = [
  "youtube_shorts",
  "tiktok",
  "instagram_reels",
  "other",
];
export const CHANNEL_STATUSES: ChannelStatus[] = ["active", "paused", "archived"];
export const VERIFICATION_STATUSES: VerificationStatus[] = [
  "pending",
  "verified",
  "expired",
  "revoked",
  "ambiguous",
];
export const SOURCE_TYPES: SourceType[] = [
  "local_file",
  "creator_delivery",
  "authorized_url",
  "demo",
];
export const SOURCE_STATUSES: SourceStatus[] = ["registered", "verified", "blocked", "archived"];
export const JOB_TYPES: JobType[] = [
  "ingest_check",
  "rights_audit",
  "demo_pipeline",
  "transcribe",
  "clip_render",
  "other",
];
export const JOB_STATUSES: JobStatus[] = [
  "received",
  "analyzing",
  "candidate",
  "editing",
  "review",
  "approved",
  "scheduled",
  "published",
  "rejected",
  "error",
];
export const LOG_LEVELS: LogLevel[] = ["debug", "info", "warning", "error"];

// --- Channels ---
export interface Channel {
  id: string;
  name: string;
  slug: string;
  platform: ChannelPlatform;
  topic: string;
  language: string;
  status: ChannelStatus;
  editorial_config: Record<string, unknown>;
  notes: string | null;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
}

export interface ChannelCreate {
  name: string;
  slug?: string | null;
  platform: ChannelPlatform;
  topic: string;
  language?: string;
  status?: ChannelStatus;
  editorial_config?: Record<string, unknown>;
  notes?: string | null;
  is_demo?: boolean;
}

export interface ChannelUpdate {
  name?: string;
  platform?: ChannelPlatform;
  topic?: string;
  language?: string;
  status?: ChannelStatus;
  editorial_config?: Record<string, unknown>;
  notes?: string | null;
}

// --- Rights ---
export interface Rights {
  id: string;
  holder_name: string;
  evidence_ref: string;
  scope: string;
  allowed_platforms: string[];
  commercial_use_allowed: boolean | null;
  restrictions: string | null;
  valid_from: string | null;
  valid_until: string | null;
  verification_status: VerificationStatus;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
  is_currently_valid: boolean;
}

export interface RightsCreate {
  holder_name: string;
  evidence_ref: string;
  scope: string;
  allowed_platforms?: string[];
  commercial_use_allowed?: boolean | null;
  restrictions?: string | null;
  valid_from?: string | null;
  valid_until?: string | null;
  verification_status?: VerificationStatus;
  is_demo?: boolean;
}

export type RightsUpdate = Partial<Omit<RightsCreate, "is_demo">>;

// --- Sources ---
export interface RightsSummary {
  id: string;
  holder_name: string;
  verification_status: VerificationStatus;
  valid_from: string | null;
  valid_until: string | null;
  is_currently_valid: boolean;
}

export interface AuthorizationState {
  authorized: boolean;
  reason: string;
}

export interface Source {
  id: string;
  name: string;
  source_type: SourceType;
  creator_name: string;
  file_path: string | null;
  allowed_url: string | null;
  sha256_checksum: string | null;
  file_size_bytes: number | null;
  description: string | null;
  status: SourceStatus;
  rights_id: string | null;
  rights: RightsSummary | null;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  effective_authorization: AuthorizationState;
}

export interface SourceCreate {
  name: string;
  source_type: SourceType;
  creator_name: string;
  file_path?: string | null;
  allowed_url?: string | null;
  description?: string | null;
  status?: SourceStatus;
  rights_id?: string | null;
  is_demo?: boolean;
}

export interface SourceUpdate {
  name?: string;
  source_type?: SourceType;
  creator_name?: string;
  file_path?: string | null;
  allowed_url?: string | null;
  description?: string | null;
  status?: SourceStatus;
  rights_id?: string | null;
}

// --- Jobs ---
export interface Job {
  id: string;
  job_type: JobType;
  status: JobStatus;
  priority: number;
  channel_id: string | null;
  source_id: string | null;
  input_payload: Record<string, unknown>;
  output_payload: Record<string, unknown>;
  progress: number;
  error_message: string | null;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface JobCreate {
  job_type: JobType;
  priority?: number;
  channel_id?: string | null;
  source_id?: string | null;
  input_payload?: Record<string, unknown>;
  is_demo?: boolean;
}

export interface JobStatusUpdate {
  status: JobStatus;
  progress?: number | null;
  error_message?: string | null;
}

// --- Logs ---
export interface SystemLog {
  id: string;
  level: LogLevel;
  event: string;
  component: string;
  entity_type: string | null;
  entity_id: string | null;
  message: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

// --- Overview ---
export interface Overview {
  channels: { total: number; active: number; paused: number; archived: number };
  sources_by_status: Record<SourceStatus, number>;
  jobs_by_status: Record<JobStatus, number>;
  recent_logs: SystemLog[];
  health: { status: string; checks: Record<string, string> };
}

// --- Settings ---
export interface IntegrationStatus {
  status: string;
  detail: string;
}

export interface StorageFolderUsage {
  exists: boolean;
  files: number;
  bytes: number;
}

export interface MediaToolStatus {
  available: boolean;
  version: string | null;
}

export interface WhisperSettings {
  model: string;
  device: string;
  compute_type: string;
  cuda_runtime_installed: boolean;
}

export interface AppSettings {
  app_name: string;
  app_env: string;
  version: string;
  api_host: string;
  api_port: number;
  cors_origins: string[];
  job_dispatcher_mode: string;
  media_tools: Record<string, MediaToolStatus>;
  video_encoder: string;
  whisper: WhisperSettings;
  database: { host: string; port: number; name: string };
  redis: { host: string; port: number };
  storage: {
    folders: Record<string, StorageFolderUsage>;
    total_files: number;
    total_bytes: number;
  };
  integrations: Record<string, IntegrationStatus>;
}

// --- Health ---
export interface HealthCheck {
  status: "ok" | "error";
  detail?: string;
  directories?: Record<string, boolean>;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  environment: string;
  checks: {
    database: HealthCheck;
    redis: HealthCheck;
    storage: HealthCheck;
  };
}

// --- Transcripts ---
export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
}

export interface Transcript {
  id: string;
  source_id: string;
  job_id: string | null;
  language: string | null;
  model_name: string;
  full_text: string;
  segments: TranscriptSegment[];
  duration_seconds: number | null;
  status: "pending" | "completed" | "failed";
  is_demo: boolean;
  created_at: string;
  updated_at: string;
}

// --- Clips ---
export type ClipStatus = "candidate" | "rendering" | "review" | "approved" | "rejected" | "error";

export const CLIP_STATUSES: ClipStatus[] = [
  "candidate",
  "rendering",
  "review",
  "approved",
  "rejected",
  "error",
];

export interface Clip {
  id: string;
  channel_id: string | null;
  source_id: string;
  transcript_id: string | null;
  job_id: string | null;
  title: string;
  start_sec: number;
  end_sec: number;
  editorial_score: number | null;
  editorial_reason: string | null;
  output_path: string | null;
  subtitle_path: string | null;
  aspect_ratio: string;
  status: ClipStatus;
  notes: string | null;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
}

export interface ClipCreate {
  channel_id?: string | null;
  source_id: string;
  transcript_id?: string | null;
  title: string;
  start_sec: number;
  end_sec: number;
  editorial_reason?: string | null;
}

export interface ClipUpdate {
  status?: ClipStatus;
  title?: string;
  start_sec?: number;
  end_sec?: number;
  notes?: string | null;
}
