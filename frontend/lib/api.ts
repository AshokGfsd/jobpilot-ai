export class RequestError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

function formatDetailObject(detail: Record<string, unknown>): string {
  const parts: string[] = [];
  const handled = new Set(["valid", "ok", "status"]);

  if (Array.isArray(detail.errors)) {
    handled.add("errors");
    const errors = detail.errors.map(x => String(x ?? "").trim()).filter(Boolean);
    if (errors.length) parts.push(errors.join(". "));
  }

  if (Array.isArray(detail.unsupported)) {
    handled.add("unsupported");
    const unsupported = detail.unsupported.map(x => String(x ?? "").trim()).filter(Boolean);
    if (unsupported.length) parts.push(`Unsupported: ${unsupported.join(", ")}`);
  }

  for (const [key, value] of Object.entries(detail)) {
    if (handled.has(key) || value === undefined || value === null) continue;
    if (typeof value === "string") {
      const text = value.trim();
      if (text) {
        parts.push(["message", "error", "detail", "reason"].includes(key) ? text : `${key}: ${text}`);
      }
    } else if (Array.isArray(value)) {
      const items = value.map(x => String(x ?? "").trim()).filter(Boolean);
      if (items.length) parts.push(`${key}: ${items.join(", ")}`);
    }
  }

  return parts.map(p => p.replace(/\.+$/, "")).join(". ");
}

export async function api<T>(path: string, method="GET", body?:unknown, signal?: AbortSignal): Promise<T> {
  const headers = new Headers();
  const multipart = body instanceof FormData;
  if (body !== undefined && !multipart) headers.set("Content-Type","application/json");
  if (method !== "GET") {
    const token = document.cookie.split("; ").find(part => part.startsWith("csrf_token="))?.slice(11);
    if (token) headers.set("X-CSRF-Token", decodeURIComponent(token));
  }
  let response: Response;
  try {
    response = await fetch("/api"+path, {method,headers,signal,credentials:"same-origin",cache:"no-store",body:body === undefined ? undefined : multipart ? body : JSON.stringify(body)});
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new RequestError(0,"The workspace is unreachable. Check your connection and try again.");
  }
  const json = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status===401 && path!=="/auth/login" && path!=="/auth/me") window.dispatchEvent(new Event("jobpilot-session-ended"));
    const detail = json?.detail;
    const objectMessage = detail && typeof detail === "object" && !Array.isArray(detail) ? formatDetailObject(detail as Record<string, unknown>) : "";
    const message = typeof detail==="string" ? detail : Array.isArray(detail) ? detail.map(x=>[x.loc?.slice(1).join(" "),x.msg].filter(Boolean).join(" ")).join(". ") : objectMessage ? objectMessage : response.status===502 ? "The backend is unavailable. Check the service and retry." : "The request failed ("+response.status+"). Please retry.";
    throw new RequestError(response.status,message);
  }
  return json as T;
}
