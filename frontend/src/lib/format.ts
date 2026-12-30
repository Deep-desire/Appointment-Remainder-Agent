/** Display only. Every rule about times lives in the backend. */

export const STATUS_LABEL = {
  pending: "Waiting for call",
  confirmed: "Confirmed",
  rescheduled: "Rescheduled",
  cancelled: "Cancelled",
  no_answer: "No answer",
  needs_team: "Needs your team",
} as const;

export type Status = keyof typeof STATUS_LABEL;

/** Class names used by the mock-up's styles. */
export const STATUS_CLASS: Record<Status, string> = {
  pending: "pending",
  confirmed: "confirmed",
  rescheduled: "rescheduled",
  cancelled: "cancelled",
  no_answer: "noanswer",
  needs_team: "attention",
};

/**
 * A Date whose local fields show the wall clock of the business, so that calendar
 * arithmetic is right even when the browser is in another time zone.
 */
export function wallClock(iso: string, timeZone: string): Date {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
  }).formatToParts(new Date(iso));
  const get = (type: string) => Number(parts.find((p) => p.type === type)?.value);
  return new Date(get("year"), get("month") - 1, get("day"), get("hour"), get("minute"));
}

const pad = (n: number) => String(n).padStart(2, "0");

/** The value of a datetime-local input, in business time. */
export function toInput(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export const day = (d: Date) =>
  d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });

export const time = (d: Date) =>
  d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).toLowerCase();

export const dateTime = (d: Date) => `${day(d)}, ${time(d)}`;

export const when = (iso: string, timeZone: string) => dateTime(wallClock(iso, timeZone));

export const hourLabel = (hour: number) => time(new Date(2000, 0, 1, hour % 24));

export const phone = (value: string | null) =>
  value ? value.replace(/^(\+91)(\d{5})(\d{5})$/, "$1 $2 $3") : "";

export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
