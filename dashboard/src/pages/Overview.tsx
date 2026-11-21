import { RefreshCw } from "lucide-react";
import { api } from "../api/client";
import type { Overview as OverviewData, Source } from "../api/types";
import { Badge, Button, Card, Empty, ErrorBox, Kpi, Loading, PageHeader } from "../components/ui";
import { TableWrap, tdClass, thClass } from "../components/ui";
import { LOG_TONE, PENDING_JOB_STATUSES, fmtDate, useFetch } from "../lib";

async function load() {
  const [overview, sources] = await Promise.all([
    api.get<OverviewData>("/overview"),
    api.get<Source[]>("/sources", { limit: 500 }),
  ]);
  return { overview, sources };
}

export default function Overview() {
  const { data, error, loading, reload } = useFetch(load, []);

  return (
    <>
      <PageHeader
        title="Overview"
        description="Resumen general de CLIP FACTORY."
        actions={
          <Button onClick={() => void reload()} disabled={loading}>
            <RefreshCw size={14} /> Actualizar
          </Button>
        }
      />
      {error ? <ErrorBox message={error} onRetry={() => void reload()} /> : null}
      {!data && loading ? <Loading /> : null}
      {data ? <OverviewBody data={data} /> : null}
    </>
  );
}

function OverviewBody({ data }: { data: { overview: OverviewData; sources: Source[] } }) {
  const { overview, sources } = data;
  const jobs = overview.jobs_by_status;
  const pending = PENDING_JOB_STATUSES.reduce((sum, status) => sum + jobs[status], 0);
  const completed = jobs.published;
  const activeSources = sources.filter((s) => s.status !== "archived");
  const unauthorized = activeSources.filter((s) => !s.effective_authorization.authorized).length;
  const totalSources = Object.values(overview.sources_by_status).reduce((a, b) => a + b, 0);

  const services: { label: string; status: string | undefined }[] = [
    { label: "API", status: "ok" },
    { label: "PostgreSQL", status: overview.health.checks.database },
    { label: "Redis", status: overview.health.checks.redis },
    { label: "Storage", status: overview.health.checks.storage },
  ];

  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi
          label="Canales"
          value={overview.channels.active}
          detail={`activos · ${overview.channels.archived} archivados · ${overview.channels.paused} pausados`}
        />
        <Kpi
          label="Fuentes"
          value={totalSources}
          detail={`${overview.sources_by_status.blocked} bloqueadas · ${unauthorized} sin permiso vigente`}
        />
        <Kpi
          label="Trabajos"
          value={pending}
          detail={`pendientes · ${completed} completados · ${jobs.error} con error`}
        />
        <Card className="p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Servicios
          </div>
          <ul className="mt-2 space-y-1">
            {services.map((service) => (
              <li key={service.label} className="flex items-center justify-between text-sm">
                <span className="text-slate-300">{service.label}</span>
                <Badge tone={service.status === "ok" ? "green" : "red"}>
                  {service.status === "ok" ? "OK" : "Error"}
                </Badge>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <Card title="Últimos logs de auditoría">
        {overview.recent_logs.length === 0 ? (
          <Empty>Sin registros todavía.</Empty>
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Fecha</th>
                <th className={thClass}>Nivel</th>
                <th className={thClass}>Evento</th>
                <th className={thClass}>Componente</th>
                <th className={thClass}>Mensaje</th>
              </tr>
            </thead>
            <tbody>
              {overview.recent_logs.map((log) => (
                <tr key={log.id}>
                  <td className={`${tdClass} whitespace-nowrap text-slate-400`}>
                    {fmtDate(log.created_at)}
                  </td>
                  <td className={tdClass}>
                    <Badge tone={LOG_TONE[log.level]}>{log.level}</Badge>
                  </td>
                  <td className={`${tdClass} font-mono text-xs`}>{log.event}</td>
                  <td className={`${tdClass} text-slate-400`}>{log.component}</td>
                  <td className={tdClass}>{log.message}</td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>
    </div>
  );
}
