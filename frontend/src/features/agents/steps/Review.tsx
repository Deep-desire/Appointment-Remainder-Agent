import type { ReactNode } from "react";

import type { StepProps } from "../components/fields";

export function missing(draft: StepProps["draft"]) {
  return (["name", "objective", "greeting", "instructions"] as const).filter(
    (field) => !draft[field]?.trim(),
  );
}

export function Review({ draft, data, goTo }: StepProps & { goTo: (step: number) => void }) {
  const voice = data.voices[draft.language ?? "en-IN"]?.find((v) => v.id === draft.voice);
  const gaps = missing(draft);
  const card = (title: string, step: number, rows: [string, ReactNode][]) => (
    <section className="card">
      <div className="top">
        <h2>{title}</h2>
        <button type="button" className="link" onClick={() => goTo(step)}>
          Edit {title.toLowerCase()}
        </button>
      </div>
      <dl>
        {rows.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value || "—"}</dd>
          </div>
        ))}
      </dl>
    </section>
  );

  return (
    <>
      {gaps.length > 0 && (
        <p className="warn" role="alert">
          Before activating, fill in: {gaps.join(", ")}.
        </p>
      )}
      <div className="two review">
        {card("Identity", 0, [
          ["Name", draft.name],
          ["Description", draft.description],
        ])}
        {card("Role and knowledge", 1, [
          ["Objective", draft.objective],
          ["Capabilities", draft.capabilities?.join(", ")],
          ["Knowledge", `${draft.knowledge?.length ?? 0} characters`],
        ])}
        {card("Voice", 2, [
          ["Voice", voice ? `${voice.name} (${voice.accent})` : draft.voice],
          ["Speed", `${draft.speed}x`],
          ["Model", draft.model],
        ])}
        {card("Personality", 3, [
          ["Tone", [draft.tone, draft.second_tone].filter(Boolean).join(" and ")],
          ["Response length", draft.response_length],
        ])}
        {card("Behaviour", 4, [
          ["Interruptions", draft.barge_in ? "Allowed" : "Not allowed"],
          ["Silence", `${draft.silence_seconds}s, then ${draft.final_wait_seconds}s`],
          ["Longest call", `${draft.max_minutes} min`],
          ["Never-do rules", draft.never?.length ?? 0],
        ])}
        {card("Prompt and greeting", 5, [
          ["Greeting", draft.greeting],
          ["Instructions", `${draft.instructions?.length ?? 0} characters`],
        ])}
      </div>
    </>
  );
}
