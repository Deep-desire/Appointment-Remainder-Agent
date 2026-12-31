import { useState } from "react";

import { api, unwrap, type Agent, type AgentDraft, type AgentList } from "../../../api/client";
import { Basics } from "../steps/Basics";
import { Behaviour } from "../steps/Behaviour";
import { Knowledge } from "../steps/Knowledge";
import { Personality } from "../steps/Personality";
import { Prompt } from "../steps/Prompt";
import { missing, Review } from "../steps/Review";
import { Voice } from "../steps/Voice";
import { STATUS_WORD } from "../status";
import { TestCall } from "./TestCall";

const STEPS = [
  "Basics",
  "Role and knowledge",
  "Voice and speech",
  "Personality",
  "Behaviour and safety",
  "Prompt and greeting",
  "Test",
  "Review and launch",
] as const;

export function Wizard(props: {
  id?: string;
  initial: AgentDraft;
  history?: Agent["history"];
  step?: number;
  data: AgentList;
  sector: string;
  canEdit: boolean;
  onSaved: (message: string) => void;
  onBack: () => void;
}) {
  const { data, canEdit } = props;
  const [id, setId] = useState(props.id);
  const [draft, setDraft] = useState(props.initial);
  // A new agent has nothing saved yet.
  const [saved, setSaved] = useState(props.id ? JSON.stringify(props.initial) : "");
  const [history, setHistory] = useState(props.history);
  const [step, setStep] = useState(props.step ?? 0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const dirty = JSON.stringify(draft) !== saved;
  const set = (patch: Partial<AgentDraft>) => setDraft((current) => ({ ...current, ...patch }));
  const shared = { draft, set, data, canEdit };
  const gaps = missing(draft);

  async function save(status: AgentDraft["status"]) {
    setBusy(true);
    setError("");
    const body = { ...draft, status };
    try {
      const agent = await unwrap(
        id
          ? api.PUT("/agents/{ident}", { params: { path: { ident: id } }, body })
          : api.POST("/agents", { body }),
      );
      setId(agent.id);
      setHistory(agent.history);
      setDraft(body);
      setSaved(JSON.stringify(body));
      props.onSaved(status === "active" ? "Agent saved and active." : "Agent saved.");
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function back() {
    if (!canEdit || !dirty || window.confirm("Leave without saving your changes?")) props.onBack();
  }

  const screens = [
    <Basics key="basics" {...shared} />,
    <Knowledge key="knowledge" {...shared} />,
    <Voice key="voice" {...shared} />,
    <Personality key="personality" {...shared} />,
    <Behaviour key="behaviour" {...shared} />,
    <Prompt key="prompt" {...shared} history={history ?? []} />,
    <TestCall key="test" sector={props.sector} draft={draft} model={shared.data.model} />,
    <Review key="review" {...shared} goTo={setStep} />,
  ];
  const done = [
    Boolean(draft.name.trim() && draft.description?.trim()),
    Boolean(draft.objective?.trim()),
    Boolean(draft.voice),
    true,
    true,
    Boolean(draft.greeting?.trim() && draft.instructions?.trim()),
    false,
    draft.status === "active",
  ];
  const status = draft.status ?? "draft";

  return (
    <>
      <div className="card wizhead">
        <button type="button" className="btn" onClick={back}>
          Back to agents
        </button>
        <div className="title">
          <h1>{draft.name || "Unnamed agent"}</h1>
          <p className="mute">
            Step {step + 1} of {STEPS.length}: {STEPS[step]}
          </p>
        </div>
        <span className={`pill s-${status}`}>{STATUS_WORD[status]}</span>
        <span className="sp" />
        {canEdit && (
          <>
            <span className="mute" role="status">
              {dirty ? "Unsaved changes" : "All changes saved"}
            </span>
            <button
              type="button"
              className="btn"
              disabled={busy || !draft.name.trim()}
              onClick={() => void save(status === "active" ? "active" : status)}
            >
              {status === "active" ? "Save changes" : "Save draft"}
            </button>
            {status !== "active" && (
              <button
                type="button"
                className="btn primary"
                disabled={busy}
                onClick={() => (gaps.length ? setStep(7) : void save("active"))}
              >
                Activate
              </button>
            )}
          </>
        )}
      </div>
      {error && (
        <p className="warn" role="alert">
          {error}
        </p>
      )}
      <nav className="stepper" aria-label="Steps">
        {STEPS.map((name, i) => (
          <button
            key={name}
            type="button"
            aria-current={i === step ? "step" : undefined}
            className={done[i] ? "done" : undefined}
            onClick={() => setStep(i)}
          >
            <i aria-hidden="true">{done[i] ? "✓" : i + 1}</i>
            {name}
          </button>
        ))}
      </nav>
      {/* The test and review steps stay usable for someone who may only look. */}
      <fieldset className="bare" disabled={!canEdit && step < 6}>
        <legend className="sr">{STEPS[step]}</legend>
        {screens[step]}
      </fieldset>
      <div className="card foot">
        <button
          type="button"
          className="btn"
          disabled={step === 0}
          onClick={() => setStep(step - 1)}
        >
          Previous step
        </button>
        <span className="sp" />
        {step < STEPS.length - 1 ? (
          <button type="button" className="btn primary" onClick={() => setStep(step + 1)}>
            Next: {STEPS[step + 1]}
          </button>
        ) : (
          canEdit && (
            <button
              type="button"
              className="btn primary"
              disabled={busy || gaps.length > 0}
              onClick={() => void save("active")}
            >
              Activate agent
            </button>
          )
        )}
      </div>
    </>
  );
}
