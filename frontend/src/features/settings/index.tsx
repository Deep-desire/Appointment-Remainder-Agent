import { useCallback, type FormEvent } from "react";

import { api, unwrap, type Audit, type Business, type Customer } from "../../api/client";
import { Head, Pending } from "../../components/ui";
import { useLoad } from "../../hooks/useLoad";
import { capital, phone, when } from "../../lib/format";
import { useWorkspace } from "../appointments/context";
import { PhoneNumbers } from "../phone";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

function Days({ name, chosen }: { name: string; chosen: string[] }) {
  return (
    <span className="chips">
      {DAYS.map((d) => (
        <label key={d} className="chk">
          <input type="checkbox" name={name} value={d} defaultChecked={chosen.includes(d)} />
          {capital(d)}
        </label>
      ))}
    </span>
  );
}

function SectorRules() {
  const { sector, isAdmin, saveSector } = useWorkspace();

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (n: string) => String(form.get(n) ?? "").trim();
    const num = (n: string) => Number(form.get(n));
    const days = (n: string) => form.getAll(n) as (typeof DAYS)[number][];
    void saveSector(
      {
        enabled: form.has("enabled"),
        business: text("business"),
        place: text("place"),
        lead_hours: num("lead_hours"),
        calling_hours: [num("call_from"), num("call_to")],
        calling_days: days("calling_days"),
        booking_hours: [num("book_from"), num("book_to")],
        open_days: days("open_days"),
        retries: { max: num("tries"), wait_minutes: num("wait") },
        identity_check: form.has("identity_check"),
        staff: text("staff")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      },
      "Rules saved.",
    );
  }

  const number = (name: string, label: string, value: number | undefined, max: number) => (
    <label>
      {label}
      <input name={name} type="number" min={0} max={max} required defaultValue={value} />
    </label>
  );

  return (
    <section className="card">
      <h2>{sector.label} rules</h2>
      <form key={sector.sector} onSubmit={save}>
        <fieldset disabled={!isAdmin}>
          <legend className="sr">Rules</legend>
          <label className="chk">
            <input type="checkbox" name="enabled" defaultChecked={sector.enabled} />
            This sector is in use
          </label>
          <div className="fg">
            <label>
              Business name
              <input name="business" required defaultValue={sector.business} />
            </label>
            <label>
              Address
              <input name="place" defaultValue={sector.place} />
            </label>
            {number("lead_hours", "Call this many hours before", sector.lead_hours, 168)}
            {number("call_from", "Calls from (hour)", sector.calling_hours[0], 23)}
            {number("call_to", "Calls until (hour)", sector.calling_hours[1], 24)}
            {number("book_from", "Bookings from (hour)", sector.booking_hours[0], 23)}
            {number("book_to", "Bookings until (hour)", sector.booking_hours[1], 24)}
            {number("tries", "Tries", sector.retries.max, 10)}
            {number("wait", "Minutes between tries", sector.retries.wait_minutes, 1440)}
            <label>
              {sector.staff_label} names, separated by commas
              <input name="staff" defaultValue={(sector.staff ?? []).join(", ")} />
            </label>
          </div>
          <p>Calling days</p>
          <Days name="calling_days" chosen={sector.calling_days} />
          <p>Open days</p>
          <Days name="open_days" chosen={sector.open_days} />
          <label className="chk">
            <input
              type="checkbox"
              name="identity_check"
              defaultChecked={sector.identity_check}
              disabled={sector.health}
            />
            Check who is speaking{sector.health ? " (always on for health)" : ""}
          </label>
          {sector.health && <input type="hidden" name="identity_check" value="on" />}
          {isAdmin && <button className="btn primary">Save rules</button>}
        </fieldset>
      </form>
    </section>
  );
}

function AgentAndBrand() {
  const { business, saveBusiness, isAdmin, changed } = useWorkspace();
  if (!business) return null;

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void saveBusiness({
      agent_name: String(form.get("agent_name")),
      voice_speed: Number(form.get("voice_speed")),
      max_concurrent_calls: Number(form.get("max_concurrent_calls")),
      daily_call_cap: Number(form.get("daily_call_cap")),
      brand_colour: form.has("own_colour") ? String(form.get("brand_colour")) : "",
    });
  }

  function logo(file: File) {
    const reader = new FileReader();
    reader.onload = () => void saveBusiness({ logo: String(reader.result) });
    reader.onerror = () => changed("The image could not be read.");
    reader.readAsDataURL(file);
  }

  const b: Business = business;
  return (
    <section className="card">
      <h2>Calling agent and brand</h2>
      <form key={JSON.stringify(b).length} onSubmit={save}>
        <fieldset disabled={!isAdmin}>
          <legend className="sr">Agent and brand</legend>
          <div className="fg">
            <label>
              Agent name
              <input name="agent_name" required maxLength={40} defaultValue={b.agent_name} />
            </label>
            <label>
              Voice speed (0.7 to 1.3)
              <input
                name="voice_speed"
                type="number"
                min={0.7}
                max={1.3}
                step={0.1}
                defaultValue={b.voice_speed}
              />
            </label>
            <label>
              Calls at once
              <input
                name="max_concurrent_calls"
                type="number"
                min={1}
                max={20}
                defaultValue={b.max_concurrent_calls}
              />
            </label>
            <label>
              Most calls in a day
              <input
                name="daily_call_cap"
                type="number"
                min={1}
                max={5000}
                defaultValue={b.daily_call_cap}
              />
            </label>
            <label>
              Brand colour
              <input type="color" name="brand_colour" defaultValue={b.brand_colour || "#4e388a"} />
            </label>
          </div>
          <label className="chk">
            <input type="checkbox" name="own_colour" defaultChecked={Boolean(b.brand_colour)} />
            Use this colour instead of the sector colours
          </label>
          {isAdmin && (
            <div className="acts">
              <button className="btn primary">Save</button>
              <label className="btn">
                Upload logo
                <input
                  type="file"
                  accept="image/png,image/jpeg"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (file) logo(file);
                  }}
                />
              </label>
              {b.logo && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => void saveBusiness({ logo: "" })}
                >
                  Remove logo
                </button>
              )}
            </div>
          )}
        </fieldset>
      </form>
    </section>
  );
}

function Customers() {
  const { canWrite, changed } = useWorkspace();
  const { data, error, reload } = useLoad<Customer[]>(
    useCallback(() => unwrap(api.GET("/customers")), []),
  );

  async function save(event: FormEvent<HTMLFormElement>, c: Customer) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await unwrap(
        api.PUT("/customers/{ident}", {
          params: { path: { ident: c.id } },
          body: {
            name: String(form.get("name")),
            phone: String(form.get("phone")),
            email: String(form.get("email")),
            language: c.language,
          },
        }),
      );
      changed("Customer saved.");
      reload();
    } catch (problem) {
      changed((problem as Error).message);
    }
  }

  return (
    <section className="card">
      <h2>Customers</h2>
      <p className="mute">A phone number is found here by the guest&apos;s email.</p>
      {!data ? (
        <Pending error={error} retry={reload} />
      ) : (
        <details>
          <summary>{data.length} customers</summary>
          <ul className="faq">
            {data.map((c) => (
              <li key={c.id}>
                <form className="row" onSubmit={(e) => void save(e, c)}>
                  <input name="name" aria-label="Name" required defaultValue={c.name} />
                  <input name="phone" aria-label="Phone" defaultValue={phone(c.phone ?? null)} />
                  <input name="email" aria-label="Email" defaultValue={c.email ?? ""} />
                  {canWrite && <button className="btn">Save</button>}
                </form>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function AuditLog() {
  const { data, error, reload } = useLoad<Audit[]>(
    useCallback(() => unwrap(api.GET("/audit")), []),
  );
  return (
    <section className="card">
      <h2>Who changed what</h2>
      {!data ? (
        <Pending error={error} retry={reload} />
      ) : (
        <details>
          <summary>Last {data.length} changes</summary>
          <ul className="act">
            {data.map((e) => (
              <li key={e.at + e.target}>
                <time>{when(e.at, zone())}</time>
                {e.action} — {e.actor}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function Settings() {
  const { isAdmin } = useWorkspace();
  return (
    <>
      <Head title="Settings" sub={isAdmin ? undefined : "Only an admin can change these."} />
      <PhoneNumbers />
      <SectorRules />
      <AgentAndBrand />
      <Customers />
      {isAdmin && <AuditLog />}
    </>
  );
}
