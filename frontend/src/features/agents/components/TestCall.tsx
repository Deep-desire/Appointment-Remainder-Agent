import { useEffect, useRef, useState, type FormEvent } from "react";

import type { AgentDraft } from "../../../api/client";
import { startVoiceTest, type TestMessage, type VoiceTest } from "../../../lib/voiceTest";

type Line = { who: "agent" | "cust" | "note"; text: string };

type Props = { sector: string; draft: AgentDraft; model: string };

export function TestCall({ sector, draft, model }: Props) {
  const [lines, setLines] = useState<Line[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [typed, setTyped] = useState("");
  const call = useRef<VoiceTest>(undefined);

  const chat = useRef<HTMLDivElement>(null);

  useEffect(() => () => call.current?.stop(), []); // hang up when leaving the step
  useEffect(() => {
    if (chat.current) chat.current.scrollTop = chat.current.scrollHeight;
  }, [lines]);

  function receive(message: TestMessage) {
    if (message.type === "error") setError(message.message);
    if (message.type === "text")
      setLines((all) => [
        ...all,
        { who: message.role === "user" ? "cust" : "agent", text: message.content },
      ]);
    if (message.type === "action")
      setLines((all) => [...all, { who: "note", text: `${message.text} (test: nothing saved)` }]);
  }

  async function start() {
    setLines([]);
    setError("");
    setRunning(true);
    try {
      call.current = await startVoiceTest({
        sector,
        agent: draft,
        onMessage: receive,
        onStopped: () => setRunning(false),
      });
    } catch (problem) {
      setError((problem as Error).message);
      setRunning(false);
    }
  }

  function send(event: FormEvent) {
    event.preventDefault();
    if (typed.trim()) call.current?.say(typed.trim());
    setTyped("");
  }

  return (
    <div className="testgrid">
      <section className="card">
        <h2>Configuration in this test</h2>
        <dl>
          <dt>Agent</dt>
          <dd>{draft.name || "—"}</dd>
          <dt>Voice</dt>
          <dd>
            <code>{draft.voice}</code> at {draft.speed}x
          </dd>
          <dt>Model</dt>
          <dd>{model || "Not set up"}</dd>
          <dt>Interruptions</dt>
          <dd>{draft.barge_in ? "Allowed" : "Not allowed"}</dd>
          <dt>Greeting</dt>
          <dd>{draft.greeting || "—"}</dd>
        </dl>
      </section>
      <section className="card">
        <h2>Live preview</h2>
        <p className="mute">
          Speak or type as Asha Sample, an invented patient with an appointment who is calling you.
          Headphones help. It uses your Deepgram and Azure accounts; no phone is rung and no booking
          changes. Unsaved changes are included.
        </p>
        <div className="acts">
          {running ? (
            <button type="button" className="btn danger" onClick={() => call.current?.stop()}>
              Stop test
            </button>
          ) : (
            <button type="button" className="btn primary" onClick={() => void start()}>
              Start test
            </button>
          )}
        </div>
        {error && (
          <p className="err" role="alert">
            {error}
          </p>
        )}
        <div ref={chat} className="chat" role="log" aria-label="Test conversation">
          {lines.map((line, i) =>
            line.who === "note" ? (
              <p key={i} className="mute">
                {line.text}
              </p>
            ) : (
              <div key={i} className={`b ${line.who}`}>
                {line.text}
              </div>
            ),
          )}
        </div>
        <form className="row" onSubmit={send}>
          <input
            aria-label="Type a reply"
            value={typed}
            disabled={!running}
            placeholder={running ? "Type instead of speaking" : "Start the test to type"}
            onChange={(e) => setTyped(e.target.value)}
          />
          <button className="btn" disabled={!running || !typed.trim()}>
            Send
          </button>
        </form>
      </section>
    </div>
  );
}
