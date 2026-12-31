import { useState, type FormEvent } from "react";

import {
  api,
  idempotency,
  newKey,
  unwrap,
  type Appointment,
  type Resolution,
} from "../../../api/client";
import { Dialog, Pill } from "../../../components/ui";
import { phone, when } from "../../../lib/format";
import { useWorkspace } from "../context";

type Props = { item: Appointment; onClose: () => void; onEdit: () => void };

export function AppointmentDetail({ item, onClose, onEdit }: Props) {
  const { sector, canWrite, changed } = useWorkspace();
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);
  const zone = item.time_zone;
  const live = item.status !== "cancelled" && new Date(item.start_utc) > new Date();
  const followUp =
    item.status === "needs_team" || item.status === "no_answer" || Boolean(item.team_reason);
  const params = () => ({ path: { appointment_id: item.id }, ...idempotency(newKey()) });

  async function run(action: () => Promise<unknown>, message: string) {
    setError("");
    try {
      await action();
      setAsking(false);
      changed(message);
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const confirm = () =>
    run(
      () => unwrap(api.POST("/appointments/{appointment_id}/confirm", { params: params() })),
      "Confirmed.",
    );

  const cancel = () =>
    run(
      () =>
        unwrap(
          api.POST("/appointments/{appointment_id}/cancel", {
            params: params(),
            body: { reason: "" },
          }),
        ),
      "Cancelled.",
    );

  const callNow = () =>
    run(async () => {
      await unwrap(api.POST("/calls", { body: { appointment_id: item.id } }));
      onClose();
      window.location.hash = "#call-desk";
    }, "Call started.");

  function followedUp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const resolution = new FormData(event.currentTarget).get("resolution") as Resolution;
    void run(
      () =>
        unwrap(
          api.POST("/appointments/{appointment_id}/follow-up", {
            params: params(),
            body: { resolution },
          }),
        ),
      "Marked as followed up.",
    );
  }

  return (
    <Dialog label={item.name} onClose={onClose}>
      <div className="ch">
        <div>
          <h2>{item.name}</h2>
          <p className="mute">{item.service}</p>
        </div>
        <Pill status={item.status} />
      </div>
      {item.team_reason && <p className="warn">{item.team_reason}</p>}
      {item.opted_out && <p className="warn">This number asked for no calls.</p>}
      <dl>
        <dt>When</dt>
        <dd>
          {when(item.start_utc, zone)}, {item.minutes} minutes
        </dd>
        <dt>{sector.staff_label}</dt>
        <dd>{item.staff ?? "Not assigned"}</dd>
        <dt>Phone</dt>
        <dd>{phone(item.phone) || "Missing"}</dd>
        <dt>Email</dt>
        <dd>{item.email ?? "None"}</dd>
        <dt>Reminder call</dt>
        <dd>{item.next_call_at_utc ? when(item.next_call_at_utc, zone) : "Not planned"}</dd>
      </dl>
      {canWrite && (
        <div className="acts">
          {live && (
            <button type="button" className="btn primary" onClick={callNow}>
              Call now
            </button>
          )}
          {live && item.status !== "confirmed" && (
            <button type="button" className="btn" onClick={confirm}>
              Mark confirmed
            </button>
          )}
          <button type="button" className="btn" onClick={onEdit}>
            Edit
          </button>
          {live && !asking && (
            <button type="button" className="btn danger" onClick={() => setAsking(true)}>
              Cancel booking
            </button>
          )}
          {asking && (
            <>
              <button type="button" className="btn danger" onClick={cancel}>
                Yes, cancel it
              </button>
              <button type="button" className="btn" onClick={() => setAsking(false)}>
                Keep it
              </button>
            </>
          )}
        </div>
      )}
      {canWrite && followUp && (
        <form className="row" onSubmit={followedUp}>
          {/* Staff choose what happened. Nothing is preselected. */}
          <select name="resolution" required defaultValue="" aria-label="What happened">
            <option value="" disabled>
              What happened?
            </option>
            <option value="confirmed">They are coming</option>
            <option value="cancelled">They cancelled</option>
            <option value="call_again">Call them again</option>
            <option value="keep_status">Keep the status, clear the note</option>
          </select>
          <button className="btn">Mark followed up</button>
        </form>
      )}
      {error && (
        <p className="err" role="alert">
          {error}
        </p>
      )}
      <h3>Activity</h3>
      <ul className="act">
        {[...item.history].reverse().map((entry) => (
          <li key={entry.at + entry.text}>
            <time>{when(entry.at, zone)}</time>
            {entry.text}
          </li>
        ))}
      </ul>
      <div className="foot">
        <button type="button" className="btn" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}
