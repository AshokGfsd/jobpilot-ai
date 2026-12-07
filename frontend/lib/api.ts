export class RequestError extends Error {
  constructor(public status: number, message: string) { super(message); }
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
    const message = typeof detail==="string" ? detail : Array.isArray(detail) ? detail.map(x=>[x.loc?.slice(1).join(" "),x.msg].filter(Boolean).join(" ")).join(". ") : response.status===502 ? "The backend is unavailable. Check the service and retry." : "The request failed ("+response.status+"). Please retry.";
    throw new RequestError(response.status,message);
  }
  return json as T;
}
