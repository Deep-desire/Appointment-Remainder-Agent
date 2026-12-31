import { useState } from "react";

import { api, unwrap, type AgentDraft } from "../../../api/client";
import { Field, Section, type StepProps } from "../components/fields";

export function Basics({ draft, set, data, canEdit }: StepProps) {
  const [idea, setIdea] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function applyPreset(id: string) {
    const preset = data.presets.find((p) => p.id === id);
    if (!preset) return;
    // The language and voice already chosen are kept.
    const { language, voice, speed, business, knowledge } = draft;
    const name = draft.name && draft.name !== "New agent" ? draft.name : preset.agent.name;
    set({ ...preset.agent, name, language, voice, speed, business, knowledge });
  }

  async function draftIt() {
    setBusy(true);
    setError("");
    try {
      const written = await unwrap(
        api.POST("/agents/assist/draft", { body: { description: idea } }),
      );
      set({ ...written, greeting: written.greeting || draft.greeting } as Partial<AgentDraft>);
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {data.ai_help && canEdit && (
        <Section
          title="Quick AI agent creator"
          hint="Describe your business or use case in one sentence. It drafts the name, role, objective, greeting and instructions."
        >
          <div className="row">
            <input
              aria-label="Describe your agent"
              value={idea}
              maxLength={500}
              placeholder="A dental clinic that reminds patients the day before"
              onChange={(e) => setIdea(e.target.value)}
            />
            <button
              type="button"
              className="btn primary"
              disabled={busy || idea.trim().length < 3}
              onClick={() => void draftIt()}
            >
              {busy ? "Writing…" : "Draft it"}
            </button>
          </div>
          {error && (
            <p className="err" role="alert">
              {error}
            </p>
          )}
        </Section>
      )}
      <Section title="Agent identity">
        <Field label="Agent name" value={draft.name} max={50} onChange={(name) => set({ name })} />
        <Field
          label="Description"
          value={draft.description ?? ""}
          max={300}
          rows={3}
          onChange={(description) => set({ description })}
        />
      </Section>
      <Section
        title="Start from a preset"
        hint="Fills the role, objective, abilities, greeting and instructions. You can change all of it."
      >
        <div className="presets">
          {data.presets.map((p) => (
            <button
              key={p.id}
              type="button"
              className="preset"
              aria-pressed={draft.preset === p.id}
              onClick={() => applyPreset(p.id)}
            >
              <b>{p.title}</b>
              <small>{p.agent.description || "Write everything yourself."}</small>
            </button>
          ))}
        </div>
      </Section>
    </>
  );
}
