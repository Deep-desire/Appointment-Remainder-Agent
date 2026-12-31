import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { App } from "../src/app/App";

const flagged = {
  id: "apt_1",
  sector: "dental",
  name: "Asha Sample",
  phone: "+919000000001",
  email: null,
  service: "Teeth cleaning",
  staff: "Dr. A",
  start_utc: "2099-01-05T08:30:00Z",
  time_zone: "Asia/Kolkata",
  minutes: 30,
  status: "needs_team",
  source: "manual",
  next_call_at_utc: null,
  team_reason: "Wrong number",
  phone_is_wrong: true,
  opted_out: false,
  history: [],
};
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
const counts = {
  upcoming: 1,
  confirmed: 0,
  rescheduled: 0,
  cancelled: 0,
  to_reach: 0,
  needs_team: 1,
};
const dashboard = {
  counts,
  needs_team: [flagged],
  next_calls: [],
  upcoming: [flagged],
  staff_load: [],
  service_load: [],
};

function server(role = "admin") {
  const calls: Request[] = [];
  const answer = (path: string) => {
    if (path === "/auth/dev-login") return { email: "a@example.com", role, token: "t" };
    if (path === "/sectors") return [sector];
    if (path === "/appointments") return [flagged];
    if (path === "/dashboard") return dashboard;
    return flagged;
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request) => {
      calls.push(request);
      return Promise.resolve(Response.json(answer(new URL(request.url).pathname)));
    }),
  );
  return calls;
}

async function signIn() {
  render(<App />);
  fireEvent.change(screen.getByLabelText("Registered email"), {
    target: { value: "a@example.com" },
  });
  fireEvent.click(screen.getByLabelText("Dental clinic"));
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await screen.findByText("1 appointment coming up");
}

test("signs in and shows the dashboard with the token sent", async () => {
  const calls = server();
  await signIn();
  const menu = screen.getByRole("navigation", { name: "Main" });
  expect(menu).toHaveTextContent("Call history");
  expect(menu).not.toHaveTextContent("Knowledge base");
  expect(menu).not.toHaveTextContent("Greetings and scripts");
  expect(screen.getAllByText("Wrong number").length).toBeGreaterThan(0);
  const dashboardCall = calls.find((c) => c.url.includes("/dashboard"));
  expect(dashboardCall?.headers.get("Authorization")).toBe("Bearer t");
});

test("staff must choose what happened before closing a follow-up", async () => {
  server();
  await signIn();
  fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
  const choice = within(await screen.findByRole("dialog")).getByLabelText("What happened");
  expect(choice).toHaveValue("");
  expect(choice).toBeRequired();
});

test("a viewer gets no buttons that change things", async () => {
  server("viewer");
  await signIn();
  expect(screen.queryByRole("button", { name: /Add appointment/ })).not.toBeInTheDocument();
});

test("shows why sign-in failed", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.reject(new TypeError("offline"))),
  );
  render(<App />);
  fireEvent.change(screen.getByLabelText("Registered email"), {
    target: { value: "a@example.com" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached");
});
