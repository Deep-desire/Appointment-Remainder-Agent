import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type Appointment = Schemas["AppointmentView"];
export type Dashboard = Schemas["Dashboard"];
// The client widens the two [from, to] pairs to plain arrays.
export type Sector = Omit<Schemas["SectorConfig"], "booking_hours" | "calling_hours"> & {
  booking_hours: number[];
  calling_hours: number[];
};
export type Session = Schemas["Session"];
export type Resolution = Schemas["FollowUpRequest"]["resolution"];
export type GoogleStatus = Schemas["GoogleStatus"];

const baseUrl = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export const api = createClient<paths>({
  baseUrl,
  // Looked up on each call, so that tests can replace fetch.
  fetch: (request) => globalThis.fetch(request),
});

let token = "";
let onSignedOut = () => {};

export function setAuth(next: string, signedOut: () => void = () => {}) {
  token = next;
  onSignedOut = signedOut;
}

api.use({
  onRequest({ request }) {
    if (token) request.headers.set("Authorization", `Bearer ${token}`);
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
    throw new Error(typeof detail === "string" ? detail : "Check the values and try again.");
  }
  return result.data as T;
}
