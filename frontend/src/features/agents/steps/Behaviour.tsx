import { useState } from "react";

import { Choice, Field, Section, Toggle, type StepProps } from "../components/fields";
import { useSample } from "./Voice";

const WAITS = [3, 5, 7, 10, 15].map((s) => [s, `${s}s`] as const);
const LENGTHS = [1, 3, 5, 10, 15, 20].map((m) => [m, `${m} min`] as const);

export function Behaviour({ draft, set, canEdit }: StepProps) {
  const [rule, setRule] = useState("");
  const sample = useSample();
  const never = draft.never ?? [];

  return (
    <>
      <Section title="Conversation behaviour">
        <Toggle
          label="Allow the customer to interrupt (barge-in)"
          checked={draft.barge_in ?? true}
          onChange={(barge_in) => set({ barge_in })}
        />
      </Section>
      <Section
        title="Silence handling"
        hint="Wait, ask again, and if there is still nothing, say goodbye."
      >
        <Choice
          label="1. Wait when the caller is silent"
          value={draft.silence_seconds ?? 10}
          options={WAITS}
          onChange={(silence_seconds) => set({ silence_seconds })}
        />
        <Field
          label="2. Follow-up message"
          value={draft.silence_message ?? ""}
          max={200}
          placeholder="Are you still there?"
          onChange={(silence_message) => set({ silence_message })}
        />
        <Choice
          label="3. If there is still no answer, end after"
          value={draft.final_wait_seconds ?? 7}
          options={WAITS}
          onChange={(final_wait_seconds) => set({ final_wait_seconds })}
        />
      </Section>
      <Section title="Call length and goodbye">
        <Choice
          label="Maximum call length"
          value={draft.max_minutes ?? 5}
          options={LENGTHS}
          onChange={(max_minutes) => set({ max_minutes })}
        />
        <Field
          label="Goodbye message"
          value={draft.closing_message ?? ""}
          max={300}
          rows={2}
          placeholder="Empty uses the sector's closing script."
          onChange={(closing_message) => set({ closing_message })}
        />
        {canEdit && (
          <button
            type="button"
            className="btn"
            disabled={sample.busy || !draft.closing_message?.trim()}
            onClick={() =>
              void sample.play(draft.voice ?? "", (draft.closing_message ?? "").slice(0, 200))
            }
          >
            Play goodbye
          </button>
        )}
        {sample.error && (
          <p className="err" role="alert">
            {sample.error}
          </p>
        )}
      </Section>
      <Section
        title="What the agent must never do"
        hint="Added to every call. Booking safety is enforced by the system and cannot be removed here."
      >
        <ul className="faq">
          {never.map((line, i) => (
            <li key={line} className="row">
              <span>{line}</span>
              <button
                type="button"
                className="btn"
                onClick={() => set({ never: never.filter((_, j) => j !== i) })}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <div className="row">
          <input
            aria-label="New rule"
            value={rule}
            maxLength={200}
            placeholder="Never discuss other patients"
            onChange={(e) => setRule(e.target.value)}
          />
          <button
            type="button"
            className="btn"
            disabled={!rule.trim() || never.length >= 20 || never.includes(rule.trim())}
            onClick={() => {
              set({ never: [...never, rule.trim()] });
              setRule("");
            }}
          >
            Add rule
          </button>
        </div>
      </Section>
    </>
  );
}
