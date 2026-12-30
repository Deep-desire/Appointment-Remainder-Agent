import { Head } from "../../components/ui";
import { useWorkspace } from "../appointments/context";

export function Knowledge() {
  const { sector } = useWorkspace();
  return (
    <>
      <Head
        title="Knowledge base"
        sub={`What the agent can answer for ${sector.label.toLowerCase()}`}
      />
      <p className="warn">
        These are sample answers, including prices. Editing and uploads are not built yet, so change
        them in the sector file before real calls.
      </p>
      <div className="kb">
        <section className="card">
          <h2>Questions and answers</h2>
          <ul className="faq">
            {sector.faqs.map((f) => (
              <li key={f.question}>
                <div>
                  <b>{f.question}</b>
                  <p>{f.answer}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>
        <section className="card">
          <h2>Services and instructions</h2>
          <ul className="faq">
            {sector.services.map((s) => (
              <li key={s.name}>
                <div>
                  <b>{s.name}</b> <span className="mute">{s.minutes} min</span>
                  <p>{s.prep.en}</p>
                  <p lang="hi">{s.prep.hi}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
