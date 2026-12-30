import { useState } from "react";

import { Head } from "../../components/ui";
import { useWorkspace } from "../appointments/context";

const KINDS = [
  ["greeting", "Greeting"],
  ["reminder", "Reminder"],
  ["confirmed", "Confirmed"],
  ["reschedule", "Reschedule offer"],
  ["rescheduled", "Rescheduled"],
  ["cancel", "Cancel question"],
  ["cancelled", "Cancelled"],
  ["unknown", "No answer found"],
  ["closing", "Closing"],
] as const;

export function Scripts() {
  const { sector } = useWorkspace();
  const [kind, setKind] = useState<(typeof KINDS)[number][0]>("greeting");
  const text = sector.scripts[kind];
  return (
    <>
      <Head
        title="Greetings and scripts"
        sub={`What the agent says on ${sector.label.toLowerCase()} calls`}
      />
      <div className="scr">
        <nav className="card" aria-label="Scripts">
          {KINDS.map(([id, label]) => (
            <button type="button" key={id} aria-pressed={id === kind} onClick={() => setKind(id)}>
              {label}
            </button>
          ))}
        </nav>
        <section className="card">
          <h2>{KINDS.find(([id]) => id === kind)?.[1]}</h2>
          <h3>English</h3>
          <p className="prev">{text?.en}</p>
          <h3>Hindi (draft, needs review)</h3>
          <p className="prev" lang="hi">
            {text?.hi}
          </p>
          <p className="mute">Editing, listening and uploads are not built yet.</p>
        </section>
      </div>
    </>
  );
}
