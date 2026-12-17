import { Archive, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import type { FormEvent } from "react";
import { api, errorMessage } from "../api/client";
import {
  CHANNEL_PLATFORMS,
  SOURCE_STATUSES,
  SOURCE_TYPES,
  VERIFICATION_STATUSES,
} from "../api/types";
import type {
  Rights,
  RightsCreate,
  Source,
  SourceCreate,
  SourceStatus,
  SourceType,
  SourceUpdate,
  VerificationStatus,
} from "../api/types";
import { useNotify } from "../components/notify";
import {
  Badge,
  Button,
  Card,
  ConfirmModal,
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
import {
  PLATFORM_LABEL,
  SOURCE_STATUS_LABEL,
  VERIFICATION_LABEL,
  VERIFICATION_TONE,
  authBadge,
  emptyToNull,
  fmtDate,
  isoToLocal,
  localToIso,
  useDebounced,
  useFetch,
} from "../lib";
import type { ChannelPlatform } from "../api/types";

type Tab = "sources" | "rights";

const SOURCE_TYPE_LABEL: Record<SourceType, string> = {
  local_file: "Local file",
  creator_delivery: "Creator delivery",
  authorized_url: "Authorized URL",
  demo: "Demo",
};

export default function Sources() {
  const [tab, setTab] = useState<Tab>("sources");
  return (
    <>
      <PageHeader
        title="Sources"
        description="Catalog of sources and the authorizations (Rights) that back them."
      />
      <div className="mb-4 flex gap-1 border-b border-slate-800" role="tablist">
        {(
          [
            ["sources", "Sources"],
            ["rights", "Rights"],
          ] as [Tab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${
              tab === id
                ? "border-sky-500 text-white"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "sources" ? <SourcesTab /> : <RightsTab />}
    </>
  );
}

// ---------------------------------------------------------------- Sources
function SourcesTab() {
  const notify = useNotify();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<SourceStatus | "">("");
  const [sourceType, setSourceType] = useState<SourceType | "">("");
  const [editing, setEditing] = useState<Source | "new" | null>(null);
  const [archiving, setArchiving] = useState<Source | null>(null);
  const [busy, setBusy] = useState(false);
  const debouncedQ = useDebounced(q);

  const { data, error, loading, reload } = useFetch(
    () =>
      api.get<Source[]>("/sources", {
        q: debouncedQ,
        status,
        source_type: sourceType,
        limit: 500,
      }),
    [debouncedQ, status, sourceType],
  );

  async function archive() {
    if (!archiving) return;
    setBusy(true);
    try {
      await api.post(`/sources/${archiving.id}/archive`);
      notify.success(`Source "${archiving.name}" archived.`);
      setArchiving(null);
      await reload();
    } catch (err) {
      notify.error(errorMessage(err));
      setArchiving(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Card
        title="Sources"
        action={
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={14} /> New source
          </Button>
        }
      >
        <div className="grid gap-2 border-b border-slate-800 p-3 sm:grid-cols-3">
          <input
            className={inputClass}
            placeholder="Search by name or creator…"
            aria-label="Search sources"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <select
            className={inputClass}
            aria-label="Filter by type"
            value={sourceType}
            onChange={(e) => setSourceType(e.target.value as SourceType | "")}
          >
            <option value="">All types</option>
            {SOURCE_TYPES.map((t) => (
              <option key={t} value={t}>
                {SOURCE_TYPE_LABEL[t]}
              </option>
            ))}
          </select>
          <select
            className={inputClass}
            aria-label="Filter by status"
            value={status}
            onChange={(e) => setStatus(e.target.value as SourceStatus | "")}
          >
            <option value="">All statuses</option>
            {SOURCE_STATUSES.map((s) => (
              <option key={s} value={s}>
                {SOURCE_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {error ? <ErrorBox message={error} onRetry={() => void reload()} /> : null}
        {!data && loading ? <Loading /> : null}
        {data && data.length === 0 ? <Empty>No sources match these filters.</Empty> : null}
        {data && data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Source</th>
                <th className={thClass}>Type</th>
                <th className={thClass}>Authorization</th>
                <th className={thClass}>Status</th>
                <th className={thClass}>File</th>
                <th className={thClass} />
              </tr>
            </thead>
            <tbody>
              {data.map((source) => {
                const badge = authBadge(source);
                return (
                  <tr key={source.id}>
                    <td className={tdClass}>
                      <div className="flex items-center gap-2 font-medium text-slate-100">
                        {source.name} <DemoTag show={source.is_demo} />
                      </div>
                      <div className="text-xs text-slate-500">{source.creator_name}</div>
                    </td>
                    <td className={tdClass}>{SOURCE_TYPE_LABEL[source.source_type]}</td>
                    <td className={tdClass}>
                      <Badge tone={badge.tone}>{badge.label}</Badge>
                      <div className="mt-1 max-w-xs text-xs text-slate-500">
                        {source.effective_authorization.reason}
                      </div>
                    </td>
                    <td className={tdClass}>{SOURCE_STATUS_LABEL[source.status]}</td>
                    <td className={`${tdClass} font-mono text-xs text-slate-400`}>
                      {source.file_path ?? "—"}
                      {source.sha256_checksum ? (
                        <div title={source.sha256_checksum}>
                          sha256 {source.sha256_checksum.slice(0, 12)}…
                        </div>
                      ) : null}
                    </td>
                    <td className={`${tdClass} whitespace-nowrap text-right`}>
                      <Button variant="ghost" onClick={() => setEditing(source)}>
                        <Pencil size={14} /> Edit
                      </Button>
                      {source.status !== "archived" ? (
                        <Button variant="ghost" onClick={() => setArchiving(source)}>
                          <Archive size={14} /> Archive
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        ) : null}
      </Card>

      {editing ? (
        <SourceForm
          source={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={async (message) => {
            notify.success(message);
            setEditing(null);
            await reload();
          }}
        />
      ) : null}
      {archiving ? (
        <ConfirmModal
          title="Archive source"
          message={`Archive "${archiving.name}"? This is a soft archive: the source is not deleted.`}
          confirmLabel="Archive"
          busy={busy}
          onConfirm={() => void archive()}
          onCancel={() => setArchiving(null)}
        />
      ) : null}
    </>
  );
}

function SourceForm({
  source,
  onClose,
  onSaved,
}: {
  source: Source | null;
  onClose: () => void;
  onSaved: (message: string) => Promise<void>;
}) {
  const [name, setName] = useState(source?.name ?? "");
  const [sourceType, setSourceType] = useState<SourceType>(source?.source_type ?? "local_file");
  const [creator, setCreator] = useState(source?.creator_name ?? "");
  const [filePath, setFilePath] = useState(source?.file_path ?? "");
  const [allowedUrl, setAllowedUrl] = useState(source?.allowed_url ?? "");
  const [description, setDescription] = useState(source?.description ?? "");
  const [rightsId, setRightsId] = useState(source?.rights_id ?? "");
  const [status, setStatus] = useState<SourceStatus>(source?.status ?? "registered");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const rights = useFetch(() => api.get<Rights[]>("/rights", { limit: 500 }), []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFormError(null);
    try {
      if (source) {
        const body: SourceUpdate = {
          name,
          source_type: sourceType,
          creator_name: creator,
          file_path: emptyToNull(filePath),
          allowed_url: emptyToNull(allowedUrl),
          description: emptyToNull(description),
          rights_id: rightsId || null,
          status,
        };
        await api.patch<Source>(`/sources/${source.id}`, body);
        await onSaved(`Source "${name}" updated.`);
      } else {
        const body: SourceCreate = {
          name,
          source_type: sourceType,
          creator_name: creator,
          file_path: emptyToNull(filePath),
          allowed_url: emptyToNull(allowedUrl),
          description: emptyToNull(description),
          rights_id: rightsId || null,
          status: status === "archived" ? "registered" : status,
        };
        await api.post<Source>("/sources", body);
        await onSaved(`Source "${name}" created.`);
      }
    } catch (err) {
      setFormError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={source ? "Edit source" : "New source"} onClose={onClose} wide>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        {formError ? (
          <div role="alert" className="rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {formError}
          </div>
        ) : null}
        <Field label="Name">
          <input className={inputClass} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Type">
            <select className={inputClass} value={sourceType} onChange={(e) => setSourceType(e.target.value as SourceType)}>
              {SOURCE_TYPES.map((t) => (
                <option key={t} value={t}>
                  {SOURCE_TYPE_LABEL[t]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Creator">
            <input className={inputClass} required maxLength={200} value={creator} onChange={(e) => setCreator(e.target.value)} />
          </Field>
        </div>
        <Field
          label="File path (relative to storage)"
          hint="Example: incoming/interview.mp4. If the file exists, its SHA-256 and size are computed."
        >
          <input className={inputClass} maxLength={1000} placeholder="incoming/video.mp4" value={filePath} onChange={(e) => setFilePath(e.target.value)} />
        </Field>
        <Field label="Authorized URL" hint="http(s) only.">
          <input className={inputClass} type="url" maxLength={2000} value={allowedUrl} onChange={(e) => setAllowedUrl(e.target.value)} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Authorization (Rights)">
            <select className={inputClass} value={rightsId} onChange={(e) => setRightsId(e.target.value)}>
              <option value="">— No rights assigned —</option>
              {(rights.data ?? []).map((r) => (
                <option key={r.id} value={r.id}>
                  {r.holder_name} · {VERIFICATION_LABEL[r.verification_status]}
                  {r.is_currently_valid ? " (current)" : ""}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Status">
            <select className={inputClass} value={status} onChange={(e) => setStatus(e.target.value as SourceStatus)}>
              {SOURCE_STATUSES.filter((s) => source !== null || s !== "archived").map((s) => (
                <option key={s} value={s}>
                  {SOURCE_STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Description">
          <textarea className={inputClass} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <FormActions onCancel={onClose} submitLabel={source ? "Save changes" : "Create source"} busy={busy} />
      </form>
    </Modal>
  );
}

// ---------------------------------------------------------------- Rights
function RightsTab() {
  const notify = useNotify();
  const [status, setStatus] = useState<VerificationStatus | "">("");
  const [editing, setEditing] = useState<Rights | "new" | null>(null);
  const { data, error, loading, reload } = useFetch(
    () => api.get<Rights[]>("/rights", { verification_status: status, limit: 500 }),
    [status],
  );

  return (
    <>
      <Card
        title="Rights"
        action={
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={14} /> New authorization
          </Button>
        }
      >
        <div className="border-b border-slate-800 p-3 sm:max-w-xs">
          <select
            className={inputClass}
            aria-label="Filter by verification"
            value={status}
            onChange={(e) => setStatus(e.target.value as VerificationStatus | "")}
          >
            <option value="">All statuses</option>
            {VERIFICATION_STATUSES.map((s) => (
              <option key={s} value={s}>
                {VERIFICATION_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {error ? <ErrorBox message={error} onRetry={() => void reload()} /> : null}
        {!data && loading ? <Loading /> : null}
        {data && data.length === 0 ? <Empty>No authorizations registered.</Empty> : null}
        {data && data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Holder</th>
                <th className={thClass}>Evidence</th>
                <th className={thClass}>Scope</th>
                <th className={`${thClass} hidden xl:table-cell`}>Platforms</th>
                <th className={`${thClass} hidden xl:table-cell`}>Commercial</th>
                <th className={thClass}>Validity</th>
                <th className={thClass}>Verification</th>
                <th className={thClass}>Valid today</th>
                <th className={thClass} />
              </tr>
            </thead>
            <tbody>
              {data.map((item) => (
                <tr key={item.id}>
                  <td className={tdClass}>
                    <div className="flex items-center gap-2 font-medium text-slate-100">
                      {item.holder_name} <DemoTag show={item.is_demo} />
                    </div>
                  </td>
                  <td className={`${tdClass} max-w-[12rem] break-words text-xs text-slate-400`}>
                    {item.evidence_ref}
                  </td>
                  <td className={`${tdClass} max-w-[16rem] text-xs`}>
                    {item.scope}
                    {item.restrictions ? (
                      <div className="mt-1 text-amber-400/80">Restrictions: {item.restrictions}</div>
                    ) : null}
                  </td>
                  <td className={`${tdClass} hidden text-xs xl:table-cell`}>
                    {item.allowed_platforms.length
                      ? item.allowed_platforms
                          .map((p) => PLATFORM_LABEL[p as ChannelPlatform] ?? p)
                          .join(", ")
                      : "—"}
                  </td>
                  <td className={`${tdClass} hidden xl:table-cell`}>
                    {item.commercial_use_allowed === null
                      ? "—"
                      : item.commercial_use_allowed
                        ? "Yes"
                        : "No"}
                  </td>
                  <td className={`${tdClass} whitespace-nowrap text-xs text-slate-400`}>
                    {fmtDate(item.valid_from)} →<br />
                    {fmtDate(item.valid_until)}
                  </td>
                  <td className={tdClass}>
                    <Badge tone={VERIFICATION_TONE[item.verification_status]}>
                      {VERIFICATION_LABEL[item.verification_status]}
                    </Badge>
                  </td>
                  <td className={tdClass}>
                    <Badge tone={item.is_currently_valid ? "green" : "red"}>
                      {item.is_currently_valid ? "Yes" : "No"}
                    </Badge>
                  </td>
                  <td className={`${tdClass} text-right`}>
                    <Button variant="ghost" onClick={() => setEditing(item)}>
                      <Pencil size={14} /> Edit
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        ) : null}
      </Card>
      {editing ? (
        <RightsForm
          rights={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={async (message) => {
            notify.success(message);
            setEditing(null);
            await reload();
          }}
        />
      ) : null}
    </>
  );
}

function RightsForm({
  rights,
  onClose,
  onSaved,
}: {
  rights: Rights | null;
  onClose: () => void;
  onSaved: (message: string) => Promise<void>;
}) {
  const [holder, setHolder] = useState(rights?.holder_name ?? "");
  const [evidence, setEvidence] = useState(rights?.evidence_ref ?? "");
  const [scope, setScope] = useState(rights?.scope ?? "");
  const [platforms, setPlatforms] = useState<string[]>(rights?.allowed_platforms ?? []);
  const [commercial, setCommercial] = useState(
    rights?.commercial_use_allowed == null ? "" : String(rights.commercial_use_allowed),
  );
  const [restrictions, setRestrictions] = useState(rights?.restrictions ?? "");
  const [validFrom, setValidFrom] = useState(isoToLocal(rights?.valid_from ?? null));
  const [validUntil, setValidUntil] = useState(isoToLocal(rights?.valid_until ?? null));
  const [verification, setVerification] = useState<VerificationStatus>(
    rights?.verification_status ?? "pending",
  );
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  function togglePlatform(platform: string) {
    setPlatforms((current) =>
      current.includes(platform) ? current.filter((p) => p !== platform) : [...current, platform],
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFormError(null);
    const body: RightsCreate = {
      holder_name: holder,
      evidence_ref: evidence,
      scope,
      allowed_platforms: platforms,
      commercial_use_allowed: commercial === "" ? null : commercial === "true",
      restrictions: emptyToNull(restrictions),
      valid_from: localToIso(validFrom),
      valid_until: localToIso(validUntil),
      verification_status: verification,
    };
    try {
      if (rights) {
        await api.patch<Rights>(`/rights/${rights.id}`, body);
        await onSaved(`Authorization for "${holder}" updated.`);
      } else {
        await api.post<Rights>("/rights", body);
        await onSaved(`Authorization for "${holder}" created.`);
      }
    } catch (err) {
      setFormError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={rights ? "Edit authorization" : "New authorization"} onClose={onClose} wide>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        {formError ? (
          <div role="alert" className="rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {formError}
          </div>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Holder">
            <input className={inputClass} required maxLength={200} value={holder} onChange={(e) => setHolder(e.target.value)} />
          </Field>
          <Field label="Evidence reference" hint="Contract, email or document. No secrets.">
            <input className={inputClass} required maxLength={500} value={evidence} onChange={(e) => setEvidence(e.target.value)} />
          </Field>
        </div>
        <Field label="Scope">
          <textarea className={inputClass} required rows={2} value={scope} onChange={(e) => setScope(e.target.value)} />
        </Field>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-slate-400">Allowed platforms</legend>
          <div className="flex flex-wrap gap-3">
            {CHANNEL_PLATFORMS.map((platform) => (
              <label key={platform} className="flex items-center gap-1.5 text-sm">
                <input
                  type="checkbox"
                  checked={platforms.includes(platform)}
                  onChange={() => togglePlatform(platform)}
                />
                {PLATFORM_LABEL[platform]}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Commercial use">
            <select className={inputClass} value={commercial} onChange={(e) => setCommercial(e.target.value)}>
              <option value="">Not specified</option>
              <option value="true">Allowed</option>
              <option value="false">Not allowed</option>
            </select>
          </Field>
          <Field label="Verification">
            <select className={inputClass} value={verification} onChange={(e) => setVerification(e.target.value as VerificationStatus)}>
              {VERIFICATION_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {VERIFICATION_LABEL[s]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Valid from">
            <input className={inputClass} type="datetime-local" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
          </Field>
          <Field label="Valid until">
            <input className={inputClass} type="datetime-local" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
          </Field>
        </div>
        <Field label="Restrictions">
          <textarea className={inputClass} rows={2} value={restrictions} onChange={(e) => setRestrictions(e.target.value)} />
        </Field>
        <FormActions onCancel={onClose} submitLabel={rights ? "Save changes" : "Create authorization"} busy={busy} />
      </form>
    </Modal>
  );
}
