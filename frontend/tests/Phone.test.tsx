import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { App } from "../src/app/App";

const sector = {
  sector: "dental",
  label: "Dental clinic",
  person: "patient",
  staff_label: "Dentist",
  business: "Test Clinic",
  booking_hours: [10, 19],
  calling_hours: [10, 19],
  calling_days: [],
  open_days: [],
  retries: { max: 2, wait_minutes: 60 },
  services: [],
};
const view = {
  settings: { numbers: [], caller_id: "", ring_timeout: 30 },
  provider: "plivo",
  account_ready: true,
  account_id: "…0000",
  public_url: "https://voice.example.test",
  public_ok: true,
  real_calls: true,
  env_number: "+918000000000",
  env_forward_to: "",
  env_sector: "dental",
};
const account = [
  { number: "+918000000000", app: "other-app", answer_url: "https://o.example", connected: false },
];

let sent: { method: string; path: string; body: unknown }[] = [];

beforeEach(() => {
  window.location.hash = "";
  sent = [];
  let saved = view;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const path = new URL(request.url).pathname;
      if (path === "/auth/dev-login")
        return Response.json({ email: "a@example.com", role: "admin", token: "t" });
      if (path === "/sectors") return Response.json([sector]);
      if (path === "/appointments") return Response.json([]);
      if (path === "/phone/account") return Response.json(account);
      if (path === "/phone/connect") {
        sent.push({ method: request.method, path, body: await request.clone().json() });
        return Response.json([{ ...account[0], connected: true }]);
      }
      if (path === "/phone") {
        if (request.method === "PUT") {
          const settings = (await request.clone().json()) as typeof view.settings;
          sent.push({ method: "PUT", path, body: settings });
          saved = { ...view, settings };
        }
        return Response.json(saved);
      }
      if (path === "/agents") return Response.json({ agents: [] });
      if (path === "/customers" || path === "/audit") return Response.json([]);
      if (path === "/dashboard")
        return Response.json({
          counts: {},
          needs_team: [],
          next_calls: [],
          upcoming: [],
          staff_load: [],
          service_load: [],
        });
      return Response.json({});
    }),
  );
});

async function openSettings() {
  render(<App />);
  fireEvent.change(screen.getByLabelText("Registered email"), {
    target: { value: "a@example.com" },
  });
  fireEvent.click(screen.getByLabelText("Dental clinic"));
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await screen.findByRole("link", { name: "Settings" });
  window.location.hash = "#settings";
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  await screen.findByLabelText("Add a number");
}

const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

test("adds a number, sets how it is answered and saves it", async () => {
  await openSettings();
  type("Add a number", "+91 80000 00000");
  click("Add number");
  type("Name for this number", "Front desk");
  type("Ring a person first", "+919000000088");
  click("Save phone settings");
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]?.body).toMatchObject({
    numbers: [
      {
        number: "+918000000000",
        label: "Front desk",
        sector: "dental",
        forward_to: "+919000000088",
        answer_with_agent: true,
      },
    ],
  });
});

test("asks before moving a number's calls to this app", async () => {
  const confirm = vi.fn(() => false);
  vi.stubGlobal("confirm", confirm);
  await openSettings();
  type("Add a number", "+918000000000");
  click("Add number");
  expect(screen.queryByRole("button", { name: "Connect incoming calls" })).toBeNull();
  click("Save phone settings");
  await screen.findByRole("button", { name: "Connect incoming calls" });

  click("Connect incoming calls");
  await vi.waitFor(() => expect(confirm).toHaveBeenCalled());
  expect(String(confirm.mock.calls[0])).toContain("other-app");
  expect(sent.filter((s) => s.path === "/phone/connect")).toHaveLength(0);

  confirm.mockReturnValue(true);
  click("Connect incoming calls");
  await screen.findByText("Connected to this app");
});
