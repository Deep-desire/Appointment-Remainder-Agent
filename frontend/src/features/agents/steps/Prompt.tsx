import { useState } from "react";

import { api, unwrap, type Agent } from "../../../api/client";
import { when } from "../../../lib/format";
import { Field, Section, type StepProps } from "../components/fields";

const GREETINGS = [
  ["Direct and warm", "Hello, this is {business}. Am I speaking with {customer_name}?"],
  ["Courteous", "Good day! I am calling from {business}. May I speak with {customer_name}?"],
  ["For incoming calls", "Hello, thank you for calling {business}. How can I help you?"],
] as const;
const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

export function Prompt({
  draft,
  set,
  data,
  canEdit,
  history,
}: StepProps & { history: Agent["history"] }) {
  const [change, setChange] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const instructions = draft.instructions ?? "";

  async function run(action: () => Promise<{ instructions: string }>) {
    setBusy(true);
    setError("");
    try {
      set({ instructions: (await action()).instructions });
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function write() {
    if (instructions.trim() && !window.confirm("Replace the current instructions?")) return;
    void run(() => unwrap(api.POST("/agents/compile", { body: draft })));
  }

  return (
    <>
      <Section
        title="Greeting"
        hint="The agent first says that it is an automated assistant. Only {business} and {customer_name} can be used, because nobody is identified yet."
      >
        <div className="presets">
          {GREETINGS.map(([name, text]) => (
            <button
              key={name}
              type="button"
              className="preset"
              aria-pressed={draft.greeting === text}
              onClick={() => set({ greeting: text })}
            >
              <b>{name}</b>
              <small>{text}</small>
            </button>
          ))}
        </div>
        <Field
          label="Active greeting"
          value={draft.greeting ?? ""}
          max={500}
          rows={3}
          onChange={(greeting) => set({ greeting })}
        />
      </Section>
      <Section
        title="Instructions"
        hint="Your settings from steps 1–5 are added to these on every call, so changing them later needs no rebuild."
      >
        {canEdit && (
          <div className="options">
            <button type="button" className="btn" disabled={busy} onClick={write}>
              Write from steps 1–5
            </button>
          </div>
        )}
        <Field
          label="Instructions"
          value={instructions}
          max={8000}
          rows={14}
          onChange={(value) => set({ instructions: value })}
        />
        <div className="options">
          {["{customer_name}", "{business}", "{service}", "{date}", "{time}"].map((name) => (
            <button
              key={name}
              type="button"
              className="option"
              onClick={() => set({ instructions: `${instructions} ${name}`.trim() })}
            >
              + {name}
            </button>
          ))}
        </div>
        {data.ai_help && canEdit && (
          <div className="row">
            <input
              aria-label="Change to make"
              value={change}
              maxLength={500}
              placeholder="Make it shorter and mention parking"
              onChange={(e) => setChange(e.target.value)}
            />
            <button
              type="button"
              className="btn"
              disabled={busy || !change.trim() || !instructions.trim()}
              onClick={() =>
                void run(() =>
                  unwrap(
                    api.POST("/agents/assist/improve", {
                      body: { instructions, request: change },
                    }),
                  ),
                )
              }
            >
              {busy ? "Working…" : "Improve with AI"}
            </button>
          </div>
        )}
        {error && (
          <p className="err" role="alert">
            {error}
          </p>
        )}
      </Section>
      {history && history.length > 0 && (
        <Section title="Version history">
          {history.map((v) => (
            <details key={v.saved_at}>
              <summary>Replaced {when(v.saved_at, zone())}</summary>
              <pre className="old">{v.instructions}</pre>
              {canEdit && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => set({ instructions: v.instructions })}
                >
                  Restore this version
                </button>
              )}
            </details>
          ))}
        </Section>
      )}
    </>
  );
}
