import { Check, Eye, Play, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api, apiUrl, errorMessage } from "../api/client";
import { CLIP_STATUSES } from "../api/types";
import type {
  Channel,
  Clip,
  ClipCreate,
  ClipStatus,
  ClipUpdate,
  Job,
  Source,
  Transcript,
} from "../api/types";
import { useNotify } from "../components/notify";
import {
  Badge,
  Button,
  Card,
  DemoTag,
  Empty,
  ErrorBox,
  Field,
  FormActions,
  Loading,
  Modal,
  PageHeader,
  TableWrap,
  inputClass,
  tdClass,
  thClass,
} from "../components/ui";
import { CLIP_STATUS_LABEL, CLIP_STATUS_TONE, emptyToNull, fmtSeconds, useFetch } from "../lib";

const RENDERABLE: ClipStatus[] = ["candidate", "review", "rejected", "error"];
const POLL_MS = 2000;

/** Router state that opens the new-clip form prefilled (used by Transcripts). */
export interface ClipPrefill {
  sourceId: string;
  transcriptId: string;
  start: number;
  end: number;
}

export default function Clips() {
  const notify = useNotify();
  const [status, setStatus] = useState<ClipStatus | "">("");
  const location = useLocation();
  const navigate = useNavigate();
  const [prefill, setPrefill] = useState(
    () => (location.state as { prefill?: ClipPrefill } | null)?.prefill,
  );
  const [creating, setCreating] = useState(prefill !== undefined);
  // Drop the router state so a reload or "back" does not reopen the form.
  useEffect(() => {
    if (location.state) navigate(location.pathname, { replace: true, state: null });
  }, [location, navigate]);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [rendering, setRendering] = useState<string | null>(null);

  const clips = useFetch(() => api.get<Clip[]>("/clips", { status, limit: 500 }), [status]);
  const channels = useFetch(() => api.get<Channel[]>("/channels", { limit: 500 }), []);
  const sources = useFetch(() => api.get<Source[]>("/sources", { limit: 500 }), []);

  // While clips are rendering, refresh the list without reloading the page.
  const anyRendering = clips.data?.some((clip) => clip.status === "rendering") ?? false;
  const reloadClips = clips.reload;
  useEffect(() => {
    if (!anyRendering) return;
    const timer = setInterval(() => void reloadClips(), POLL_MS);
    return () => clearInterval(timer);
  }, [anyRendering, reloadClips]);

  const channelName = (id: string | null) =>
    id ? (channels.data?.find((c) => c.id === id)?.name ?? id.slice(0, 8)) : "—";
  const sourceName = (id: string) => sources.data?.find((s) => s.id === id)?.name ?? id.slice(0, 8);
  const preview = clips.data?.find((clip) => clip.id === previewId) ?? null;

  async function render(clip: Clip) {
    setRendering(clip.id);
    try {
      await api.post<Job>(`/clips/${clip.id}/render`);
      notify.success(`Render of "${clip.title}" enqueued.`);
    } catch (err) {
      notify.error(errorMessage(err));
    } finally {
      setRendering(null);
      await clips.reload();
    }
  }

  return (
    <>
      <PageHeader
        title="Clips"
        description="Vertical 9:16 clip candidates. Every rendered clip goes through human review."
        actions={
          <Button variant="primary" onClick={() => setCreating(true)}>
            <Plus size={14} /> New clip
          </Button>
        }
      />
      <Card>
        <div className="border-b border-slate-800 p-3 sm:max-w-xs">
          <select
            className={inputClass}
            aria-label="Filter by status"
            value={status}
            onChange={(e) => setStatus(e.target.value as ClipStatus | "")}
          >
            <option value="">All statuses</option>
            {CLIP_STATUSES.map((s) => (
              <option key={s} value={s}>
                {CLIP_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {clips.error ? <ErrorBox message={clips.error} onRetry={() => void clips.reload()} /> : null}
        {!clips.data && clips.loading ? <Loading /> : null}
        {clips.data && clips.data.length === 0 ? <Empty>No clips match this filter.</Empty> : null}
        {clips.data && clips.data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Clip</th>
                <th className={thClass}>Range</th>
                <th className={thClass}>Source</th>
                <th className={thClass}>Channel</th>
                <th className={thClass}>Status</th>
                <th className={thClass} />
              </tr>
            </thead>
            <tbody>
              {clips.data.map((clip) => (
                <tr key={clip.id}>
                  <td className={tdClass}>
                    <div className="flex items-center gap-2 font-medium text-slate-100">
                      {clip.title} <DemoTag show={clip.is_demo} />
                    </div>
                    {clip.editorial_reason ? (
                      <div className="max-w-xs text-xs text-slate-500">{clip.editorial_reason}</div>
                    ) : null}
                  </td>
                  <td className={`${tdClass} whitespace-nowrap text-xs text-slate-300`}>
                    {fmtSeconds(clip.start_sec)}–{fmtSeconds(clip.end_sec)}
                    <div className="text-slate-500">{(clip.end_sec - clip.start_sec).toFixed(1)} s</div>
                  </td>
                  <td className={tdClass}>{sourceName(clip.source_id)}</td>
                  <td className={tdClass}>{channelName(clip.channel_id)}</td>
                  <td className={tdClass}>
                    <Badge tone={CLIP_STATUS_TONE[clip.status]}>{CLIP_STATUS_LABEL[clip.status]}</Badge>
                  </td>
                  <td className={`${tdClass} whitespace-nowrap text-right`}>
                    {clip.output_path ? (
                      <Button variant="ghost" onClick={() => setPreviewId(clip.id)}>
                        <Eye size={14} /> Preview
                      </Button>
                    ) : null}
                    {RENDERABLE.includes(clip.status) ? (
                      <Button
                        variant="ghost"
                        disabled={rendering === clip.id}
                        onClick={() => void render(clip)}
                      >
                        <Play size={14} /> {clip.status === "candidate" ? "Render" : "Re-render"}
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        ) : null}
      </Card>

      {creating ? (
        <ClipForm
          channels={channels.data ?? []}
          sources={sources.data ?? []}
          prefill={prefill}
          onClose={() => {
            setCreating(false);
            setPrefill(undefined);
          }}
          onSaved={async () => {
            notify.success("Candidate clip created.");
            setCreating(false);
            setPrefill(undefined);
            await clips.reload();
          }}
        />
      ) : null}
      {preview ? (
        <ClipPreview
          clip={preview}
          onClose={() => setPreviewId(null)}
          onChanged={async () => {
            await clips.reload();
          }}
        />
      ) : null}
    </>
  );
}

function ClipForm({
  channels,
  sources,
  prefill,
  onClose,
  onSaved,
}: {
  channels: Channel[];
  sources: Source[];
  prefill?: ClipPrefill;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [sourceId, setSourceId] = useState(prefill?.sourceId ?? "");
  const [channelId, setChannelId] = useState("");
  const [transcriptId, setTranscriptId] = useState(prefill?.transcriptId ?? "");
  const [title, setTitle] = useState("");
  const [start, setStart] = useState(String(prefill?.start ?? 0));
  const [end, setEnd] = useState(String(prefill?.end ?? 30));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const transcripts = useFetch(
    () =>
      sourceId
        ? api.get<Transcript[]>("/transcripts", { source_id: sourceId, limit: 100 })
        : Promise.resolve([] as Transcript[]),
    [sourceId],
  );

  async function submit(event: FormEvent) {
    event.preventDefault();
    const startSec = Number(start);
    const endSec = Number(end);
    if (!Number.isFinite(startSec) || !Number.isFinite(endSec) || endSec <= startSec) {
      setFormError("The end must be greater than the start (in seconds).");
      return;
    }
    setBusy(true);
    setFormError(null);
    const body: ClipCreate = {
      source_id: sourceId,
      channel_id: channelId || null,
      transcript_id: transcriptId || null,
      title,
      start_sec: startSec,
      end_sec: endSec,
      editorial_reason: emptyToNull(reason),
    };
    try {
      await api.post<Clip>("/clips", body);
      await onSaved();
    } catch (err) {
      setFormError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title="New candidate clip" onClose={onClose} wide>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        {formError ? (
          <div role="alert" className="rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {formError}
          </div>
        ) : null}
        <Field label="Title">
          <input className={inputClass} required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Source">
            <select
              className={inputClass}
              required
              value={sourceId}
              onChange={(e) => {
                setSourceId(e.target.value);
                setTranscriptId("");
              }}
            >
              <option value="">— Choose a source —</option>
              {sources
                .filter((s) => s.status !== "archived")
                .map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
            </select>
          </Field>
          <Field label="Channel (optional)" hint="With a channel, the platform is validated against the rights.">
            <select className={inputClass} value={channelId} onChange={(e) => setChannelId(e.target.value)}>
              <option value="">— No channel —</option>
              {channels
                .filter((c) => c.status !== "archived")
                .map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
            </select>
          </Field>
        </div>
        <Field label="Transcript (optional)" hint="If you choose one, the clip gets burned-in subtitles.">
          <select
            className={inputClass}
            value={transcriptId}
            disabled={!sourceId}
            onChange={(e) => setTranscriptId(e.target.value)}
          >
            <option value="">— No subtitles —</option>
            {(transcripts.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.model_name} · {t.language ?? "?"} · {t.full_text.slice(0, 50)}
              </option>
            ))}
          </select>
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Start (s)">
            <input className={inputClass} type="number" min={0} step={0.1} required value={start} onChange={(e) => setStart(e.target.value)} />
          </Field>
          <Field label="End (s)">
            <input className={inputClass} type="number" min={0} step={0.1} required value={end} onChange={(e) => setEnd(e.target.value)} />
          </Field>
        </div>
        <Field label="Editorial reason">
          <textarea className={inputClass} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <FormActions onCancel={onClose} submitLabel="Create clip" busy={busy} />
      </form>
    </Modal>
  );
}

function ClipPreview({
  clip,
  onClose,
  onChanged,
}: {
  clip: Clip;
  onClose: () => void;
  onChanged: () => Promise<void>;
}) {
  const notify = useNotify();
  const [busy, setBusy] = useState(false);
  const [blocked, setBlocked] = useState<string | null>(null);

  async function decide(next: ClipStatus, message: string) {
    setBusy(true);
    setBlocked(null);
    try {
      const body: ClipUpdate = { status: next };
      await api.patch<Clip>(`/clips/${clip.id}`, body);
      notify.success(message);
      await onChanged();
      onClose();
    } catch (err) {
      setBlocked(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  // The `v` parameter stops the browser from reusing a previous video after re-rendering.
  const src = apiUrl(`/clips/${clip.id}/media?v=${encodeURIComponent(clip.updated_at)}`);

  return (
    <Modal title={clip.title} onClose={onClose}>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={CLIP_STATUS_TONE[clip.status]}>{CLIP_STATUS_LABEL[clip.status]}</Badge>
          <span className="text-xs text-slate-500">
            {fmtSeconds(clip.start_sec)}–{fmtSeconds(clip.end_sec)} · {clip.aspect_ratio}
            {clip.subtitle_path ? " · with subtitles" : ""}
          </span>
        </div>
        <div className="mx-auto aspect-[9/16] max-h-[65vh] overflow-hidden rounded-md border border-slate-800 bg-black">
          <video
            key={src}
            className="h-full w-full object-contain"
            controls
            preload="metadata"
            playsInline
            src={src}
          />
        </div>
        {blocked ? (
          <div role="alert" className="rounded-md border border-amber-700 bg-amber-950/50 px-3 py-2 text-sm text-amber-200">
            <div className="text-xs font-semibold uppercase tracking-wide">Action blocked</div>
            {blocked}
          </div>
        ) : null}
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            variant="danger"
            disabled={busy || clip.status === "rejected"}
            onClick={() => void decide("rejected", "Clip rejected.")}
          >
            <X size={14} /> Reject
          </Button>
          <Button
            variant="primary"
            disabled={busy || clip.status === "approved"}
            onClick={() => void decide("approved", "Clip approved.")}
          >
            <Check size={14} /> Approve
          </Button>
        </div>
        <p className="text-xs text-slate-500">
          Approving requires verified, current rights (and an allowed platform). Publishing stays disabled.
        </p>
      </div>
    </Modal>
  );
}
