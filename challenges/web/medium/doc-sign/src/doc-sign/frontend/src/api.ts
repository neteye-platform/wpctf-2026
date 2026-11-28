import type { Employee, SignDocument, User } from "./types";

export class UnauthorizedError extends Error {}

interface PushError {
  statusCode: number | null;
  message: string;
  body: string | null;
}

async function fail(res: Response, what: string): Promise<never> {
  if (res.status === 401) throw new UnauthorizedError("session expired");
  const body = (await res.json().catch(() => ({}))) as { error?: string; pushErrors?: PushError[] };
  let msg = body.error ?? `${what}: ${res.status}`;
  for (const e of body.pushErrors ?? [])
    msg += ` — push service: ${e.statusCode ?? "no response"} ${e.message}${e.body ? ` (${e.body})` : ""}`;
  throw new Error(msg);
}

export async function fetchMe(): Promise<User | null> {
  const res = await fetch("/api/me");
  if (res.status === 401) return null;
  if (!res.ok) return fail(res, "failed to fetch session");
  return ((await res.json()) as { user: User }).user;
}

interface IdTokenClaims {
  email: string;
}

function decodeJwt(token: string): IdTokenClaims {
  const payload = token.split(".")[1] ?? "";
  const json = atob(payload.replace(/-/g, "+").replace(/_/g, "/"));
  return JSON.parse(json) as IdTokenClaims;
}

export async function establishSession(idToken: string): Promise<User> {
  const claims = decodeJwt(idToken);
  const res = await fetch("/api/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: claims.email }),
  });
  if (!res.ok) return fail(res, "login failed");
  return ((await res.json()) as { user: User }).user;
}

export async function fetchDocuments(): Promise<SignDocument[]> {
  const res = await fetch("/api/documents");
  if (!res.ok) return fail(res, "failed to fetch documents");
  return ((await res.json()) as { documents: SignDocument[] }).documents;
}

export async function fetchEmployees(): Promise<Employee[]> {
  const res = await fetch("/api/employees");
  if (!res.ok) return fail(res, "failed to fetch employees");
  return ((await res.json()) as { employees: Employee[] }).employees;
}

export async function uploadDocument(file: File, recipient = ""): Promise<SignDocument> {
  const params = new URLSearchParams({ filename: file.name });
  if (recipient) params.set("recipient", recipient);
  const res = await fetch(`/api/documents?${params}`, { method: "POST", body: file });
  if (!res.ok) return fail(res, "upload failed");
  return ((await res.json()) as { document: SignDocument }).document;
}

export async function signDocument(id: number): Promise<SignDocument> {
  const res = await fetch(`/api/documents/${id}/sign`, { method: "POST" });
  if (!res.ok) return fail(res, "sign failed");
  return ((await res.json()) as { document: SignDocument }).document;
}

export const downloadUrl = (id: number): string => `/api/documents/${id}/download`;

export async function logout(): Promise<void> {
  await fetch("/api/auth/logout", { method: "POST" });
}
