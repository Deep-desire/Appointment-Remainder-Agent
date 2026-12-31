import { useCallback, useState, type FormEvent } from "react";

import {
  api,
  unwrap,
  type AccountNumber,
  type AgentList,
  type PhoneNumber,
  type PhoneView,
  type Sector,
} from "../../api/client";
import { Pending } from "../../components/ui";
import { useLoad } from "../../hooks/useLoad";
import { useWorkspace } from "../appointments/context";

type Loaded = { view: PhoneView; agents: AgentList["agents"]; sectors: Sector[] };

const compact = (value: string) => value.replace(/[\s()\-.]/g, "");

export function PhoneNumbers() {
  const load = useCallback(async (): Promise<Loaded> => {
    const [view, book, sectors] = await Promise.all([
      unwrap(api.GET("/phone")),
      unwrap(api.GET("/agents")),
      unwrap(api.GET("/sectors")),
    ]);
    return { view, agents: book.agents, sectors: sectors as Sector[] };
  }, []);
  const { data, error, reload } = useLoad<Loaded>(load);
  if (!data) return <Pending error={error} retry={reload} />;
  return <Editor {...data} />;
}

function Editor({ view: first, agents, sectors }: Loaded) {
  const { isAdmin, changed } = useWorkspace();
  const [view, setView] = useState(first);
  const [settings, setSettings] = useState(first.settings);
  const [account, setAccount] = useState<AccountNumber[]>();
  const [adding, setAdding] = useState("");
  const [busy, setBusy] = useState(false);

  const numbers = settings.numbers ?? [];
  const saved = new Set((view.settings.numbers ?? []).map((n) => n.number));
  const dirty = JSON.stringify(settings) !== JSON.stringify(view.settings);
  const plivo = view.provider === "plivo";

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {
      await action();
    } catch (problem) {
      changed((problem as Error).message);
    }
    setBusy(false);
  }

  const change = (index: number, value: Partial<PhoneNumber>) =>
    setSettings({
      ...settings,
      numbers: numbers.map((n, i) => (i === index ? { ...n, ...value } : n)),
    });

  function add(number: string) {
    const clean = compact(number);
    if (!clean || numbers.some((n) => n.number === clean)) return;
    setSettings({
      ...settings,
      numbers: [
        ...numbers,
        {
          number: clean,
          label: "",
          sector: view.env_sector,
          forward_to: "",
          ring_seconds: 10,
          answer_with_agent: true,
          agent: "",
        },
      ],
    });
    setAdding("");
  }

  function remove(number: string) {
    setSettings({
      ...settings,
      numbers: numbers.filter((n) => n.number !== number),
      caller_id: settings.caller_id === number ? "" : settings.caller_id,
    });
  }

  function save(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const next = await unwrap(api.PUT("/phone", { body: settings }));
      setView(next);
      setSettings(next.settings); // numbers come back in their stored form
      changed("Phone settings saved.");
    });
  }

  const check = () => run(async () => setAccount(await unwrap(api.GET("/phone/account"))));

  const connect = (number: string) =>
    run(async () => {
      // Read first, so the question can say what is being replaced.
      const now = await unwrap(api.GET("/phone/account"));
      setAccount(now);
      const found = now.find((n) => n.number === number);
      if (!found) throw new Error(`${number} is not in your Plivo account.`);
      const before = found.app
        ? ` They will stop going to "${found.app}" (${found.answer_url}).`
        : "";
      if (!window.confirm(`Send incoming calls for ${number} to this app?${before}`)) return;
      setAccount(await unwrap(api.POST("/phone/connect", { body: { number } })));
      changed("Number connected.");
    });

  return (
    <section className="card">
      <h2>Phone numbers and incoming calls</h2>
      <p className="mute">
        {plivo ? "Plivo" : "Twilio"} account {view.account_id || "not set"} ·{" "}
        {view.account_ready ? "keys set" : "keys missing from .env"} · public address{" "}
        {view.public_url}
      </p>
      {!view.real_calls && (
        <p className="err">Calls are simulated (VOICE=simulated), so no phone reaches this app.</p>
      )}
      {!view.public_ok && (
        <p className="err">PUBLIC_BASE_URL must be a public https address to receive calls.</p>
      )}
      {!plivo && <p className="err">Incoming calls are supported with Plivo only.</p>}

      {plivo && isAdmin && view.account_ready && (
        <div className="acts">
          <button type="button" className="btn" disabled={busy} onClick={() => void check()}>
            Check Plivo account
          </button>
        </div>
      )}
      {account && (
        <ul className="faq" aria-label="Numbers in your Plivo account">
          {account.map((a) => (
            <li key={a.number} className="row">
              <span>
                <b>{a.number}</b> ·{" "}
                {a.connected ? "calls come to this app" : a.app ? `used by ${a.app}` : "not in use"}
              </span>
              {!numbers.some((n) => n.number === a.number) && (
                <button type="button" className="btn sq" onClick={() => add(a.number)}>
                  Add {a.number}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={save}>
        <fieldset disabled={!isAdmin || busy}>
          <legend className="sr">Phone numbers</legend>
          {numbers.length === 0 && (
            <p className="mute">
              No numbers added yet. Until then, incoming calls{" "}
              {view.env_forward_to ? `ring ${view.env_forward_to} first, then ` : ""}go to the
              agent, as set in .env.
            </p>
          )}
          {numbers.map((line, index) => (
            <fieldset key={line.number} className="line">
              <legend>{line.number}</legend>
              <div className="fg">
                <label>
                  Name for this number
                  <input
                    maxLength={40}
                    value={line.label}
                    onChange={(e) => change(index, { label: e.target.value })}
                  />
                </label>
                <label>
                  Business that callers reach
                  <select
                    value={line.sector}
                    onChange={(e) => change(index, { sector: e.target.value })}
                  >
                    {sectors.map((s) => (
                      <option key={s.sector} value={s.sector}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Ring a person first
                  <input
                    type="tel"
                    placeholder="Leave empty for none"
                    value={line.forward_to}
                    onChange={(e) => change(index, { forward_to: e.target.value })}
                  />
                </label>
                <label>
                  Ring them for (seconds)
                  <input
                    type="number"
                    min={5}
                    max={60}
                    required
                    value={line.ring_seconds}
                    onChange={(e) => change(index, { ring_seconds: Number(e.target.value) })}
                  />
                </label>
                <label>
                  AI agent for this number
                  <select
                    value={line.agent}
                    disabled={!line.answer_with_agent}
                    onChange={(e) => change(index, { agent: e.target.value })}
                  >
                    <option value="">Default agent</option>
                    <option value="script">Standard script</option>
                    {agents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                        {a.status === "active" ? "" : " (not active)"}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label className="chk">
                <input
                  type="checkbox"
                  checked={line.answer_with_agent}
                  onChange={(e) => change(index, { answer_with_agent: e.target.checked })}
                />
                The agent answers if no person does
              </label>
              <label className="chk">
                <input
                  type="radio"
                  name="caller_id"
                  checked={settings.caller_id === line.number}
                  onChange={() => setSettings({ ...settings, caller_id: line.number })}
                />
                Use for outgoing calls
              </label>
              <div className="acts">
                {account?.some((a) => a.number === line.number && a.connected) ? (
                  <span className="mute">Connected to this app</span>
                ) : (
                  plivo &&
                  view.real_calls &&
                  isAdmin &&
                  saved.has(line.number) &&
                  !dirty && (
                    <button type="button" className="btn" onClick={() => void connect(line.number)}>
                      Connect incoming calls
                    </button>
                  )
                )}
                <button type="button" className="btn danger" onClick={() => remove(line.number)}>
                  Remove
                </button>
              </div>
            </fieldset>
          ))}

          <div className="fg">
            <label>
              Add a number
              <input
                type="tel"
                placeholder="+91 80000 00000"
                value={adding}
                onChange={(e) => setAdding(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key !== "Enter") return;
                  e.preventDefault();
                  add(adding);
                }}
              />
            </label>
            <label>
              Stop ringing an outgoing call after (seconds)
              <input
                type="number"
                min={10}
                max={60}
                required
                value={settings.ring_timeout}
                onChange={(e) => setSettings({ ...settings, ring_timeout: Number(e.target.value) })}
              />
            </label>
          </div>
          <div className="acts">
            <button type="button" className="btn" onClick={() => add(adding)}>
              Add number
            </button>
            {settings.caller_id && (
              <button
                type="button"
                className="btn"
                onClick={() => setSettings({ ...settings, caller_id: "" })}
              >
                Call from the .env number {view.env_number}
              </button>
            )}
            {isAdmin && <button className="btn primary">Save phone settings</button>}
          </div>
          {dirty && <p className="mute">You have unsaved changes.</p>}
        </fieldset>
      </form>
    </section>
  );
}
