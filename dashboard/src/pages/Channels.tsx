import { Archive, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import type { FormEvent } from "react";
import { api, errorMessage } from "../api/client";
import { CHANNEL_PLATFORMS, CHANNEL_STATUSES } from "../api/types";
import type {
  Channel,
  ChannelCreate,
  ChannelPlatform,
  ChannelStatus,
  ChannelUpdate,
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
  CHANNEL_STATUS_LABEL,
  CHANNEL_STATUS_TONE,
  PLATFORM_LABEL,
  emptyToNull,
  fmtDate,
  useDebounced,
  useFetch,
} from "../lib";

export default function Channels() {
  const notify = useNotify();
  const [q, setQ] = useState("");
  const [platform, setPlatform] = useState<ChannelPlatform | "">("");
  const [status, setStatus] = useState<ChannelStatus | "">("");
  const [editing, setEditing] = useState<Channel | "new" | null>(null);
  const [archiving, setArchiving] = useState<Channel | null>(null);
  const [busy, setBusy] = useState(false);
  const debouncedQ = useDebounced(q);

  const { data, error, loading, reload } = useFetch(
    () => api.get<Channel[]>("/channels", { q: debouncedQ, platform, status, limit: 500 }),
    [debouncedQ, platform, status],
  );

  async function archive() {
    if (!archiving) return;
    setBusy(true);
    try {
      await api.post(`/channels/${archiving.id}/archive`);
      notify.success(`Canal "${archiving.name}" archivado.`);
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
      <PageHeader
        title="Channels"
        description="Canales de destino y su configuración editorial."
        actions={
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={14} /> Nuevo canal
          </Button>
        }
      />
      <Card>
        <div className="grid gap-2 border-b border-slate-800 p-3 sm:grid-cols-3">
          <input
            className={inputClass}
            placeholder="Buscar por nombre, slug o temática…"
            aria-label="Buscar canales"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <select
            className={inputClass}
            aria-label="Filtrar por plataforma"
            value={platform}
            onChange={(e) => setPlatform(e.target.value as ChannelPlatform | "")}
          >
            <option value="">Todas las plataformas</option>
            {CHANNEL_PLATFORMS.map((p) => (
              <option key={p} value={p}>
                {PLATFORM_LABEL[p]}
              </option>
            ))}
          </select>
          <select
            className={inputClass}
            aria-label="Filtrar por estado"
            value={status}
            onChange={(e) => setStatus(e.target.value as ChannelStatus | "")}
          >
            <option value="">Todos los estados</option>
            {CHANNEL_STATUSES.map((s) => (
              <option key={s} value={s}>
                {CHANNEL_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {error ? <ErrorBox message={error} onRetry={() => void reload()} /> : null}
        {!data && loading ? <Loading /> : null}
        {data && data.length === 0 ? <Empty>No hay canales con estos filtros.</Empty> : null}
        {data && data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Canal</th>
                <th className={thClass}>Plataforma</th>
                <th className={thClass}>Temática</th>
                <th className={thClass}>Idioma</th>
                <th className={thClass}>Estado</th>
                <th className={`${thClass} hidden xl:table-cell`}>Creado</th>
                <th className={thClass} />
              </tr>
            </thead>
            <tbody>
              {data.map((channel) => (
                <tr key={channel.id}>
                  <td className={tdClass}>
                    <div className="flex items-center gap-2 font-medium text-slate-100">
                      {channel.name} <DemoTag show={channel.is_demo} />
                    </div>
                    <div className="font-mono text-xs text-slate-500">{channel.slug}</div>
                  </td>
                  <td className={tdClass}>{PLATFORM_LABEL[channel.platform]}</td>
                  <td className={tdClass}>{channel.topic}</td>
                  <td className={tdClass}>{channel.language}</td>
                  <td className={tdClass}>
                    <Badge tone={CHANNEL_STATUS_TONE[channel.status]}>
                      {CHANNEL_STATUS_LABEL[channel.status]}
                    </Badge>
                  </td>
                  <td className={`${tdClass} hidden whitespace-nowrap text-slate-400 xl:table-cell`}>
                    {fmtDate(channel.created_at)}
                  </td>
                  <td className={`${tdClass} whitespace-nowrap text-right`}>
                    <Button variant="ghost" onClick={() => setEditing(channel)}>
                      <Pencil size={14} /> Editar
                    </Button>
                    {channel.status !== "archived" ? (
                      <Button variant="ghost" onClick={() => setArchiving(channel)}>
                        <Archive size={14} /> Archivar
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        ) : null}
      </Card>

      {editing ? (
        <ChannelForm
          channel={editing === "new" ? null : editing}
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
          title="Archivar canal"
          message={`¿Archivar "${archiving.name}"? El canal dejará de estar activo (archivado lógico, no se borra).`}
          confirmLabel="Archivar"
          busy={busy}
          onConfirm={() => void archive()}
          onCancel={() => setArchiving(null)}
        />
      ) : null}
    </>
  );
}

function ChannelForm({
  channel,
  onClose,
  onSaved,
}: {
  channel: Channel | null;
  onClose: () => void;
  onSaved: (message: string) => Promise<void>;
}) {
  const [name, setName] = useState(channel?.name ?? "");
  const [slug, setSlug] = useState(channel?.slug ?? "");
  const [platform, setPlatform] = useState<ChannelPlatform>(channel?.platform ?? "youtube_shorts");
  const [topic, setTopic] = useState(channel?.topic ?? "");
  const [language, setLanguage] = useState(channel?.language ?? "es");
  const [status, setStatus] = useState<ChannelStatus>(channel?.status ?? "active");
  const [notes, setNotes] = useState(channel?.notes ?? "");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFormError(null);
    try {
      if (channel) {
        const body: ChannelUpdate = {
          name,
          platform,
          topic,
          language,
          notes: emptyToNull(notes),
        };
        if (channel.status !== "archived") body.status = status;
        await api.patch<Channel>(`/channels/${channel.id}`, body);
        await onSaved(`Canal "${name}" actualizado.`);
      } else {
        const body: ChannelCreate = {
          name,
          platform,
          topic,
          language,
          status,
          notes: emptyToNull(notes),
        };
        if (slug.trim()) body.slug = slug.trim();
        await api.post<Channel>("/channels", body);
        await onSaved(`Canal "${name}" creado.`);
      }
    } catch (err) {
      setFormError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={channel ? "Editar canal" : "Nuevo canal"} onClose={onClose}>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        {formError ? (
          <div role="alert" className="rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {formError}
          </div>
        ) : null}
        <Field label="Nombre">
          <input className={inputClass} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field
          label="Slug"
          hint={channel ? "El slug no se puede cambiar." : "Opcional: se genera desde el nombre. Solo a-z, 0-9 y guiones."}
        >
          <input
            className={inputClass}
            disabled={channel !== null}
            pattern="[a-z0-9]+(-[a-z0-9]+)*"
            maxLength={120}
            value={slug}
            onChange={(e) => setSlug(e.target.value)}
          />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Plataforma">
            <select className={inputClass} value={platform} onChange={(e) => setPlatform(e.target.value as ChannelPlatform)}>
              {CHANNEL_PLATFORMS.map((p) => (
                <option key={p} value={p}>
                  {PLATFORM_LABEL[p]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Idioma">
            <input className={inputClass} required minLength={2} maxLength={10} value={language} onChange={(e) => setLanguage(e.target.value)} />
          </Field>
        </div>
        <Field label="Temática">
          <input className={inputClass} required maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} />
        </Field>
        {channel?.status !== "archived" ? (
          <Field label="Estado">
            <select className={inputClass} value={status} onChange={(e) => setStatus(e.target.value as ChannelStatus)}>
              <option value="active">{CHANNEL_STATUS_LABEL.active}</option>
              <option value="paused">{CHANNEL_STATUS_LABEL.paused}</option>
            </select>
          </Field>
        ) : null}
        <Field label="Notas">
          <textarea className={inputClass} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <FormActions onCancel={onClose} submitLabel={channel ? "Guardar cambios" : "Crear canal"} busy={busy} />
      </form>
    </Modal>
  );
}
