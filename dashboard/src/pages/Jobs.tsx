import { Play, Plus } from "lucide-react";
import { useState } from "react";
import type { FormEvent } from "react";
import { api, errorMessage } from "../api/client";
import { JOB_STATUSES, JOB_TYPES } from "../api/types";
import type {
  Channel,
  Job,
  JobCreate,
  JobStatus,
  JobStatusUpdate,
  JobType,
  Source,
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
import { JOB_STATUS_TONE, fmtDate, useFetch } from "../lib";

export default function Jobs() {
  const notify = useNotify();
  const [status, setStatus] = useState<JobStatus | "">("");
  const [creating, setCreating] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const jobs = useFetch(() => api.get<Job[]>("/jobs", { status, limit: 500 }), [status]);
  const channels = useFetch(() => api.get<Channel[]>("/channels", { limit: 500 }), []);
  const sources = useFetch(() => api.get<Source[]>("/sources", { limit: 500 }), []);

  const channelName = (id: string | null) =>
    id ? (channels.data?.find((c) => c.id === id)?.name ?? id.slice(0, 8)) : "—";
  const sourceName = (id: string | null) =>
    id ? (sources.data?.find((s) => s.id === id)?.name ?? id.slice(0, 8)) : "—";
  const selected = jobs.data?.find((j) => j.id === selectedId) ?? null;

  return (
    <>
      <PageHeader
        title="Jobs"
        description="Processing jobs. Real publishing is disabled by design."
        actions={
          <Button variant="primary" onClick={() => setCreating(true)}>
            <Plus size={14} /> New test job
          </Button>
        }
      />
      <Card>
        <div className="border-b border-slate-800 p-3 sm:max-w-xs">
          <select
            className={inputClass}
            aria-label="Filter by status"
            value={status}
            onChange={(e) => setStatus(e.target.value as JobStatus | "")}
          >
            <option value="">All statuses</option>
            {JOB_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        {jobs.error ? <ErrorBox message={jobs.error} onRetry={() => void jobs.reload()} /> : null}
        {!jobs.data && jobs.loading ? <Loading /> : null}
        {jobs.data && jobs.data.length === 0 ? <Empty>No jobs match this filter.</Empty> : null}
        {jobs.data && jobs.data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>ID</th>
                <th className={thClass}>Type</th>
                <th className={thClass}>Status</th>
                <th className={thClass}>Progress</th>
                <th className={thClass}>Channel</th>
                <th className={thClass}>Source</th>
                <th className={`${thClass} hidden xl:table-cell`}>Created</th>
              </tr>
            </thead>
            <tbody>
              {jobs.data.map((job) => (
                <tr
                  key={job.id}
                  className="cursor-pointer hover:bg-slate-800/40"
                  onClick={() => setSelectedId(job.id)}
                >
                  <td className={tdClass}>
                    <button
                      type="button"
                      className="flex items-center gap-2 font-mono text-xs text-sky-400 hover:underline"
                      onClick={() => setSelectedId(job.id)}
                    >
                      {job.id.slice(0, 8)} <DemoTag show={job.is_demo} />
                    </button>
                  </td>
                  <td className={tdClass}>{job.job_type}</td>
                  <td className={tdClass}>
                    <Badge tone={JOB_STATUS_TONE[job.status]}>{job.status}</Badge>
                    {job.error_message ? (
                      <div className="mt-1 max-w-xs truncate text-xs text-red-400" title={job.error_message}>
                        {job.error_message}
                      </div>
                    ) : null}
                  </td>
                  <td className={tdClass}>
                    <ProgressBar value={job.progress} />
                  </td>
                  <td className={tdClass}>{channelName(job.channel_id)}</td>
                  <td className={tdClass}>{sourceName(job.source_id)}</td>
                  <td className={`${tdClass} hidden whitespace-nowrap text-slate-400 xl:table-cell`}>
                    {fmtDate(job.created_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        ) : null}
      </Card>

      {creating ? (
        <JobForm
          channels={channels.data ?? []}
          sources={sources.data ?? []}
          onClose={() => setCreating(false)}
          onSaved={async () => {
            notify.success("Test job created.");
            setCreating(false);
            await jobs.reload();
          }}
        />
      ) : null}
      {selected ? (
        <JobDetail
          job={selected}
          channelName={channelName(selected.channel_id)}
          sourceName={sourceName(selected.source_id)}
          onClose={() => setSelectedId(null)}
          onChanged={async () => {
            await jobs.reload();
          }}
        />
      ) : null}
    </>
  );
}

function ProgressBar({ value }: { value: number }) {
  return (
    <div className="flex items-center gap-2" title={`${value}%`}>
      <div className="h-1.5 w-24 overflow-hidden rounded bg-slate-800">
        <div className="h-full bg-sky-500" style={{ width: `${value}%` }} />
      </div>
      <span className="text-xs text-slate-400">{value}%</span>
    </div>
  );
}

function JobForm({
  channels,
  sources,
  onClose,
  onSaved,
}: {
  channels: Channel[];
  sources: Source[];
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [jobType, setJobType] = useState<JobType>("demo_pipeline");
  const [priority, setPriority] = useState(5);
  const [channelId, setChannelId] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFormError(null);
    const body: JobCreate = {
      job_type: jobType,
      priority,
      channel_id: channelId || null,
      source_id: sourceId || null,
    };
    try {
      await api.post<Job>("/jobs", body);
      await onSaved();
    } catch (err) {
      setFormError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title="New test job" onClose={onClose}>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        {formError ? (
          <div role="alert" className="rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {formError}
          </div>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Type">
            <select className={inputClass} value={jobType} onChange={(e) => setJobType(e.target.value as JobType)}>
              {JOB_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Priority (1-10)">
            <input className={inputClass} type="number" min={1} max={10} value={priority} onChange={(e) => setPriority(Number(e.target.value))} />
          </Field>
        </div>
        <Field label="Channel">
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
        <Field label="Source" hint="Jobs with a source need verified, current Rights to advance.">
          <select className={inputClass} value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
            <option value="">— No source —</option>
            {sources
              .filter((s) => s.status !== "archived")
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
          </select>
        </Field>
        <FormActions onCancel={onClose} submitLabel="Create job" busy={busy} />
      </form>
    </Modal>
  );
}

function JobDetail({
  job,
  channelName,
  sourceName,
  onClose,
  onChanged,
}: {
  job: Job;
  channelName: string;
  sourceName: string;
  onClose: () => void;
  onChanged: () => Promise<void>;
}) {
  const notify = useNotify();
  const [target, setTarget] = useState<JobStatus>("analyzing");
  const [progress, setProgress] = useState("");
  const [errorText, setErrorText] = useState("");
  const [busy, setBusy] = useState(false);
  const [blocked, setBlocked] = useState<{ status: number; message: string } | null>(null);

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    setBlocked(null);
    try {
      await action();
      notify.success(success);
    } catch (err) {
      const status = (err as { status?: number }).status ?? 0;
      setBlocked({ status, message: errorMessage(err) });
    } finally {
      setBusy(false);
      await onChanged();
    }
  }

  function applyTransition() {
    const body: JobStatusUpdate = { status: target };
    if (progress !== "") body.progress = Number(progress);
    if (target === "error" && errorText.trim()) body.error_message = errorText.trim();
    void run(
      () => api.patch<Job>(`/jobs/${job.id}/status`, body),
      `Status changed to "${target}".`,
    );
  }

  function simulate() {
    void run(
      () => api.post<Job>(`/jobs/${job.id}/simulate`),
      "Safe simulation started (no FFmpeg or external services).",
    );
  }

  const rows: [string, string][] = [
    ["Type", job.job_type],
    ["Priority", String(job.priority)],
    ["Channel", channelName],
    ["Source", sourceName],
    ["Created", fmtDate(job.created_at)],
    ["Updated", fmtDate(job.updated_at)],
    ["Started", fmtDate(job.started_at)],
    ["Completed", fmtDate(job.completed_at)],
  ];

  return (
    <Modal title={`Job ${job.id.slice(0, 8)}`} onClose={onClose} wide>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <Badge tone={JOB_STATUS_TONE[job.status]}>{job.status}</Badge>
          <DemoTag show={job.is_demo} />
          <ProgressBar value={job.progress} />
        </div>

        {job.error_message ? (
          <div role="alert" className="rounded-md border border-red-800 bg-red-950/50 px-3 py-2 text-sm text-red-200">
            <div className="text-xs font-semibold uppercase tracking-wide text-red-400">Job error</div>
            {job.error_message}
          </div>
        ) : null}

        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          {rows.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-slate-500">{label}</dt>
              <dd className="text-slate-200">{value}</dd>
            </div>
          ))}
        </dl>

        <div className="grid gap-3 sm:grid-cols-2">
          <PayloadBox title="input_payload" value={job.input_payload} />
          <PayloadBox title="output_payload" value={job.output_payload} />
        </div>

        <div className="rounded-md border border-slate-800 p-3">
          <div className="mb-2 text-sm font-semibold text-slate-200">Actions</div>
          {blocked ? (
            <div
              role="alert"
              className={`mb-3 rounded-md border px-3 py-2 text-sm ${
                blocked.status === 409
                  ? "border-amber-700 bg-amber-950/50 text-amber-200"
                  : "border-red-900 bg-red-950/40 text-red-300"
              }`}
            >
              <div className="text-xs font-semibold uppercase tracking-wide">
                {blocked.status === 409 ? "Action blocked (409 Conflict)" : `Error ${blocked.status || ""}`}
              </div>
              {blocked.message}
            </div>
          ) : null}
          <div className="mb-3">
            <Button onClick={simulate} disabled={busy || job.status !== "received"}>
              <Play size={14} /> Simulate
            </Button>
            {job.status !== "received" ? (
              <span className="ml-2 text-xs text-slate-500">Only available in status received.</span>
            ) : null}
          </div>
          <div className="grid gap-2 sm:grid-cols-[1fr_6rem_auto]">
            <select
              className={inputClass}
              aria-label="New status"
              value={target}
              onChange={(e) => setTarget(e.target.value as JobStatus)}
            >
              {JOB_STATUSES.filter((s) => s !== job.status).map((s) => (
                <option key={s} value={s}>
                  {s}
                  {s === "published" ? " (blocked: publishing is disabled)" : ""}
                </option>
              ))}
            </select>
            <input
              className={inputClass}
              type="number"
              min={0}
              max={100}
              placeholder="% prog."
              aria-label="Progress"
              value={progress}
              onChange={(e) => setProgress(e.target.value)}
            />
            <Button variant="primary" onClick={applyTransition} disabled={busy}>
              Change status
            </Button>
          </div>
          {target === "error" ? (
            <input
              className={`${inputClass} mt-2`}
              placeholder="Error message"
              aria-label="Error message"
              value={errorText}
              onChange={(e) => setErrorText(e.target.value)}
            />
          ) : null}
        </div>
      </div>
    </Modal>
  );
}

function PayloadBox({ title, value }: { title: string; value: Record<string, unknown> }) {
  return (
    <div>
      <div className="mb-1 text-xs text-slate-500">{title}</div>
      <pre className="max-h-40 overflow-auto rounded-md border border-slate-800 bg-slate-950 p-2 text-xs text-slate-300">
        {JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}
