import { useCallback } from "react";

import { api, unwrap, type Appointment, type Dashboard as Data } from "../../api/client";
import { Empty, Pending, SectorArt } from "../../components/ui";
import { useLoad } from "../../hooks/useLoad";
import { when } from "../../lib/format";
import { SECTOR_LOOK, type SectorId } from "../../theme/sectors";
import { Table } from "../appointments/components/Table";
import { useWorkspace } from "../appointments/context";

const SPLIT = [
  ["confirmed", "confirmed", "Confirmed"],
  ["rescheduled", "rescheduled", "Rescheduled"],
  ["to_reach", "pending", "Still to reach"],
  ["cancelled", "cancelled", "Cancelled"],
] as const;

export function Dashboard({ version }: { version: number }) {
  const { sector, canWrite, open, add, changed } = useWorkspace();
  const id = sector.sector;
  const { data, error, reload } = useLoad<Data>(
    // `version` changes after every write, which fetches the numbers again.
    useCallback(
      () => unwrap(api.GET("/dashboard", { params: { query: { sector: id } } })),
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [id, version],
    ),
  );
  const look = SECTOR_LOOK[id as SectorId];

  async function sample() {
    try {
      await unwrap(api.POST("/sample-data"));
      changed("Sample bookings loaded for all sectors.");
    } catch (problem) {
      changed((problem as Error).message);
    }
  }

  if (!data) return <Pending error={error} retry={reload} />;
  const { counts } = data;
  const empty = counts.upcoming + counts.cancelled + counts.needs_team === 0;
  const count = (n: number) => `${n} ${n === 1 ? look.one : look.many}`;

  const line = (a: Appointment, time: string, extra?: string) => (
    <li key={a.id}>
      <time>{time}</time>
      <div>
        <button type="button" className="link" onClick={() => open(a.id)}>
          {a.name}
        </button>
        <small>
          {a.service}
          {a.staff ? `, ${a.staff}` : ""}
        </small>
      </div>
      {extra && <span className="why">{extra}</span>}
      {extra && (
        <button type="button" className="btn" onClick={() => open(a.id)}>
          Resolve
        </button>
      )}
    </li>
  );

  return (
    <>
      <section className="hero">
        <div>
          <small>{sector.business}</small>
          <h1>{empty ? `No ${look.many} yet` : `${count(counts.upcoming)} coming up`}</h1>
          <p>{look.line}</p>
          <div className="acts">
            {canWrite && (
              <button type="button" className="btn primary" onClick={add}>
                Add {look.one}
              </button>
            )}
            <a className="btn" href="#calendar">
              Open calendar
            </a>
            {canWrite && empty && (
              <button type="button" className="btn" onClick={sample}>
                Load sample bookings
              </button>
            )}
          </div>
        </div>
        <SectorArt sector={id as SectorId} />
      </section>
      <div className="tiles">
        {(
          [
            [counts.confirmed, "Confirmed", "confirmed"],
            [counts.rescheduled, "Rescheduled", "rescheduled"],
            [counts.cancelled, "Cancelled", "cancelled"],
            [counts.to_reach, "Still to reach", "reach"],
            [counts.needs_team, "Need your team", "needs"],
          ] as const
        ).map(([value, label, filter]) => (
          <a key={filter} className="tile" href={`#appointments?status=${filter}`}>
            <b>{value}</b>
            <span>{label}</span>
          </a>
        ))}
      </div>
      <div className="split" aria-hidden="true">
        {SPLIT.map(([key, cls, label]) =>
          counts[key] ? (
            <i
              key={key}
              className={`b-${cls}`}
              style={{ flex: counts[key] }}
              title={`${label}: ${counts[key]}`}
            />
          ) : null,
        )}
      </div>
      <div className="two">
        <section className="card">
          <div className="ch">
            <h2>Need your team</h2>
          </div>
          {data.needs_team.length ? (
            <ul className="list">
              {data.needs_team.map((a) =>
                line(a, when(a.start_utc, a.time_zone), a.team_reason ?? ""),
              )}
            </ul>
          ) : (
            <Empty title="Nothing to follow up">
              <p>Questions the agent could not answer and call back requests appear here.</p>
            </Empty>
          )}
        </section>
        <section className="card">
          <div className="ch">
            <h2>Next reminder calls</h2>
          </div>
          {data.next_calls.length ? (
            <ul className="list">
              {data.next_calls.map((a) => line(a, when(a.next_call_at_utc ?? "", a.time_zone)))}
            </ul>
          ) : (
            <Empty title="No calls planned">
              <p>Every {look.one} has been handled.</p>
            </Empty>
          )}
          <p className="mute">The agent cannot place calls yet: that is still to be built.</p>
        </section>
      </div>
      {data.staff_load.length > 0 && (
        <div className="two">
          <section className="card">
            <h2>{look.team}, next 7 days</h2>
            <ul className="load2">
              {data.staff_load.map((row) => {
                const most = data.staff_load[0]?.total ?? 1;
                return (
                  <li key={row.name}>
                    <span>{row.name}</span>
                    <div className="meter">
                      <i style={{ width: `${(row.total / most) * 100}%` }}>
                        <b style={{ width: `${(row.settled / row.total) * 100}%` }} />
                      </i>
                    </div>
                    <small>
                      {row.settled} of {row.total} confirmed
                    </small>
                  </li>
                );
              })}
            </ul>
          </section>
          <section className="card">
            <h2>{look.mix}</h2>
            <ul className="mixl">
              {data.service_load.map((row) => (
                <li key={row.name}>
                  <b>{row.total}</b>
                  <span>{row.name}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
      <section className="card">
        <div className="ch">
          <h2>Upcoming {look.many}</h2>
          <a href="#appointments">All {look.many}</a>
        </div>
        {data.upcoming.length ? (
          <Table rows={data.upcoming} />
        ) : (
          <Empty title={`No ${look.many} yet`}>
            <p>Add one, or load the sample bookings.</p>
          </Empty>
        )}
      </section>
    </>
  );
}
