import { useCallback, useEffect, useRef, useState } from "react";
import type { Tone } from "./components/ui";
import { errorMessage } from "./api/client";
import type {
  ChannelPlatform,
  ClipStatus,
  ChannelStatus,
  JobStatus,
  LogLevel,
  Source,
  SourceStatus,
  VerificationStatus,
} from "./api/types";

// --- Formatting ---
export function fmtDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("en", { dateStyle: "short", timeStyle: "short" });
}

/** Seconds -> MM:SS, or HH:MM:SS from one hour. */
export function fmtTimestamp(value: number): string {
  const total = Math.floor(value);
  const pad = (n: number) => String(n).padStart(2, "0");
  const hours = Math.floor(total / 3600);
  const rest = `${pad(Math.floor(total / 60) % 60)}:${pad(total % 60)}`;
  return hours > 0 ? `${pad(hours)}:${rest}` : rest;
}

export function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

/** datetime-local (local time) -> ISO with timezone (required by the API). */
export function localToIso(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** ISO -> value for <input type="datetime-local">. */
export function isoToLocal(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function emptyToNull(value: string): string | null {
  const trimmed = value.trim();
  return trimmed === "" ? null : trimmed;
}

// --- Labels ---
export const PLATFORM_LABEL: Record<ChannelPlatform, string> = {
  youtube_shorts: "YouTube Shorts",
  tiktok: "TikTok",
  instagram_reels: "Instagram Reels",
  other: "Other",
};

export const CHANNEL_STATUS_LABEL: Record<ChannelStatus, string> = {
  active: "Active",
  paused: "Paused",
  archived: "Archived",
};

export const CHANNEL_STATUS_TONE: Record<ChannelStatus, Tone> = {
  active: "green",
  paused: "amber",
  archived: "neutral",
};

export const SOURCE_STATUS_LABEL: Record<SourceStatus, string> = {
  registered: "Registered",
  verified: "Verified",
  blocked: "Blocked",
  archived: "Archived",
};

export const VERIFICATION_LABEL: Record<VerificationStatus, string> = {
  pending: "Pending",
  verified: "Verified",
  expired: "Expired",
  revoked: "Revoked",
  ambiguous: "Ambiguous",
};

export const VERIFICATION_TONE: Record<VerificationStatus, Tone> = {
  pending: "amber",
  verified: "green",
  expired: "red",
  revoked: "red",
  ambiguous: "amber",
};

export const JOB_STATUS_TONE: Record<JobStatus, Tone> = {
  received: "neutral",
  analyzing: "blue",
  candidate: "blue",
  editing: "blue",
  review: "amber",
  approved: "green",
  scheduled: "green",
  published: "green",
  rejected: "neutral",
  error: "red",
};

export const LOG_TONE: Record<LogLevel, Tone> = {
  debug: "neutral",
  info: "blue",
  warning: "amber",
  error: "red",
};

export const PENDING_JOB_STATUSES: JobStatus[] = [
  "received",
  "analyzing",
  "candidate",
  "editing",
  "review",
  "approved",
  "scheduled",
];

export interface AuthBadge {
  label: string;
  tone: Tone;
}

/** Visible authorization status of a source (derived from its Rights). */
export function authBadge(source: Source): AuthBadge {
  if (source.status === "archived") return { label: "Archived", tone: "neutral" };
  if (source.status === "blocked") return { label: "Blocked", tone: "red" };
  const rights = source.rights;
  if (!rights) return { label: "No rights", tone: "red" };
  if (rights.verification_status === "verified") {
    return rights.is_currently_valid
      ? { label: "Verified and current", tone: "green" }
      : { label: "Expired", tone: "red" };
  }
  return {
    label: VERIFICATION_LABEL[rights.verification_status],
    tone: VERIFICATION_TONE[rights.verification_status],
  };
}

// --- Data loading ---
export function useFetch<T>(loader: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const requestId = useRef(0);

  const reload = useCallback(async () => {
    const id = ++requestId.current;
    setLoading(true);
    try {
      const result = await loaderRef.current();
      if (id === requestId.current) {
        setData(result);
        setError(null);
      }
    } catch (err) {
      if (id === requestId.current) setError(errorMessage(err));
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, []);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => void reload(), deps);

  return { data, error, loading, reload };
}

export function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export const CLIP_STATUS_LABEL: Record<ClipStatus, string> = {
  candidate: "Candidate",
  rendering: "Rendering",
  review: "In review",
  approved: "Approved",
  rejected: "Rejected",
  error: "Error",
};

export const CLIP_STATUS_TONE: Record<ClipStatus, Tone> = {
  candidate: "neutral",
  rendering: "blue",
  review: "amber",
  approved: "green",
  rejected: "neutral",
  error: "red",
};

export function fmtSeconds(value: number): string {
  const minutes = Math.floor(value / 60);
  const seconds = value - minutes * 60;
  return `${minutes}:${seconds.toFixed(1).padStart(4, "0")}`;
}
