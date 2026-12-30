import type { Appointment } from "../../../api/client";
import { Pill } from "../../../components/ui";
import { capital, phone, when } from "../../../lib/format";
import { SECTOR_LOOK, type SectorId } from "../../../theme/sectors";
import { useWorkspace } from "../context";

export function Table({ rows }: { rows: Appointment[] }) {
  const { sector, open } = useWorkspace();
  return (
    <div className="scroll">
      <table>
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
              <td>
                <button type="button" className="link" onClick={() => open(a.id)}>
                  {a.name}
                </button>
                <small>{phone(a.phone) || <span className="err">Phone missing</span>}</small>
              </td>
              <td>{a.service}</td>
              <td>{a.staff ?? <span className="mute">Not assigned</span>}</td>
              <td>{when(a.start_utc, a.time_zone)}</td>
              <td>
                <Pill status={a.status} />
              </td>
              <td>{a.next_call_at_utc ? when(a.next_call_at_utc, a.time_zone) : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
