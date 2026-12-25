import { Copy, Scissors } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Source, Transcript, TranscriptSegment } from "../api/types";
import { useNotify } from "../components/notify";
import {
  Badge,
  Button,
  Card,
  DemoTag,
  Empty,
  ErrorBox,
  Loading,
  PageHeader,
  inputClass,
} from "../components/ui";
import { fmtDate, fmtTimestamp, useFetch } from "../lib";
import type { ClipPrefill } from "./Clips";

export default function Transcripts() {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // shortcut: the list endpoint returns every segment; add a summary endpoint if this gets slow.
  const transcripts = useFetch(() => api.get<Transcript[]>("/transcripts", { limit: 500 }), []);
  const sources = useFetch(() => api.get<Source[]>("/sources", { limit: 500 }), []);

  const sourceName = (id: string) => sources.data?.find((s) => s.id === id)?.name ?? id.slice(0, 8);
  const selected = transcripts.data?.find((t) => t.id === selectedId) ?? null;

  return (
    <>
      <PageHeader
        title="Transcripts"
        description="Speech-to-text results with a timestamped segment timeline."
        actions={<Button onClick={() => void transcripts.reload()}>Refresh</Button>}
      />
      {transcripts.error ? (
        <ErrorBox message={transcripts.error} onRetry={() => void transcripts.reload()} />
      ) : null}
      {!transcripts.data && transcripts.loading ? <Loading /> : null}
      {transcripts.data && transcripts.data.length === 0 ? (
        <Card>
          <Empty>No transcripts yet. They appear here once a source has been transcribed.</Empty>
        </Card>
      ) : null}
      {transcripts.data && transcripts.data.length > 0 ? (
        <div className="grid items-start gap-4 lg:grid-cols-[20rem_minmax(0,1fr)]">
          <Card>
            <ul className="max-h-[75vh] divide-y divide-slate-800 overflow-y-auto">
              {transcripts.data.map((t) => (
                <li key={t.id}>
                  <button
                    type="button"
                    aria-current={t.id === selectedId}
                    onClick={() => setSelectedId(t.id)}
                    className={`w-full px-4 py-3 text-left ${
                      t.id === selectedId ? "bg-slate-800" : "hover:bg-slate-800/60"
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-100">
                      {sourceName(t.source_id)} <DemoTag show={t.is_demo} />
                      {t.status !== "completed" ? (
                        <Badge tone={t.status === "failed" ? "red" : "amber"}>
                          {t.status === "failed" ? "Failed" : "Pending"}
                        </Badge>
                      ) : null}
                    </div>
                    <div className="mt-1 text-xs text-slate-400">
                      Language: {t.language ?? "unknown"} · Model: {t.model_name}
                    </div>
                    <div className="text-xs text-slate-500">
                      {t.segments.length} {t.segments.length === 1 ? "segment" : "segments"} ·{" "}
                      {fmtDate(t.created_at)}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
          {selected ? (
            <Detail key={selected.id} transcript={selected} title={sourceName(selected.source_id)} />
          ) : (
            <Card>
              <Empty>Select a transcript to see its timeline.</Empty>
            </Card>
          )}
        </div>
      ) : null}
    </>
  );
}

function Detail({ transcript, title }: { transcript: Transcript; title: string }) {
  const notify = useNotify();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const segments = transcript.segments.filter((s) => s.text.toLowerCase().includes(needle));

  async function copy(text: string, message: string) {
    try {
      await navigator.clipboard.writeText(text);
      notify.success(message);
    } catch {
      notify.error("Could not access the clipboard.");
    }
  }

  // Rounded outwards to 0.1 s, the step of the clip form.
  const range = (s: TranscriptSegment) => ({
    start: Math.floor(s.start * 10) / 10,
    end: Math.ceil(s.end * 10) / 10,
  });

  function createClip(segment: TranscriptSegment) {
    const prefill: ClipPrefill = {
      sourceId: transcript.source_id,
      transcriptId: transcript.id,
      ...range(segment),
    };
    navigate("/clips", { state: { prefill } });
  }

  return (
    <Card
      title={title}
      action={
        <Button onClick={() => void copy(transcript.full_text, "Full transcript copied.")}>
          <Copy size={14} /> Copy full text
        </Button>
      }
    >
      <div className="border-b border-slate-800 p-3">
        <input
          type="search"
          className={inputClass}
          aria-label="Search segments"
          placeholder="Search segments…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="mt-1 text-xs text-slate-500" aria-live="polite">
          {segments.length} of {transcript.segments.length} segments
        </div>
      </div>
      {transcript.segments.length === 0 ? (
        <div className="whitespace-pre-wrap px-4 py-3 text-sm text-slate-300">
          {transcript.full_text}
        </div>
      ) : segments.length === 0 ? (
        <Empty>No segments match your search.</Empty>
      ) : (
        <ol className="max-h-[65vh] divide-y divide-slate-800/70 overflow-y-auto">
          {segments.map((segment, index) => {
            const at = fmtTimestamp(segment.start);
            const { start, end } = range(segment);
            return (
              <li key={index} className="flex flex-wrap items-start gap-3 px-4 py-2.5">
                <span className="w-32 shrink-0 font-mono text-xs leading-5 text-sky-400">
                  {at} – {fmtTimestamp(segment.end)}
                </span>
                <p className="min-w-48 flex-1 text-sm text-slate-200">{segment.text}</p>
                <span className="flex gap-1">
                  <Button
                    variant="ghost"
                    aria-label={`Copy range of segment at ${at}`}
                    onClick={() =>
                      void copy(`start_sec=${start} end_sec=${end}`, `Range ${start}–${end} s copied.`)
                    }
                  >
                    <Copy size={14} /> Range
                  </Button>
                  <Button
                    variant="ghost"
                    aria-label={`Create clip from segment at ${at}`}
                    onClick={() => createClip(segment)}
                  >
                    <Scissors size={14} /> Clip
                  </Button>
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </Card>
  );
}
