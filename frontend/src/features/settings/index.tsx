import { Head } from "../../components/ui";
import { capital, hourLabel } from "../../lib/format";
import { useWorkspace } from "../appointments/context";

export function Settings() {
  const { sector } = useWorkspace();
  const hours = ([from, to]: number[]) => `${hourLabel(from ?? 0)} to ${hourLabel(to ?? 0)}`;
  const days = (list: string[]) => list.map(capital).join(", ");
  return (
    <>
      <Head title="Settings" sub="Changing these from the app is not built yet." />
      <section className="card">
        <h2>{sector.label} rules</h2>
        <dl>
          <dt>Business name</dt>
          <dd>{sector.business}</dd>
          <dt>Address</dt>
          <dd>{sector.place}</dd>
          <dt>Call before the booking</dt>
          <dd>{sector.lead_hours} hours</dd>
          <dt>Calling hours</dt>
          <dd>
            {hours(sector.calling_hours)}, {days(sector.calling_days)}
          </dd>
          <dt>Booking hours</dt>
          <dd>
            {hours(sector.booking_hours)}, {days(sector.open_days)}
          </dd>
          <dt>Tries</dt>
          <dd>
            {sector.retries.max}, {sector.retries.wait_minutes} minutes apart
          </dd>
          <dt>Identity check</dt>
          <dd>{sector.identity_check ? "On" : "Off"}</dd>
        </dl>
      </section>
    </>
  );
}
