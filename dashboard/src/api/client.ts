const BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1"
).replace(/\/+$/, "");

/** URL absoluta de un recurso de la API (p. ej. el video de un clip para <video>). */
export function apiUrl(path: string): string {
  return `${BASE_URL}${path}`;
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

type Params = Record<string, string | number | boolean | null | undefined>;

interface ValidationItem {
  loc?: (string | number)[];
  msg?: string;
}

function detailToMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationItem[])
      .map((item) => {
        const field = (item.loc ?? []).filter((p) => p !== "body").join(".");
        return field ? `${field}: ${item.msg ?? "valor inválido"}` : (item.msg ?? "valor inválido");
      })
      .join(" · ");
  }
  return null;
}

async function toApiError(response: Response): Promise<ApiError> {
  let message = `Error ${response.status}`;
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "detail" in body) {
      message = detailToMessage((body as { detail: unknown }).detail) ?? message;
    }
  } catch {
    message = `${message} (${response.statusText || "sin detalle"})`;
  }
  return new ApiError(response.status, message);
}

async function request<T>(
  method: "GET" | "POST" | "PATCH",
  path: string,
  options: { params?: Params; body?: unknown } = {},
): Promise<T> {
  const url = new URL(`${BASE_URL}${path}`);
  for (const [key, value] of Object.entries(options.params ?? {})) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: options.body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con la API. ¿Está el backend en ejecución?");
  }
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string, params?: Params) => request<T>("GET", path, { params }),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, { body: body ?? {} }),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, { body }),
};

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Error desconocido";
}
