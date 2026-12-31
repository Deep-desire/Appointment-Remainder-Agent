import { useState } from "react";

import { upload } from "../../../api/client";
import { capital } from "../../../lib/format";
import { Field, Section, Toggle, type StepProps } from "../components/fields";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const OBJECTIVES = [
  "Remind the customer of their appointment and get it confirmed, moved or cancelled.",
  "Follow up after a visit and answer any remaining questions.",
  "Answer callers' questions and take a message for the team.",
];
const MAX_KNOWLEDGE = 12000;

export function Knowledge({ draft, set, data, canEdit }: StepProps) {
  const [custom, setCustom] = useState("");
  const [note, setNote] = useState("");
  const business = draft.business ?? ({} as NonNullable<typeof draft.business>);
  const capabilities = draft.capabilities ?? [];
  const knowledge = draft.knowledge ?? "";
  const profile = (patch: Partial<typeof business>) => set({ business: { ...business, ...patch } });
  const days = business.days ?? [];

  const flip = (name: string) =>
    set({
      capabilities: capabilities.includes(name)
        ? capabilities.filter((c) => c !== name)
        : [...capabilities, name],
    });

  async function addDocument(file: File) {
    setNote("Reading the document…");
    try {
      const found = await upload<{ name: string; text: string }>("/agents/extract-text", file, {});
      const joined = [knowledge, `From ${found.name}:\n${found.text}`].filter(Boolean).join("\n\n");
      set({ knowledge: joined.slice(0, MAX_KNOWLEDGE) });
      setNote(
        joined.length > MAX_KNOWLEDGE
          ? "Added, but shortened to fit. Check the end of the text."
          : "Added. Check the text below.",
      );
    } catch (problem) {
      setNote((problem as Error).message);
    }
  }

  return (
    <>
      <Section
        title="Business details"
        hint="What the agent may tell a caller. Leave out what it should not say."
      >
        <div className="fg">
          {(
            [
              ["name", "Business name"],
              ["phone", "Business phone"],
              ["email", "Business email"],
              ["website", "Website"],
              ["address", "Address"],
            ] as const
          ).map(([key, label]) => (
            <Field
              key={key}
              label={label}
              value={business[key] ?? ""}
              onChange={(value) => profile({ [key]: value })}
            />
          ))}
        </div>
      </Section>
      <Section title="Business hours">
        <span className="chips">
          {DAYS.map((d) => (
            <Toggle
              key={d}
              label={capital(d)}
              checked={days.includes(d)}
              onChange={(on) =>
                profile({ days: DAYS.filter((x) => (x === d ? on : days.includes(x))) })
              }
            />
          ))}
        </span>
        <div className="fg">
          <Field
            label="Opens at"
            type="time"
            value={business.opens ?? ""}
            onChange={(opens) => profile({ opens })}
          />
          <Field
            label="Closes at"
            type="time"
            value={business.closes ?? ""}
            onChange={(closes) => profile({ closes })}
          />
        </div>
        <Toggle
          label="Open all day, every day"
          checked={business.always_open ?? false}
          onChange={(always_open) => profile({ always_open })}
        />
      </Section>
      <Section title="Role and objective">
        <Field
          label="Role"
          value={draft.role ?? ""}
          max={80}
          placeholder="an appointment coordinator"
          onChange={(role) => set({ role })}
        />
        <Field
          label="Objective"
          value={draft.objective ?? ""}
          max={600}
          rows={3}
          onChange={(objective) => set({ objective })}
        />
        <div className="options">
          {OBJECTIVES.map((text, i) => (
            <button
              key={text}
              type="button"
              className="option"
              onClick={() => set({ objective: text })}
            >
              Example {i + 1}
            </button>
          ))}
        </div>
      </Section>
      <Section
        title="Capabilities and skills"
        hint="Confirm, reschedule and cancel switch the booking actions on or off. The others tell the agent what it is for."
      >
        <div className="presets">
          {[
            ...data.capabilities,
            ...capabilities.filter((c) => !data.capabilities.includes(c)),
          ].map((name) => (
            <button
              key={name}
              type="button"
              className="preset"
              aria-pressed={capabilities.includes(name)}
              onClick={() => flip(name)}
            >
              <b>{name}</b>
            </button>
          ))}
        </div>
        <div className="row">
          <input
            aria-label="Custom skill"
            value={custom}
            maxLength={80}
            placeholder="Add your own skill"
            onChange={(e) => setCustom(e.target.value)}
          />
          <button
            type="button"
            className="btn"
            disabled={!custom.trim() || capabilities.length >= 20}
            onClick={() => {
              if (!capabilities.includes(custom.trim())) flip(custom.trim());
              setCustom("");
            }}
          >
            Add skill
          </button>
        </div>
      </Section>
      <Section
        title="Knowledge"
        hint="Prices, parking, what to bring: facts the agent may use. A .txt, .pdf or .docx file can be added as text."
      >
        <Field
          label="Extra knowledge"
          value={knowledge}
          max={MAX_KNOWLEDGE}
          rows={8}
          onChange={(value) => set({ knowledge: value })}
        />
        {canEdit && (
          <label className="btn">
            Add from a document
            <input
              type="file"
              accept=".txt,.pdf,.docx,.md"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void addDocument(file);
              }}
            />
          </label>
        )}
        {note && <p role="status">{note}</p>}
      </Section>
    </>
  );
}
