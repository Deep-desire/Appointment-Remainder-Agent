import { useCallback, useState } from "react";

import { api, unwrap, type GoogleStatus } from "../../api/client";
import { Empty, Head, Pending } from "../../components/ui";
import { useLoad } from "../../hooks/useLoad";
import { when } from "../../lib/format";
import { useWorkspace } from "../appointments/context";

const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

export function Import() {
  const { sector, canWrite, changed } = useWorkspace();
  const { data, error, reload } = useLoad<GoogleStatus>(
    useCallback(() => unwrap(api.GET("/calendar/google")), []),
  );
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const failed = window.location.hash.includes("google=failed");

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setProblem("");
    try {
      await action();
    } catch (issue) {
      setProblem((issue as Error).message);
    }
    setBusy(false);
    reload();
  }

  const connect = () =>
    run(async () => {
      const link = await unwrap(
        api.POST("/calendar/google/connect", { body: { sector: sector.sector } }),
      );
      window.location.assign(link.url);
    });
  const sync = () =>
    run(async () => {
      await unwrap(api.POST("/calendar/google/sync"));
      changed("Calendar checked.");
    });
  const writeBack = (on: boolean) =>
    run(async () => {
      await unwrap(api.PUT("/calendar/google", { body: { write_back: on } }));
      changed(on ? "Bookings will be sent to Google Calendar." : "Sending to Google is off.");
    });
  const disconnect = () => run(() => unwrap(api.DELETE("/calendar/google")));

  return (
    <>
      <Head title="Import and sync" />
      <section className="card">
        <h2>Google Calendar</h2>
        <p className="mute">
          Keeps bookings in step with your main calendar, checking every 5 minutes. Your calendar is
          only changed if you switch that on below.
        </p>
        {!data ? (
          <Pending error={error} retry={reload} />
        ) : data.missing.length ? (
          <p className="warn">Set these in backend/.env first: {data.missing.join(", ")}</p>
        ) : data.connected ? (
          <>
            <p>
              Connected. Events are added to the <b>{data.sector}</b> sector.
            </p>
            {data.synced_at && (
              <p>
                Last checked {when(data.synced_at, zone())}: {data.added} added, {data.updated}{" "}
                changed, {data.cancelled} cancelled, {data.skipped} skipped, {data.sent} sent to
                Google.
              </p>
            )}
            {data.error && <p className="warn">{data.error}</p>}
            <label className="check">
              <input
                type="checkbox"
                checked={data.write_back}
                disabled={busy}
                onChange={(e) => void writeBack(e.target.checked)}
              />{" "}
              Add, move and cancel bookings made here to Google Calendar
            </label>
            {canWrite && (
              <div className="acts">
                <button type="button" className="btn primary" disabled={busy} onClick={sync}>
                  Sync now
                </button>
                <button type="button" className="btn" disabled={busy} onClick={connect}>
                  Connect again
                </button>
                <button type="button" className="btn danger" disabled={busy} onClick={disconnect}>
                  Disconnect
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            {failed && <p className="warn">Google did not connect. Try again.</p>}
            <p>
              Events will be added to the <b>{sector.label}</b> sector.
            </p>
            {canWrite && (
              <div className="acts">
                <button type="button" className="btn primary" disabled={busy} onClick={connect}>
                  Connect Google Calendar
                </button>
              </div>
            )}
          </>
        )}
        {problem && (
          <p className="err" role="alert">
            {problem}
          </p>
        )}
      </section>
      <section className="card">
        <Empty title="File import is not built yet">
          <p>Excel, CSV and .ics files.</p>
        </Empty>
      </section>
    </>
  );
}
