import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { LOG_LEVELS } from "../api/types";
import type { Health, LogLevel, SystemLog } from "../api/types";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorBox,
  Loading,
  PageHeader,
  TableWrap,
  inputClass,
  tdClass,
  thClass,
} from "../components/ui";
import { LOG_TONE, fmtDate, useDebounced, useFetch } from "../lib";

export default function SystemStatus() {
  const [level, setLevel] = useState<LogLevel | "">("");
  const [component, setComponent] = useState("");
  const debouncedComponent = useDebounced(component);

  const health = useFetch(() => api.get<Health>("/health"), []);
  const logs = useFetch(
    () => api.get<SystemLog[]>("/logs", { level, component: debouncedComponent.trim(), limit: 200 }),
    [level, debouncedComponent],
  );

  const checks = health.data?.checks;
  const folders = checks?.storage.directories ?? {};
  const items: { label: string; ok: boolean; detail?: string }[] = checks
    ? [
        { label: "API", ok: true, detail: `v${health.data?.version} · ${health.data?.environment}` },
        { label: "PostgreSQL", ok: checks.database.status === "ok", detail: checks.database.detail },
        { label: "Redis", ok: checks.redis.status === "ok", detail: checks.redis.detail },
        { label: "Storage", ok: checks.storage.status === "ok", detail: checks.storage.detail },
      ]
    : [];

  function refresh() {
    void health.reload();
    void logs.reload();
  }

  return (
    <>
      <PageHeader
        title="System Status"
        description="Estado en vivo de los servicios y registro de auditoría."
        actions={
          <Button onClick={refresh} disabled={health.loading || logs.loading}>
            <RefreshCw size={14} /> Refrescar
          </Button>
        }
      />

      <Card title="Servicios" className="mb-5">
        {health.error ? <ErrorBox message={health.error} onRetry={() => void health.reload()} /> : null}
        {!health.data && health.loading ? <Loading /> : null}
        {checks ? (
          <div className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-4">
            {items.map((item) => (
              <div key={item.label} className="rounded-md border border-slate-800 p-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium text-slate-200">{item.label}</span>
                  <Badge tone={item.ok ? "green" : "red"}>{item.ok ? "OK" : "Error"}</Badge>
                </div>
                {item.detail ? <p className="mt-1 text-xs text-slate-400">{item.detail}</p> : null}
              </div>
            ))}
            <div className="rounded-md border border-slate-800 p-3 sm:col-span-2 xl:col-span-4">
              <div className="mb-2 text-xs font-medium text-slate-500">Carpetas de storage</div>
              <div className="flex flex-wrap gap-2">
                {Object.entries(folders).map(([name, exists]) => (
                  <Badge key={name} tone={exists ? "green" : "red"}>
                    {name}: {exists ? "OK" : "falta"}
                  </Badge>
                ))}
              </div>
            </div>
          </div>
        ) : null}
        {health.data ? (
          <div className="border-t border-slate-800 px-4 py-2 text-xs text-slate-500">
            Estado global: {health.data.status === "ok" ? "ok" : "degradado"}
          </div>
        ) : null}
      </Card>

      <Card title="System logs">
        <div className="grid gap-2 border-b border-slate-800 p-3 sm:grid-cols-3">
          <select
            className={inputClass}
            aria-label="Filtrar por nivel"
            value={level}
            onChange={(e) => setLevel(e.target.value as LogLevel | "")}
          >
            <option value="">Todos los niveles</option>
            {LOG_LEVELS.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
          <input
            className={inputClass}
            placeholder="Componente (p. ej. job_service)"
            aria-label="Filtrar por componente"
            value={component}
            onChange={(e) => setComponent(e.target.value)}
          />
        </div>
        {logs.error ? <ErrorBox message={logs.error} onRetry={() => void logs.reload()} /> : null}
        {!logs.data && logs.loading ? <Loading /> : null}
        {logs.data && logs.data.length === 0 ? <Empty>Sin registros con estos filtros.</Empty> : null}
        {logs.data && logs.data.length > 0 ? (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Fecha</th>
                <th className={thClass}>Nivel</th>
                <th className={thClass}>Evento</th>
                <th className={thClass}>Componente</th>
                <th className={thClass}>Entidad</th>
                <th className={thClass}>Mensaje</th>
              </tr>
            </thead>
            <tbody>
              {logs.data.map((log) => (
                <tr key={log.id}>
                  <td className={`${tdClass} whitespace-nowrap text-slate-400`}>{fmtDate(log.created_at)}</td>
                  <td className={tdClass}>
                    <Badge tone={LOG_TONE[log.level]}>{log.level}</Badge>
                  </td>
                  <td className={`${tdClass} font-mono text-xs`}>{log.event}</td>
                  <td className={`${tdClass} text-slate-400`}>{log.component}</td>
                  <td className={`${tdClass} font-mono text-xs text-slate-500`}>
                    {log.entity_type ? `${log.entity_type}${log.entity_id ? ` ${log.entity_id.slice(0, 8)}` : ""}` : "—"}
                  </td>
                  <td className={tdClass}>{log.message}</td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        ) : null}
      </Card>
    </>
  );
}
