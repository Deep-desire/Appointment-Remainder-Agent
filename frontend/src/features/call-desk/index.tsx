import { useCallback, useEffect, useState, type FormEvent } from "react";

import { api, unwrap, type CallDesk as Desk, type LiveCall } from "../../api/client";
import { Empty, Head, Pending } from "../../components/ui";
import { useLoad } from "../../hooks/useLoad";
import { when } from "../../lib/format";
import { useWorkspace } from "../appointments/context";

const QUICK = ["yes", "हाँ", "no", "change the time", "the first one", "cancel it", "goodbye"];

type ChatProps = {
  call: LiveCall;
  simulated: boolean;
  updated: (call: LiveCall) => void;
  done: () => void;
};

function Chat({ call: shown, simulated, updated, done }: ChatProps) {
  const { canWrite, changed } = useWorkspace();
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  async function say(line: string) {
    if (!line.trim() || shown.ended) return;
    setError("");
    try {
      const next = await unwrap(
        api.POST("/calls/{call_id}/say", {
          params: { path: { call_id: shown.id } },
          body: { text: line },
        }),
      );
      updated(next);
      setText("");
      if (next.ended) changed("The call has ended.");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  async function end(outcome?: "no_answer" | "voicemail") {
    try {
      await unwrap(
        api.POST("/calls/{call_id}/end", {
          params: { path: { call_id: shown.id }, query: { outcome } },
        }),
      );
      changed("Call ended.");
      done();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void say(text);
  };

  return (
    <section className="card">
      <div className="ch">
        <div>
          <h2>{shown.name}</h2>
          <p className="mute">{shown.service}</p>
        </div>
        {shown.ended ? (
          <button type="button" className="btn" onClick={done}>
            Close
          </button>
        ) : (
          canWrite && (
            <button type="button" className="btn danger" onClick={() => void end()}>
              End call
            </button>
          )
        )}
      </div>
      {/* Focusable so that a keyboard can scroll it. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="chat" aria-live="polite" role="log" aria-label="Conversation" tabIndex={0}>
        {shown.transcript.map(([who, line], i) => (
          <p key={i} className={`b ${who === "agent" ? "agent" : "cust"}`}>
            <small>{who === "agent" ? "Agent" : "Customer"}</small> {line}
          </p>
        ))}
      </div>
      {simulated && canWrite && !shown.ended && (
        <>
          <form className="row" onSubmit={submit}>
            <input
              aria-label="What the customer says"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Type what the customer says"
              maxLength={500}
            />
            <button className="btn primary">Say</button>
          </form>
          <div className="chips">
            {QUICK.map((q) => (
              <button type="button" key={q} onClick={() => void say(q)}>
                {q}
              </button>
            ))}
            <button type="button" onClick={() => void end("no_answer")}>
              Nobody answered
            </button>
            <button type="button" onClick={() => void end("voicemail")}>
              Voicemail
            </button>
          </div>
        </>
      )}
      {error && (
        <p className="err" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

export function CallDesk() {
  const { canWrite, changed } = useWorkspace();
  const { data, error, reload } = useLoad<Desk>(
    useCallback(() => unwrap(api.GET("/calls/desk")), []),
  );
  // What was said last: newer than the list, and still there after the call has ended.
  const [latest, setLatest] = useState<LiveCall>();
  const [pickedId, setPickedId] = useState<string>();
  const desk = data;
  const listed = data?.live.find((c) => c.id === (pickedId ?? data.live[0]?.id));
  const spoke = latest && latest.id === (pickedId ?? listed?.id) ? latest : undefined;
  const picked =
    spoke && (!listed || spoke.transcript.length >= listed.transcript.length) ? spoke : listed;

  useEffect(() => {
    const timer = setInterval(reload, 5000);
    return () => clearInterval(timer);
  }, [reload]);

  async function toggle(on: boolean) {
    try {
      if (on) await unwrap(api.PUT("/business", { body: { auto_calling: true } }));
      else await unwrap(api.POST("/calls/queue/stop"));
      changed(on ? "Automatic calling is on." : "Automatic calling is off.");
      reload();
    } catch (problem) {
      changed((problem as Error).message);
    }
  }

  if (!desk) return <Pending error={error} retry={reload} />;
  return (
    <>
      <Head title="Call desk" sub="Calls in progress and waiting">
        {canWrite && (
          <button type="button" className="btn" onClick={() => void toggle(!desk.auto_calling)}>
            {desk.auto_calling ? "Stop automatic calling" : "Switch automatic calling on"}
          </button>
        )}
      </Head>
      {desk.simulated && (
        <p className="warn">
          Practice calls: no phone rings. Start a call with &quot;Call now&quot; on a booking, then
          type what the customer says. It changes the booking for real.
        </p>
      )}
      <div className="desk">
        <div>
          <section className="card">
            <h2>In progress</h2>
            {desk.live.length ? (
              <ul className="list">
                {desk.live.map((c) => (
                  <li key={c.id}>
                    <button type="button" className="link" onClick={() => setPickedId(c.id)}>
                      {c.name}
                    </button>
                    <small>{c.service}</small>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mute">No calls in progress.</p>
            )}
          </section>
          <section className="card">
            <h2>Waiting</h2>
            {desk.queue.length ? (
              <ul className="list">
                {desk.queue.map((a) => (
                  <li key={a.id}>
                    {a.name}
                    <small>{when(a.start_utc, a.time_zone)}</small>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mute">Nothing waiting.</p>
            )}
          </section>
        </div>
        {picked ? (
          <Chat
            key={picked.id}
            call={picked}
            simulated={desk.simulated}
            updated={(call) => {
              setLatest(call);
              setPickedId(call.id);
            }}
            done={() => {
              setPickedId(undefined);
              setLatest(undefined);
              reload();
            }}
          />
        ) : (
          <section className="card">
            <Empty title="No call selected">
              <p>Open a booking and choose &quot;Call now&quot;.</p>
            </Empty>
          </section>
        )}
      </div>
    </>
  );
}
