const BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8001/api";

const UNREACHABLE = "Cannot reach the BriefReady backend. Start the backend server and check the port in frontend/.env, then try again.";

async function send(url: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch {
    throw new Error(UNREACHABLE);
  }
}

async function failure(res: Response): Promise<Error> {
  let detail = `Request failed (${res.status})`;
  try {
    const body = await res.json();
    if (typeof body.detail === "string") detail = body.detail;
    else if (Array.isArray(body.detail)) detail = body.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ") || detail;
  } catch { /* keep default */ }
  return new Error(detail);
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await send(`${BASE}${path}`);
  if (!res.ok) throw await failure(res);
  return res.json() as Promise<T>;
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const res = await send(`${BASE}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) throw await failure(res);
  return res.json() as Promise<T>;
}

export async function apiGetBlob(path: string): Promise<Blob> {
  const res = await send(`${BASE}${path}`);
  if (!res.ok) throw await failure(res);
  return res.blob();
}
