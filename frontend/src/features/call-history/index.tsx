import { useCallback, useState } from "react";

import { api, unwrap, type CallRecord } from "../../api/client";
import { Empty, Head, Pending } from "../../components/ui";
import { useLoad } from "../../hooks/useLoad";
import { capital, when } from "../../lib/format";
import { useWorkspace } from "../appointments/context";

const label = (text: string) => capital(text.replaceAll("_", " "));
const seconds = (c: CallRecord) =>
  Math.max(0, Math.round((Date.parse(c.ended_at) - Date.parse(c.started_at)) / 1000));
const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

export function CallHistory() {
  const { sector } = useWorkspace();
  const id = sector.sector;
  const { data, error, reload } = useLoad<CallRecord[]>(
    useCallback(() => unwrap(api.GET("/calls", { params: { query: { sector: id } } })), [id]),
  );
  const [filter, setFilter] = useState("");
  if (!data) return <Pending error={error} retry={reload} />;
  const rows = data.filter((c) => !filter || c.outcome === filter);
  return (
    <>
      <Head title="Call history" sub={`Every attempt for ${sector.label.toLowerCase()}`} />
      <section className="card">
        <div className="filters">
          <label>
            Result
            <select value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">All results</option>
              {[...new Set(data.map((c) => c.outcome))].map((o) => (
                <option key={o} value={o}>
                  {label(o)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {rows.length ? (
          <ul className="faq">
            {rows.map((c) => (
              <li key={c.id}>
                <details>
                  <summary>
                    <b>{c.name}</b> · {c.direction === "incoming" ? "Incoming · " : ""}
                    {when(c.started_at, zone())} · {label(c.outcome)} · {seconds(c)} s
                  </summary>
                  <p>{c.summary}</p>
                  {/* Focusable so that a keyboard can scroll it. */}
                  {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
                  <div className="chat" role="log" aria-label="Transcript" tabIndex={0}>
                    {c.transcript.map(([who, line], i) => (
                      <p key={i} className={`b ${who === "agent" ? "agent" : "cust"}`}>
                        <small>{who === "agent" ? "Agent" : "Customer"}</small> {line}
                      </p>
                    ))}
                  </div>
                </details>
              </li>
            ))}
          </ul>
        ) : (
          <Empty title="No calls yet">
            <p>Calls appear here when they end.</p>
          </Empty>
        )}
      </section>
    </>
  );
}
