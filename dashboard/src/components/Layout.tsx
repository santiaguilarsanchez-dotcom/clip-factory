import {
  Activity,
  Captions,
  Clapperboard,
  Film,
  FileCheck2,
  LayoutDashboard,
  ListChecks,
  Settings as SettingsIcon,
  Tv,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { api } from "../api/client";
import type { Health } from "../api/types";
import { useNotify } from "./notify";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/channels", label: "Channels", icon: Tv, end: false },
  { to: "/sources", label: "Sources", icon: FileCheck2, end: false },
  { to: "/transcripts", label: "Transcripts", icon: Captions, end: false },
  { to: "/clips", label: "Clips", icon: Film, end: false },
  { to: "/jobs", label: "Jobs", icon: ListChecks, end: false },
  { to: "/settings", label: "Settings", icon: SettingsIcon, end: false },
  { to: "/status", label: "System Status", icon: Activity, end: false },
];

type ApiState = "checking" | "online" | "offline";

function useApiState(): ApiState {
  const [state, setState] = useState<ApiState>("checking");
  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        await api.get<Health>("/health");
        if (active) setState("online");
      } catch {
        if (active) setState("offline");
      }
    };
    void check();
    const timer = setInterval(() => void check(), 30000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);
  return state;
}

export default function Layout() {
  const apiState = useApiState();
  const { notices, dismiss } = useNotify();

  const dot =
    apiState === "online"
      ? "bg-emerald-400"
      : apiState === "offline"
        ? "bg-red-400"
        : "bg-slate-500";
  const label = apiState === "online" ? "Online" : apiState === "offline" ? "Offline" : "…";

  return (
    <div className="flex min-h-full flex-col md:flex-row">
      <aside className="flex shrink-0 flex-col border-b border-slate-800 bg-slate-900 md:sticky md:top-0 md:h-screen md:w-56 md:border-b-0 md:border-r">
        <div className="flex items-center justify-between px-4 py-3 md:block md:py-5">
          <div className="flex items-center gap-2">
            <Clapperboard size={18} className="text-sky-400" />
            <span className="text-sm font-semibold tracking-wide text-slate-100">CLIP FACTORY</span>
            <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
              v0.2
            </span>
          </div>
          <div
            className="flex items-center gap-1.5 text-xs text-slate-400 md:mt-3"
            title="API status"
          >
            <span className={`h-2 w-2 rounded-full ${dot}`} />
            API {label}
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-2 pb-2 md:flex-1 md:flex-col md:pb-0">
          {NAV.map(({ to, label: text, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `flex items-center gap-2 whitespace-nowrap rounded-md px-3 py-2 text-sm ${
                  isActive
                    ? "bg-slate-800 text-white"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                }`
              }
            >
              <Icon size={16} />
              {text}
            </NavLink>
          ))}
        </nav>
        <div className="hidden px-4 py-3 text-[11px] text-slate-600 md:block">
          Local-first · no authentication
        </div>
      </aside>

      <main className="min-w-0 flex-1 p-4 md:p-6">
        {apiState === "offline" ? (
          <div className="mb-4 rounded-md border border-red-900 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            Cannot connect to the API. Start the backend on 127.0.0.1:8000.
          </div>
        ) : null}
        <div aria-live="polite" className="mb-4 space-y-2 empty:hidden">
          {notices.map((notice) => (
            <div
              key={notice.id}
              role={notice.kind === "error" ? "alert" : "status"}
              className={`flex items-start justify-between gap-3 rounded-md border px-3 py-2 text-sm ${
                notice.kind === "error"
                  ? "border-red-900 bg-red-950/40 text-red-300"
                  : "border-emerald-900 bg-emerald-950/40 text-emerald-300"
              }`}
            >
              <span>{notice.message}</span>
              <button
                type="button"
                aria-label="Dismiss alert"
                onClick={() => dismiss(notice.id)}
                className="shrink-0 opacity-70 hover:opacity-100"
              >
                <X size={14} />
              </button>
            </div>
          ))}
        </div>
        <Outlet />
      </main>
    </div>
  );
}
