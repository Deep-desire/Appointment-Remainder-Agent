import { useState, type FormEvent } from "react";

import { api, idempotency, newKey, unwrap, type Appointment } from "../../../api/client";
import { Dialog } from "../../../components/ui";
import { capital, phone, toInput, wallClock } from "../../../lib/format";
import { SECTOR_LOOK, type SectorId } from "../../../theme/sectors";
import { useWorkspace } from "../context";

function hash(text: string): string {
  let value = 0;
  for (const c of text) value = (value * 31 + c.charCodeAt(0)) | 0;
  return String(value >>> 0);
}

function tomorrow(hour: number) {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  d.setHours(hour, 0, 0, 0);
  return toInput(d);
}

export function AppointmentForm({ item, onClose }: { item?: Appointment; onClose: () => void }) {
  const { sector, appointments, changed } = useWorkspace();
  const [key] = useState(newKey);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const one = SECTOR_LOOK[sector.sector as SectorId].one;
  const service = sector.services[0];
  const people = [
    ...new Set([...(sector.staff ?? []), ...appointments.flatMap((a) => a.staff ?? [])]),
  ];
  const startValue = item
    ? toInput(wallClock(item.start_utc, item.time_zone))
    : tomorrow((sector.booking_hours[0] ?? 9) + 1);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const start = text("start");
    const values = {
      name: text("name"),
      phone: text("phone"),
      email: text("email"),
      service: text("service"),
      staff: text("staff"),
      minutes: Number(form.get("minutes")),
    };
    // The same key when the same values are sent again, a new one when they change.
    const attempt = `${key}-${JSON.stringify([start, values])}`;
    const short = attempt.length > 100 ? `${key}-${hash(attempt)}` : attempt;
    setBusy(true);
    setError("");
    try {
      if (item) {
        await unwrap(
          api.PATCH("/appointments/{appointment_id}", {
            params: { path: { appointment_id: item.id }, ...idempotency(short) },
            // Only a changed time moves the booking.
            body: { ...values, start: start === startValue ? null : start },
          }),
        );
      } else {
        await unwrap(
          api.POST("/appointments", {
            params: idempotency(short),
            body: { ...values, sector: sector.sector, start },
          }),
        );
      }
      changed("Saved.");
      onClose();
    } catch (problem) {
      setError((problem as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog label={`${item ? "Edit" : "Add"} ${one}`} onClose={onClose}>
      <form onSubmit={submit}>
        <h2>
          {item ? "Edit" : "Add"} {one}
        </h2>
        <div className="fg">
          <label>
            {capital(sector.person)} name
            <input name="name" required defaultValue={item?.name} />
          </label>
          <label>
            Phone
            <input name="phone" type="tel" defaultValue={phone(item?.phone ?? null)} />
          </label>
          <label>
            Registered email
            <input name="email" type="email" defaultValue={item?.email ?? ""} />
          </label>
          <label>
            Service
            <input
              name="service"
              required
              list="services"
              defaultValue={item?.service ?? service?.name}
            />
          </label>
          <label>
            {sector.staff_label}
            <input name="staff" list="people" defaultValue={item?.staff ?? ""} />
          </label>
          <label>
            Date and time
            <input name="start" type="datetime-local" required defaultValue={startValue} />
          </label>
          <label>
            Minutes
            <input
              name="minutes"
              type="number"
              min={5}
              max={600}
              step={5}
              required
              defaultValue={item?.minutes ?? service?.minutes ?? 30}
            />
          </label>
        </div>
        <datalist id="services">
          {sector.services.map((s) => (
            <option key={s.name} value={s.name} />
          ))}
        </datalist>
        <datalist id="people">
          {people.map((p) => (
            <option key={p} value={p} />
          ))}
        </datalist>
        {error && (
          <p className="err" role="alert">
            {error}
          </p>
        )}
        <div className="foot">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy}>
            Save
          </button>
        </div>
      </form>
    </Dialog>
  );
}
