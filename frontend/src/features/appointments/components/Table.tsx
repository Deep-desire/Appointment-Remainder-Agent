import type { Appointment } from "../../../api/client";
import { Pill } from "../../../components/ui";
import { capital, phone, when } from "../../../lib/format";
import { SECTOR_LOOK, type SectorId } from "../../../theme/sectors";
import { useWorkspace } from "../context";

export function Table({ rows }: { rows: Appointment[] }) {
  const { sector, open } = useWorkspace();
  return (
    <div className="scroll">
      <table className="stack">
        <thead>
          <tr>
            <th>{capital(sector.person)}</th>
            <th>{capital(SECTOR_LOOK[sector.sector as SectorId].one)}</th>
            <th>{sector.staff_label}</th>
            <th>Date and time</th>
            <th>Status</th>
            <th>Reminder call</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id}>
              <td data-label={capital(sector.person)}>
                <button type="button" className="link" onClick={() => open(a.id)}>
                  {a.name}
                </button>
                <small>{phone(a.phone) || <span className="err">Phone missing</span>}</small>
              </td>
              <td data-label={capital(SECTOR_LOOK[sector.sector as SectorId].one)}>{a.service}</td>
              <td data-label={sector.staff_label}>
                {a.staff ?? <span className="mute">Not assigned</span>}
              </td>
              <td data-label="Date and time">{when(a.start_utc, a.time_zone)}</td>
              <td data-label="Status">
                <Pill status={a.status} />
              </td>
              <td data-label="Reminder call">
                {a.next_call_at_utc ? when(a.next_call_at_utc, a.time_zone) : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
