import type { AgentDraft } from "../../../api/client";
import { capital } from "../../../lib/format";
import { Choice, Section, type StepProps } from "../components/fields";

const TONES = [
  "professional",
  "warm",
  "empathetic",
  "friendly",
  "consultative",
  "energetic",
] as const;
const named = <T extends string>(values: readonly T[]) =>
  values.map((v) => [v, capital(v) as string] as const);
const LEVELS = [
  [1, "Very low"],
  [2, "Low"],
  [3, "Moderate"],
  [4, "High"],
  [5, "Very high"],
] as const;
const TRAITS = ["patience", "energy", "humour", "assertiveness", "curiosity"] as const;

export function Personality({ draft, set }: StepProps) {
  const traits = draft.traits ?? ({} as NonNullable<typeof draft.traits>);
  return (
    <>
      <Section title="Communication style">
        <Choice
          label="Main tone"
          value={draft.tone ?? "professional"}
          options={named(TONES)}
          onChange={(tone) => set({ tone })}
        />
        <Choice
          label="Second tone"
          value={draft.second_tone ?? "none"}
          options={[["none", "None"] as const, ...named(TONES)]}
          onChange={(tone) =>
            set({ second_tone: tone === "none" ? null : (tone as AgentDraft["second_tone"]) })
          }
        />
        <Choice
          label="Response length"
          value={draft.response_length ?? "short"}
          options={[
            ["short", "Short (1–2 sentences)"],
            ["balanced", "Balanced (2–3)"],
            ["detailed", "Detailed (up to 4)"],
          ]}
          onChange={(response_length) => set({ response_length })}
        />
      </Section>
      <Section title="Personality traits" hint="Moderate adds no instruction.">
        {TRAITS.map((trait) => (
          <Choice
            key={trait}
            label={capital(trait)}
            value={traits[trait] ?? 3}
            options={LEVELS}
            onChange={(level) => set({ traits: { ...traits, [trait]: level } })}
          />
        ))}
      </Section>
    </>
  );
}
