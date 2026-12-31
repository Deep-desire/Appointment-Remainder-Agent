import type { ReactNode } from "react";

import type { AgentDraft, AgentList } from "../../../api/client";

export type StepProps = {
  draft: AgentDraft;
  set: (patch: Partial<AgentDraft>) => void;
  data: AgentList;
  canEdit: boolean;
};

export function Section({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card">
      <h2>{title}</h2>
      {hint && <p className="mute">{hint}</p>}
      {children}
    </section>
  );
}

export function Field(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  max?: number;
  rows?: number;
  placeholder?: string;
  type?: string;
}) {
  const shared = {
    value: props.value,
    maxLength: props.max,
    placeholder: props.placeholder,
  };
  return (
    <div className="field">
      <label>
        {props.label}
        {props.rows ? (
          <textarea
            {...shared}
            rows={props.rows}
            onChange={(e) => props.onChange(e.target.value)}
          />
        ) : (
          <input {...shared} type={props.type} onChange={(e) => props.onChange(e.target.value)} />
        )}
      </label>
      {props.max && (
        <small className="mute count">
          {props.value.length}/{props.max}
        </small>
      )}
    </div>
  );
}

/** A row of buttons of which one is chosen. */
export function Choice<T extends string | number>(props: {
  label: string;
  value: T;
  options: readonly (readonly [T, string])[];
  onChange: (value: T) => void;
}) {
  return (
    <div className="field">
      <b className="flabel">{props.label}</b>
      <div className="options" role="group" aria-label={props.label}>
        {props.options.map(([value, text]) => (
          <button
            key={value}
            type="button"
            className="option"
            aria-pressed={props.value === value}
            onClick={() => props.onChange(value)}
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

export function Toggle(props: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="chk">
      <input
        type="checkbox"
        checked={props.checked}
        onChange={(e) => props.onChange(e.target.checked)}
      />
      {props.label}
    </label>
  );
}
