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
        description="General overview of CLIP FACTORY."
        actions={
          <Button onClick={() => void reload()} disabled={loading}>
            <RefreshCw size={14} /> Refresh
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
          label="Channels"
          value={overview.channels.active}
          detail={`active · ${overview.channels.archived} archived · ${overview.channels.paused} paused`}
        />
        <Kpi
          label="Sources"
          value={totalSources}
          detail={`${overview.sources_by_status.blocked} blocked · ${unauthorized} without current rights`}
        />
        <Kpi
          label="Jobs"
          value={pending}
          detail={`pending · ${completed} completed · ${jobs.error} with errors`}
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

      <Card title="Latest audit logs">
        {overview.recent_logs.length === 0 ? (
          <Empty>No records yet.</Empty>
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <th className={thClass}>Date</th>
                <th className={thClass}>Level</th>
                <th className={thClass}>Event</th>
                <th className={thClass}>Component</th>
                <th className={thClass}>Message</th>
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
