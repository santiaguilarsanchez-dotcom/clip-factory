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
  local_file: "Archivo local",
  creator_delivery: "Entrega del creador",
  authorized_url: "URL autorizada",
  demo: "Demo",
};

export default function Sources() {
  const [tab, setTab] = useState<Tab>("sources");
  return (
    <>
      <PageHeader
        title="Sources"
        description="Catálogo de fuentes y autorizaciones (Rights) que las respaldan."
      />
      <div className="mb-4 flex gap-1 border-b border-slate-800" role="tablist">
        {(
          [
            ["sources", "Fuentes"],
            ["rights", "Autorizaciones / Rights"],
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

// ---------------------------------------------------------------- Fuentes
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
      notify.success(`Fuente "${archiving.name}" archivada.`);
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
        title="Fuentes"
        action={
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={14} /> Nueva fuente
          </Button>
        }
      >
        <div className="grid gap-2 border-b border-slate-800 p-3 sm:grid-cols-3">
          <input
            className={inputClass}
            placeholder="Buscar por nombre o creador…"
            aria-label="Buscar fuentes"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <select
            className={inputClass}
            aria-label="Filtrar por tipo"
            value={sourceType}
            onChange={(e) => setSourceType(e.target.value as SourceType | "")}
          >
            <option value="">Todos los tipos</option>
            {SOURCE_TYPES.map((t) => (
              <option key={t} value={t}>
                {SOURCE_TYPE_LABEL[t]}
              </option>
            ))}
          </select>
          <select
            className={inputClass}
            aria-label="Filtrar por estado"
            value={status}
            onChange={(e) => setStatus(e.target.value as SourceStatus | "")}
          >
            <option value="">Todos los estados</option>
            {SOURCE_STATUSES.map((s) => (
              <option key={s} value={s}>
                {SOURCE_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {error ? <ErrorBox message={error} onRetry={() => void reload()} /> : null}
        {!data && loading ? <Loading /> : null}
        {data && data.length === 0 ? <Empty>No hay fuentes con estos filtros.</Empty> : null}
        {data && data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Fuente</th>
                <th className={thClass}>Tipo</th>
                <th className={thClass}>Autorización</th>
                <th className={thClass}>Estado</th>
                <th className={thClass}>Archivo</th>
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
                        <Pencil size={14} /> Editar
                      </Button>
                      {source.status !== "archived" ? (
                        <Button variant="ghost" onClick={() => setArchiving(source)}>
                          <Archive size={14} /> Archivar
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
          title="Archivar fuente"
          message={`¿Archivar "${archiving.name}"? Es un archivado lógico: la fuente no se borra.`}
          confirmLabel="Archivar"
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
        await onSaved(`Fuente "${name}" actualizada.`);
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
        await onSaved(`Fuente "${name}" creada.`);
      }
    } catch (err) {
      setFormError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={source ? "Editar fuente" : "Nueva fuente"} onClose={onClose} wide>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        {formError ? (
          <div role="alert" className="rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {formError}
          </div>
        ) : null}
        <Field label="Nombre">
          <input className={inputClass} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Tipo">
            <select className={inputClass} value={sourceType} onChange={(e) => setSourceType(e.target.value as SourceType)}>
              {SOURCE_TYPES.map((t) => (
                <option key={t} value={t}>
                  {SOURCE_TYPE_LABEL[t]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Creador">
            <input className={inputClass} required maxLength={200} value={creator} onChange={(e) => setCreator(e.target.value)} />
          </Field>
        </div>
        <Field
          label="Ruta de archivo (relativa al storage)"
          hint="Ejemplo: incoming/entrevista.mp4. Si el archivo existe se calcula su SHA-256 y tamaño."
        >
          <input className={inputClass} maxLength={1000} placeholder="incoming/archivo.mp4" value={filePath} onChange={(e) => setFilePath(e.target.value)} />
        </Field>
        <Field label="URL autorizada" hint="Solo http(s).">
          <input className={inputClass} type="url" maxLength={2000} value={allowedUrl} onChange={(e) => setAllowedUrl(e.target.value)} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Autorización (Rights)">
            <select className={inputClass} value={rightsId} onChange={(e) => setRightsId(e.target.value)}>
              <option value="">— Sin permiso asignado —</option>
              {(rights.data ?? []).map((r) => (
                <option key={r.id} value={r.id}>
                  {r.holder_name} · {VERIFICATION_LABEL[r.verification_status]}
                  {r.is_currently_valid ? " (vigente)" : ""}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Estado">
            <select className={inputClass} value={status} onChange={(e) => setStatus(e.target.value as SourceStatus)}>
              {SOURCE_STATUSES.filter((s) => source !== null || s !== "archived").map((s) => (
                <option key={s} value={s}>
                  {SOURCE_STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Descripción">
          <textarea className={inputClass} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <FormActions onCancel={onClose} submitLabel={source ? "Guardar cambios" : "Crear fuente"} busy={busy} />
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
        title="Autorizaciones / Rights"
        action={
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={14} /> Nueva autorización
          </Button>
        }
      >
        <div className="border-b border-slate-800 p-3 sm:max-w-xs">
          <select
            className={inputClass}
            aria-label="Filtrar por verificación"
            value={status}
            onChange={(e) => setStatus(e.target.value as VerificationStatus | "")}
          >
            <option value="">Todos los estados</option>
            {VERIFICATION_STATUSES.map((s) => (
              <option key={s} value={s}>
                {VERIFICATION_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {error ? <ErrorBox message={error} onRetry={() => void reload()} /> : null}
        {!data && loading ? <Loading /> : null}
        {data && data.length === 0 ? <Empty>No hay autorizaciones registradas.</Empty> : null}
        {data && data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Titular</th>
                <th className={thClass}>Evidencia</th>
                <th className={thClass}>Alcance</th>
                <th className={`${thClass} hidden xl:table-cell`}>Plataformas</th>
                <th className={`${thClass} hidden xl:table-cell`}>Comercial</th>
                <th className={thClass}>Vigencia</th>
                <th className={thClass}>Verificación</th>
                <th className={thClass}>Vigente hoy</th>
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
                      <div className="mt-1 text-amber-400/80">Restricciones: {item.restrictions}</div>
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
                        ? "Sí"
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
                      {item.is_currently_valid ? "Sí" : "No"}
                    </Badge>
                  </td>
                  <td className={`${tdClass} text-right`}>
                    <Button variant="ghost" onClick={() => setEditing(item)}>
                      <Pencil size={14} /> Editar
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
        await onSaved(`Autorización de "${holder}" actualizada.`);
      } else {
        await api.post<Rights>("/rights", body);
        await onSaved(`Autorización de "${holder}" creada.`);
      }
    } catch (err) {
      setFormError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={rights ? "Editar autorización" : "Nueva autorización"} onClose={onClose} wide>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        {formError ? (
          <div role="alert" className="rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {formError}
          </div>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Titular">
            <input className={inputClass} required maxLength={200} value={holder} onChange={(e) => setHolder(e.target.value)} />
          </Field>
          <Field label="Referencia de evidencia" hint="Contrato, correo o documento. Sin secretos.">
            <input className={inputClass} required maxLength={500} value={evidence} onChange={(e) => setEvidence(e.target.value)} />
          </Field>
        </div>
        <Field label="Alcance">
          <textarea className={inputClass} required rows={2} value={scope} onChange={(e) => setScope(e.target.value)} />
        </Field>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-slate-400">Plataformas permitidas</legend>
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
          <Field label="Uso comercial">
            <select className={inputClass} value={commercial} onChange={(e) => setCommercial(e.target.value)}>
              <option value="">No especificado</option>
              <option value="true">Permitido</option>
              <option value="false">No permitido</option>
            </select>
          </Field>
          <Field label="Verificación">
            <select className={inputClass} value={verification} onChange={(e) => setVerification(e.target.value as VerificationStatus)}>
              {VERIFICATION_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {VERIFICATION_LABEL[s]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Vigente desde">
            <input className={inputClass} type="datetime-local" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
          </Field>
          <Field label="Vigente hasta">
            <input className={inputClass} type="datetime-local" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
          </Field>
        </div>
        <Field label="Restricciones">
          <textarea className={inputClass} rows={2} value={restrictions} onChange={(e) => setRestrictions(e.target.value)} />
        </Field>
        <FormActions onCancel={onClose} submitLabel={rights ? "Guardar cambios" : "Crear autorización"} busy={busy} />
      </form>
    </Modal>
  );
}
