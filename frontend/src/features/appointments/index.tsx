import { useState } from "react";

import { fetchFile, type Appointment } from "../../api/client";
import { Empty, Head } from "../../components/ui";
import { download } from "../../lib/download";
import { capital, phone } from "../../lib/format";
import { SECTOR_LOOK, type SectorId } from "../../theme/sectors";
import { Table } from "./components/Table";
import { useWorkspace } from "./context";

const FILTERS = [
  ["", "All upcoming"],
  ["reach", "Still to reach"],
  ["needs", "Needs your team"],
  ["confirmed", "Confirmed"],
  ["rescheduled", "Rescheduled"],
  ["cancelled", "Cancelled"],
  ["past", "Past"],
] as const;

function matches(a: Appointment, filter: string, search: string) {
  const past = new Date(a.start_utc) <= new Date();
  if ((filter === "past") !== past && filter !== "needs") return false;
  if (filter === "reach" && a.status !== "pending" && a.status !== "no_answer") return false;
  if (filter === "needs" && !a.team_reason) return false;
  if (["confirmed", "rescheduled", "cancelled"].includes(filter) && a.status !== filter)
    return false;
  const text = [a.name, a.phone, phone(a.phone), a.email, a.service, a.staff]
    .join(" ")
    .toLowerCase();
  return text.includes(search.trim().toLowerCase());
}

export function initialFilter(): string {
  return new URLSearchParams(window.location.hash.split("?")[1]).get("status") ?? "";
}

export function Appointments() {
  const { sector, appointments, canWrite, add, changed } = useWorkspace();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState(initialFilter);
  const look = SECTOR_LOOK[sector.sector as SectorId];
  const rows = appointments.filter((a) => matches(a, filter, search));
  async function exportAll() {
    try {
      const file = await fetchFile(`/appointments/export?sector=${sector.sector}`);
      download(await file.blob(), `${sector.sector}-bookings.xlsx`);
    } catch (problem) {
      changed((problem as Error).message);
    }
  }
  return (
    <>
      <Head title={capital(look.many)}>
        <button type="button" className="btn" onClick={() => void exportAll()}>
          Export to Excel
        </button>
        {canWrite && (
          <button type="button" className="btn primary" onClick={add}>
            Add {look.one}
          </button>
        )}
      </Head>
      <section className="card">
        <div className="filters">
          <label>
            Search
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Name, phone, email or service"
            />
          </label>
          <label>
            Status
            <select value={filter} onChange={(e) => setFilter(e.target.value)}>
              {FILTERS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </div>
        {rows.length ? (
          <Table rows={rows} />
        ) : (
          <Empty title={`No ${look.many} match`}>
            <p>Change the search or status, or add a {look.one}.</p>
          </Empty>
        )}
      </section>
    </>
  );
}
