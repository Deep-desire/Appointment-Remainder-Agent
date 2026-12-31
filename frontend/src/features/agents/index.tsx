import { useCallback, useState } from "react";

import { api, unwrap, type Agent, type AgentDraft, type AgentList } from "../../api/client";
import { Empty, Head, Pending } from "../../components/ui";
import { useLoad } from "../../hooks/useLoad";
import { useWorkspace } from "../appointments/context";
import { Wizard } from "./components/Wizard";
import { STATUS_WORD } from "./status";

// The server's own fields are left out of what is sent back.
const draftOf = (agent: Agent): AgentDraft =>
  Object.fromEntries(
    Object.entries(agent).filter(([key]) => key !== "id" && key !== "history"),
  ) as AgentDraft;

type Editing = { id?: string; agent: AgentDraft; history?: Agent["history"]; step?: number };

export function Agents() {
  const { sector, isAdmin, changed } = useWorkspace();
  const [editing, setEditing] = useState<Editing | null>(null);
  const [search, setSearch] = useState("");
  const [only, setOnly] = useState("all");
  const { data, error, reload } = useLoad<AgentList>(
    useCallback(() => unwrap(api.GET("/agents")), []),
  );

  async function run(action: () => Promise<unknown>, done: string) {
    try {
      await action();
      changed(done);
    } catch (problem) {
      changed((problem as Error).message);
    }
    reload();
  }

  if (!data)
    return (
      <>
        <Head title="AI agents" />
        <Pending error={error} retry={reload} />
      </>
    );

  if (editing)
    return (
      <Wizard
        id={editing.id}
        initial={editing.agent}
        history={editing.history}
        step={editing.step}
        data={data}
        sector={sector.sector}
        canEdit={isAdmin}
        onSaved={(message) => {
          changed(message);
          reload();
        }}
        onBack={() => setEditing(null)}
      />
    );

  const assign = (outgoing: string | null, incoming: string | null) =>
    run(() => unwrap(api.PUT("/agents/assignments", { body: { outgoing, incoming } })), "Saved.");
  const setStatus = (agent: Agent, status: AgentDraft["status"]) =>
    run(
      () =>
        unwrap(
          api.PUT("/agents/{ident}", {
            params: { path: { ident: agent.id } },
            body: { ...draftOf(agent), status },
          }),
        ),
      status === "active" ? "Agent activated." : "Agent deactivated.",
    );
  const open = (agent: Agent, step = 0) =>
    setEditing({ id: agent.id, agent: draftOf(agent), history: agent.history, step });
  const fresh = (preset: string) => {
    const found = data.presets.find((p) => p.id === preset);
    if (!found) return;
    setEditing({ agent: found.agent });
  };

  const chooser = (label: string, value: string | null, pick: (id: string | null) => void) => (
    <label>
      {label}
      <select
        value={value ?? ""}
        disabled={!isAdmin}
        onChange={(e) => pick(e.target.value || null)}
      >
        <option value="">Standard script (no agent)</option>
        {data.agents.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name}
            {a.status === "active" ? "" : ` (${STATUS_WORD[a.status ?? "draft"].toLowerCase()})`}
          </option>
        ))}
      </select>
    </label>
  );
  const usedFor = (id: string) =>
    [data.outgoing === id && "Outgoing", data.incoming === id && "Incoming"]
      .filter(Boolean)
      .join(", ") || "—";
  const voiceOf = (a: Agent) =>
    data.voices[a.language ?? "en-IN"]?.find((v) => v.id === a.voice)?.name ?? a.voice;
  const shown = data.agents.filter(
    (a) =>
      (only === "all" || a.status === only) &&
      `${a.name} ${a.description} ${a.role}`.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <>
      <Head title="AI agents" sub="Build, test and launch your own phone agents.">
        {isAdmin && (
          <button type="button" className="btn primary" onClick={() => fresh("custom")}>
            New agent
          </button>
        )}
      </Head>
      <section className="card">
        <h2>Who takes the calls</h2>
        <div className="fg">
          {chooser("Outgoing calls", data.outgoing, (id) => void assign(id, data.incoming))}
          {chooser("Incoming calls", data.incoming, (id) => void assign(data.outgoing, id))}
        </div>
        <p className="mute">
          Only an active agent takes real phone calls. The typed test in Call desk always uses the
          standard script.
        </p>
      </section>
      <section className="card">
        <h2>My agents</h2>
        <div className="fg">
          <label>
            Search
            <input value={search} onChange={(e) => setSearch(e.target.value)} />
          </label>
          <label>
            Status
            <select value={only} onChange={(e) => setOnly(e.target.value)}>
              <option value="all">All</option>
              {Object.entries(STATUS_WORD).map(([value, word]) => (
                <option key={value} value={value}>
                  {word}
                </option>
              ))}
            </select>
          </label>
        </div>
        {shown.length === 0 ? (
          <Empty title={data.agents.length ? "No agent matches" : "No agents yet"}>
            <p>Calls use the standard script until you activate an agent and choose it.</p>
          </Empty>
        ) : (
          <div className="scroll">
            <table className="stack">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>Status</th>
                  <th>Voice</th>
                  <th>Used for</th>
                  <th>
                    <span className="sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {shown.map((a) => (
                  <tr key={a.id}>
                    <td data-label="Agent">
                      <b>{a.name}</b>
                      <br />
                      <small className="mute">{a.role}</small>
                    </td>
                    <td data-label="Status">
                      <span className={`pill s-${a.status}`}>
                        {STATUS_WORD[a.status ?? "draft"]}
                      </span>
                    </td>
                    <td data-label="Voice">
                      {voiceOf(a)} · {a.language === "hi-IN" ? "Hindi" : "English"}
                    </td>
                    <td data-label="Used for">{usedFor(a.id)}</td>
                    <td className="acts">
                      <button type="button" className="btn" onClick={() => open(a)}>
                        {isAdmin ? "Edit" : "View"}
                      </button>
                      {isAdmin && (
                        <>
                          <button type="button" className="btn" onClick={() => open(a, 6)}>
                            Test
                          </button>
                          <button
                            type="button"
                            className="btn"
                            onClick={() =>
                              void setStatus(a, a.status === "active" ? "inactive" : "active")
                            }
                          >
                            {a.status === "active" ? "Deactivate" : "Activate"}
                          </button>
                          <button
                            type="button"
                            className="btn"
                            onClick={() =>
                              void run(
                                () =>
                                  unwrap(
                                    api.POST("/agents", {
                                      body: {
                                        ...draftOf(a),
                                        status: "draft",
                                        name: `${a.name.slice(0, 43)} (copy)`,
                                      },
                                    }),
                                  ),
                                "Agent copied as a draft.",
                              )
                            }
                          >
                            Duplicate
                          </button>
                          <button
                            type="button"
                            className="btn danger"
                            onClick={() => {
                              if (window.confirm(`Delete the agent "${a.name}"?`))
                                void run(
                                  () =>
                                    unwrap(
                                      api.DELETE("/agents/{ident}", {
                                        params: { path: { ident: a.id } },
                                      }),
                                    ),
                                  "Agent deleted.",
                                );
                            }}
                          >
                            Delete
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {isAdmin && (
        <section className="card">
          <h2>Agent templates</h2>
          <div className="presets">
            {data.presets
              .filter((p) => p.id !== "custom")
              .map((p) => (
                <article key={p.id} className="preset">
                  <b>{p.title}</b>
                  <small>{p.agent.description}</small>
                  <button type="button" className="btn" onClick={() => fresh(p.id)}>
                    Use template
                  </button>
                </article>
              ))}
          </div>
        </section>
      )}
    </>
  );
}
