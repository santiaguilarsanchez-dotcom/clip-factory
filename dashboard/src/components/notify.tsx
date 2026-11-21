import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";

export interface Notice {
  id: number;
  kind: "error" | "success";
  message: string;
}

interface NotifyApi {
  notices: Notice[];
  error: (message: string) => void;
  success: (message: string) => void;
  dismiss: (id: number) => void;
}

const NotifyContext = createContext<NotifyApi | null>(null);
let counter = 0;

export function NotifyProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<Notice[]>([]);

  const dismiss = useCallback((id: number) => {
    setNotices((current) => current.filter((n) => n.id !== id));
  }, []);

  const push = useCallback(
    (kind: Notice["kind"], message: string) => {
      const id = ++counter;
      setNotices((current) => [...current.slice(-3), { id, kind, message }]);
      if (kind === "success") setTimeout(() => dismiss(id), 5000);
    },
    [dismiss],
  );

  const value = useMemo<NotifyApi>(
    () => ({
      notices,
      error: (message) => push("error", message),
      success: (message) => push("success", message),
      dismiss,
    }),
    [notices, push, dismiss],
  );

  return <NotifyContext.Provider value={value}>{children}</NotifyContext.Provider>;
}

export function useNotify(): NotifyApi {
  const context = useContext(NotifyContext);
  if (!context) throw new Error("useNotify requiere NotifyProvider");
  return context;
}
