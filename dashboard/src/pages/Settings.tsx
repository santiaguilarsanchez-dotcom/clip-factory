import { api } from "../api/client";
import type { AppSettings } from "../api/types";
import { Badge, Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import type { Tone } from "../components/ui";
import { fmtBytes, useFetch } from "../lib";

const INTEGRATION_LABEL: Record<string, string> = {
  mcp: "MCP",
  ffmpeg: "FFmpeg",
  whisper: "Whisper",
  n8n: "n8n",
  publishing: "Publishing",
};

const INTEGRATION_ORDER = ["mcp", "ffmpeg", "whisper", "n8n", "publishing"];

// One tone per backend status so the state is readable at a glance.
const INTEGRATION_TONE: Record<string, Tone> = {
  available: "green",
  configured: "blue",
  planned: "amber",
  disabled: "violet",
  not_found: "red",
  not_configured: "neutral",
};

export default function Settings() {
  const { data, error, loading, reload } = useFetch(() => api.get<AppSettings>("/settings"), []);

  return (
    <>
      <PageHeader
        title="Settings"
        description="Read-only public configuration. It never includes passwords or tokens."
      />
      {error ? <ErrorBox message={error} onRetry={() => void reload()} /> : null}
      {!data && loading ? <Loading /> : null}
      {data ? (
        <div className="space-y-5">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Application">
              <Rows
                rows={[
                  ["Name", data.app_name],
                  ["Environment", data.app_env],
                  ["Version", data.version],
                  ["API", `${data.api_host}:${data.api_port}`],
                  ["Allowed CORS origins", data.cors_origins.join(", ")],
                  ["Job dispatcher", data.job_dispatcher_mode],
                ]}
              />
            </Card>
            <Card title="Local services">
              <Rows
                rows={[
                  [
                    "PostgreSQL",
                    `${data.database.host}:${data.database.port} / ${data.database.name}`,
                  ],
                  ["Redis", `${data.redis.host}:${data.redis.port}`],
                ]}
              />
            </Card>
          </div>

          <Card title="Media engine">
            <div className="grid gap-4 lg:grid-cols-2">
              <Rows
                rows={[
                  ...Object.entries(data.media_tools).map(
                    ([name, tool]): [string, string] => [
                      name,
                      tool.available ? (tool.version ?? "available") : "not found",
                    ],
                  ),
                  ["Video encoder", data.video_encoder],
                ]}
              />
              <Rows
                rows={[
                  ["Whisper model", data.whisper.model],
                  ["Whisper device", data.whisper.device],
                  ["Compute type", data.whisper.compute_type],
                  ["CUDA runtime installed", data.whisper.cuda_runtime_installed ? "Yes" : "No"],
                ]}
              />
            </div>
          </Card>

          <Card title="Storage (relative paths)">
            <div className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-4">
              {Object.entries(data.storage.folders).map(([name, folder]) => (
                <div key={name} className="rounded-md border border-slate-800 p-3">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-sm text-slate-200">storage/{name}</span>
                    <Badge tone={folder.exists ? "green" : "red"}>
                      {folder.exists ? "OK" : "Missing"}
                    </Badge>
                  </div>
                  <div className="mt-1 text-xs text-slate-400">
                    {folder.files} files · {fmtBytes(folder.bytes)}
                  </div>
                </div>
              ))}
            </div>
            <div className="border-t border-slate-800 px-4 py-2 text-xs text-slate-500">
              Total: {data.storage.total_files} files · {fmtBytes(data.storage.total_bytes)}
            </div>
          </Card>

          <Card title="Integrations">
            <div className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-3">
              {INTEGRATION_ORDER.filter((key) => data.integrations[key]).map((key) => {
                const integration = data.integrations[key]!;
                return (
                  <div key={key} className="rounded-md border border-slate-800 p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium text-slate-200">
                        {INTEGRATION_LABEL[key] ?? key}
                      </span>
                      <Badge tone={INTEGRATION_TONE[integration.status] ?? "neutral"}>
                        {integration.status.replace(/_/g, " ")}
                      </Badge>
                    </div>
                    <p className="mt-1 text-xs text-slate-400">{integration.detail}</p>
                  </div>
                );
              })}
            </div>
          </Card>
        </div>
      ) : null}
    </>
  );
}

function Rows({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="divide-y divide-slate-800 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4 px-4 py-2">
          <dt className="text-slate-500">{label}</dt>
          <dd className="break-all text-right text-slate-200">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
