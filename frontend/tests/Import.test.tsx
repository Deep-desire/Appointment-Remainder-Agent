import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { App } from "../src/app/App";

const sector = {
  sector: "dental",
  label: "Dental clinic",
  person: "patient",
  staff_label: "Dentist",
  business: "Test Clinic",
  booking_hours: [10, 19],
  calling_hours: [10, 19],
  services: [{ name: "Teeth cleaning", minutes: 30, prep: { en: "a", hi: "b" } }],
};
const idle = {
  connected: false,
  missing: [],
  sector: null,
  synced_at: null,
  added: 0,
  updated: 0,
  cancelled: 0,
  skipped: 0,
  sent: 0,
  write_back: false,
  error: null,
};

async function open(google: object) {
  const calls: Request[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      calls.push(request);
      const path = new URL(request.url).pathname;
      const answers: Record<string, unknown> = {
        "/auth/dev-login": { email: "a@example.com", role: "admin", token: "t" },
        "/sectors": [sector],
        "/appointments": [],
        "/calendar/google": google,
      };
      if (path === "/calendar/google/sync") {
        google = { ...google, synced_at: "2027-01-04T05:00:00Z", added: 2 };
        answers[path] = google;
      }
      return Promise.resolve(Response.json(answers[path] ?? {}));
    }),
  );
  window.location.hash = "#import";
  render(<App />);
  fireEvent.change(screen.getByLabelText("Registered email"), {
    target: { value: "a@example.com" },
  });
  fireEvent.click(screen.getByLabelText("Dental clinic"));
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await screen.findByRole("heading", { name: "Google Calendar" });
  return calls;
}

afterEach(() => {
  sessionStorage.clear();
  window.location.hash = "";
});

test("offers to connect Google Calendar", async () => {
  await open(idle);
  expect(await screen.findByRole("button", { name: "Connect Google Calendar" })).toBeDefined();
});

test("syncs a connected calendar and says what changed", async () => {
  const calls = await open({ ...idle, connected: true, sector: "dental" });
  fireEvent.click(await screen.findByRole("button", { name: "Sync now" }));
  await screen.findByText(/2 added/);
  expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/sync"))).toBe(true);
});

test("names the settings that are missing", async () => {
  await open({ ...idle, missing: ["APP_SECRET"] });
  expect(await screen.findByText(/APP_SECRET/)).toBeDefined();
});

test("switches on sending bookings to Google", async () => {
  const calls = await open({ ...idle, connected: true, sector: "dental", write_back: false });
  const box = await screen.findByRole("checkbox", { name: /to Google Calendar/ });
  expect((box as HTMLInputElement).checked).toBe(false);
  fireEvent.click(box);
  await vi.waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
});
