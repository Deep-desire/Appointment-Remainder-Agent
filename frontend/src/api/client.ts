import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type Appointment = Schemas["AppointmentView"];
export type Dashboard = Schemas["Dashboard"];
// The client widens the two [from, to] pairs to plain arrays.
export type Agent = Schemas["Agent"];
export type AgentDraft = Schemas["AgentDraft"];
export type AgentList = Schemas["AgentList"];
export type Sector = Omit<Schemas["SectorConfig"], "booking_hours" | "calling_hours"> & {
  booking_hours: number[];
  calling_hours: number[];
};
export type Session = Schemas["Session"];
export type Resolution = Schemas["FollowUpRequest"]["resolution"];
export type GoogleStatus = Schemas["GoogleStatus"];
// The client widens each [speaker, text] pair to a plain array.
type Talk<T> = Omit<T, "transcript"> & { transcript: string[][] };
export type LiveCall = Talk<Schemas["LiveCallView"]>;
export type CallDesk = Omit<Schemas["CallDesk"], "live"> & { live: LiveCall[] };
export type CallRecord = Talk<Schemas["CallRecord"]>;
export type Business = Schemas["BusinessSettings"];
export type BusinessChange = Schemas["BusinessChange"];
export type Customer = Schemas["Customer"];
export type Audit = Schemas["AuditEntry"];
export type PhoneView = Schemas["PhoneView"];
export type PhoneNumber = Required<Schemas["NumberSettings"]>;
export type AccountNumber = Schemas["AccountNumberView"];
export type ImportRow = Schemas["ImportRow"];
export type SectorChange = Schemas["SectorChange"];

const baseUrl = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export const api = createClient<paths>({
  baseUrl,
  // Looked up on each call, so that tests can replace fetch.
  fetch: (request) => globalThis.fetch(request),
});

// A fixed session token, or a function that fetches a fresh one (work-email sign-in).
type Token = string | (() => Promise<string>);

let token: Token = "";
let onSignedOut = () => {};

export function setAuth(next: Token, signedOut: () => void = () => {}) {
  token = next;
  onSignedOut = signedOut;
}

export const socketUrl = (path: string) => baseUrl.replace(/^http/, "ws") + path;

export const currentToken = async () => (typeof token === "function" ? token() : token);

api.use({
  async onRequest({ request }) {
    const value = await currentToken();
    if (value) request.headers.set("Authorization", `Bearer ${value}`);
    return request;
  },
  onResponse({ response }) {
    // The server restarted or the session ran out.
    if (response.status === 401 && token) onSignedOut();
  },
});

export const idempotency = (key: string) => ({ header: { "Idempotency-Key": key } });
export const newKey = () => crypto.randomUUID();

/** The data of a successful call, or an Error with the server's own explanation. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result;
  try {
    result = await call;
  } catch {
    throw new Error("The server cannot be reached.");
  }
  if (!result.response.ok) {
    const detail = (result.error as { detail?: unknown } | undefined)?.detail;
    // A refused form comes back as a list; its first entry says what is wrong.
    const first = Array.isArray(detail) ? (detail[0] as { msg?: string }).msg : detail;
    throw new Error(
      typeof first === "string"
        ? first.replace(/^Value error, /, "")
        : "Check the values and try again.",
    );
  }
  return result.data as T;
}

/** File uploads and downloads, which the typed client does not handle well. */
export async function fetchFile(path: string, init: RequestInit = {}): Promise<Response> {
  const value = await currentToken();
  const headers = value ? { Authorization: `Bearer ${value}` } : undefined;
  let response: Response;
  try {
    response = await globalThis.fetch(new Request(baseUrl + path, { ...init, headers }));
  } catch {
    throw new Error("The server cannot be reached.");
  }
  if (response.status === 401 && token) onSignedOut();
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: unknown };
    throw new Error(typeof body.detail === "string" ? body.detail : "That did not work.");
  }
  return response;
}

export async function upload<T>(path: string, file: File, fields: Record<string, string>) {
  const form = new FormData();
  Object.entries(fields).forEach(([name, value]) => form.append(name, value));
  form.append("file", file);
  return (await (await fetchFile(path, { method: "POST", body: form })).json()) as T;
}
