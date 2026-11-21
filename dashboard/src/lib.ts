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

// --- Formato ---
export function fmtDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("es", { dateStyle: "short", timeStyle: "short" });
}

export function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

/** datetime-local (hora local) -> ISO con zona (requerido por la API). */
export function localToIso(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** ISO -> valor para <input type="datetime-local">. */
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

// --- Etiquetas ---
export const PLATFORM_LABEL: Record<ChannelPlatform, string> = {
  youtube_shorts: "YouTube Shorts",
  tiktok: "TikTok",
  instagram_reels: "Instagram Reels",
  other: "Otra",
};

export const CHANNEL_STATUS_LABEL: Record<ChannelStatus, string> = {
  active: "Activo",
  paused: "Pausado",
  archived: "Archivado",
};

export const CHANNEL_STATUS_TONE: Record<ChannelStatus, Tone> = {
  active: "green",
  paused: "amber",
  archived: "neutral",
};

export const SOURCE_STATUS_LABEL: Record<SourceStatus, string> = {
  registered: "Registrada",
  verified: "Verificada",
  blocked: "Bloqueada",
  archived: "Archivada",
};

export const VERIFICATION_LABEL: Record<VerificationStatus, string> = {
  pending: "Pendiente",
  verified: "Verificado",
  expired: "Vencido",
  revoked: "Revocado",
  ambiguous: "Ambiguo",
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

/** Estado de autorización visible de una fuente (a partir de su Rights). */
export function authBadge(source: Source): AuthBadge {
  if (source.status === "archived") return { label: "Archivada", tone: "neutral" };
  if (source.status === "blocked") return { label: "Bloqueada", tone: "red" };
  const rights = source.rights;
  if (!rights) return { label: "Sin permiso", tone: "red" };
  if (rights.verification_status === "verified") {
    return rights.is_currently_valid
      ? { label: "Verificado vigente", tone: "green" }
      : { label: "Vencido", tone: "red" };
  }
  return {
    label: VERIFICATION_LABEL[rights.verification_status],
    tone: VERIFICATION_TONE[rights.verification_status],
  };
}

// --- Carga de datos ---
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
  candidate: "Candidato",
  rendering: "Renderizando",
  review: "En revisión",
  approved: "Aprobado",
  rejected: "Rechazado",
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
