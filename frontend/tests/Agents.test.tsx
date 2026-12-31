import { fireEvent, render, screen, within } from "@testing-library/react";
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
  services: [{ name: "Teeth cleaning", minutes: 30, prep: { en: "a", hi: "b" } }],
};
const draft = {
  name: "Appointment Reminder agent",
  status: "draft",
  description: "Reminds customers.",
  preset: "reminder",
  business: {
    name: "",
    phone: "",
    email: "",
    website: "",
    address: "",
    days: [],
    opens: "",
    closes: "",
    always_open: false,
  },
  role: "a coordinator",
  objective: "Get it confirmed.",
  capabilities: ["Answer FAQs", "Confirm appointments"],
  knowledge: "",
  language: "en-IN",
  voice: "flux-rohan-en",
  speed: 1,
  model: "gpt-4o-mini",
  temperature: 0.4,
  pronunciations: [],
  tone: "professional",
  second_tone: null,
  response_length: "short",
  traits: { patience: 3, energy: 3, humour: 3, assertiveness: 3, curiosity: 3 },
  barge_in: true,
  silence_seconds: 10,
  silence_message: "",
  final_wait_seconds: 7,
  max_minutes: 5,
  closing_message: "",
  never: ["Never guess"],
  greeting: "Hello",
  instructions: "Remind them.",
};
const agent = { ...draft, id: "agent_1", name: "Front desk", status: "active", history: [] };
const voice = (id: string, name: string) => ({ id, name, accent: "Indian", style: "Calm" });
const listing = {
  agents: [agent],
  outgoing: null,
  incoming: null,
  voices: {
    "en-IN": [voice("flux-rohan-en", "Rohan"), voice("flux-priya-en", "Priya")],
    "hi-IN": [voice("flux-arjun-hi", "Arjun")],
  },
  presets: [
    { id: "reminder", title: "Appointment Reminder", agent: draft },
    {
      id: "custom",
      title: "Custom Purpose",
      agent: {
        ...draft,
        name: "New agent",
        preset: "custom",
        objective: "",
        instructions: "",
      },
    },
  ],
  capabilities: ["Answer FAQs", "Confirm appointments", "Cancel appointments"],
  ai_help: false,
};
const counts = {
  upcoming: 0,
  confirmed: 0,
  rescheduled: 0,
  cancelled: 0,
  to_reach: 0,
  needs_team: 0,
};

let sent: { method: string; path: string; body: Record<string, unknown> }[] = [];

beforeEach(() => {
  window.location.hash = "";
  sent = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const path = new URL(request.url).pathname;
      let body: Record<string, unknown> = {};
      if (request.method !== "GET" && path.startsWith("/agents")) {
        body = (await request.clone().json()) as Record<string, unknown>;
        sent.push({ method: request.method, path, body });
      }
      if (path === "/auth/dev-login")
        return Response.json({ email: "a@example.com", role: "admin", token: "t" });
      if (path === "/sectors") return Response.json([sector]);
      if (path === "/appointments") return Response.json([]);
      if (path === "/dashboard")
        return Response.json({
          counts,
          needs_team: [],
          next_calls: [],
          upcoming: [],
          staff_load: [],
          service_load: [],
        });
      if (path === "/agents/compile") return Response.json({ instructions: "Written for you." });
      if (path === "/agents" && request.method === "POST")
        return Response.json({ ...body, id: "agent_2", history: [] }, { status: 201 });
      if (path === "/agents/agent_2") return Response.json({ ...body, id: "agent_2", history: [] });
      if (path.startsWith("/agents")) return Response.json(listing);
      return Response.json({});
    }),
  );
});

async function openAgents() {
  render(<App />);
  fireEvent.change(screen.getByLabelText("Registered email"), {
    target: { value: "a@example.com" },
  });
  fireEvent.click(screen.getByLabelText("Dental clinic"));
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await screen.findByRole("link", { name: "AI agents" });
  window.location.hash = "#agents";
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  await screen.findByRole("cell", { name: /Front desk/ });
}

const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const step = (name: string) =>
  fireEvent.click(
    within(screen.getByRole("navigation", { name: "Steps" })).getByRole("button", {
      name: new RegExp(name),
    }),
  );

test("chooses which agent takes outgoing calls", async () => {
  await openAgents();
  type("Outgoing calls", "agent_1");
  await vi.waitFor(() =>
    expect(sent[0]).toMatchObject({
      path: "/agents/assignments",
      body: { outgoing: "agent_1", incoming: null },
    }),
  );
});

test("has the eight steps and keeps what was typed between them", async () => {
  await openAgents();
  click("New agent");
  const steps = within(screen.getByRole("navigation", { name: "Steps" })).getAllByRole("button");
  expect(steps.map((b) => b.textContent?.replace(/^[0-9✓]+/, ""))).toEqual([
    "Basics",
    "Role and knowledge",
    "Voice and speech",
    "Personality",
    "Behaviour and safety",
    "Prompt and greeting",
    "Test",
    "Review and launch",
  ]);
  type("Agent name", "Night desk");
  step("Voice and speech");
  type("Language", "hi-IN");
  step("Basics");
  expect(screen.getByLabelText("Agent name")).toHaveValue("Night desk");
});

test("saves a draft, then updates the same agent", async () => {
  await openAgents();
  click("New agent");
  type("Agent name", "Night desk");
  step("Voice and speech");
  type("Language", "hi-IN");
  click("Save draft");
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({
    method: "POST",
    path: "/agents",
    body: { name: "Night desk", status: "draft", language: "hi-IN", voice: "flux-arjun-hi" },
  });
  await screen.findByText("All changes saved");
  step("Behaviour and safety");
  fireEvent.click(screen.getByRole("button", { name: "3 min" }));
  click("Save draft");
  await vi.waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1]).toMatchObject({
    method: "PUT",
    path: "/agents/agent_2",
    body: { max_minutes: 3 },
  });
});

test("a preset fills the steps and the review says what is missing", async () => {
  await openAgents();
  click("New agent");
  step("Review and launch");
  expect(screen.getByRole("alert")).toHaveTextContent("objective, instructions");
  expect(screen.getByRole("button", { name: "Activate agent" })).toBeDisabled();
  step("Basics");
  click(/^Appointment Reminder/);
  step("Review and launch");
  click("Activate agent");
  await vi.waitFor(() => expect(sent.at(-1)?.body.status).toBe("active"));
});

test("writes instructions from the earlier steps", async () => {
  await openAgents();
  click("New agent");
  step("Prompt and greeting");
  click("Write from steps 1–5");
  await vi.waitFor(() =>
    expect(screen.getByLabelText("Instructions")).toHaveValue("Written for you."),
  );
});

test("the test step shows the setup and offers to start", async () => {
  await openAgents();
  const row = screen.getByRole("row", { name: /Front desk/ });
  fireEvent.click(within(row).getByRole("button", { name: "Test" }));
  expect(screen.getByRole("button", { name: "Start test" })).toBeEnabled();
  expect(screen.getByText("flux-rohan-en")).toBeInTheDocument();
});
