import { useState, type CSSProperties } from "react";

import type { Appointment } from "../../api/client";
import { Head } from "../../components/ui";
import {
  capital,
  day,
  hourLabel,
  STATUS_CLASS,
  STATUS_LABEL,
  time,
  wallClock,
} from "../../lib/format";
import { SECTOR_LOOK, type SectorId } from "../../theme/sectors";
import { useWorkspace } from "../appointments/context";

type View = "day" | "week" | "month";
type Layer = "bookings" | "calls";
type Entry = { at: Date; minutes: number; item: Appointment };
type Placed = Entry & { lane: number; lanes: number };

const HOUR = 56;
const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const monday = (d: Date) => addDays(d, -((d.getDay() + 6) % 7));

/** Puts overlapping entries side by side. */
function lanes(entries: Entry[]): Placed[] {
  const out: Placed[] = [];
  let group: Placed[] = [];
  let ends: number[] = [];
  const flush = () => {
    group.forEach((e) => (e.lanes = ends.length));
    out.push(...group);
    group = [];
    ends = [];
  };
  for (const entry of [...entries].sort((a, b) => a.at.getTime() - b.at.getTime())) {
    const start = entry.at.getTime();
    if (ends.length && ends.every((end) => end <= start)) flush();
    let lane = ends.findIndex((end) => end <= start);
    if (lane < 0) lane = ends.length;
    ends[lane] = start + Math.max(entry.minutes, 28) * 60_000;
    group.push({ ...entry, lane, lanes: 1 });
  }
  flush();
  return out;
}

export function Calendar() {
  const { sector, appointments, canWrite, open, add } = useWorkspace();
  const [view, setView] = useState<View>("week");
  const [layer, setLayer] = useState<Layer>("bookings");
  const [shown, setShown] = useState(() => new Date());
  const look = SECTOR_LOOK[sector.sector as SectorId];
  const today = new Date();

  const entries: Entry[] = appointments.flatMap((item) => {
    const iso = layer === "bookings" ? item.start_utc : item.next_call_at_utc;
    return iso
      ? [
          {
            at: wallClock(iso, item.time_zone),
            minutes: layer === "bookings" ? item.minutes : 30,
            item,
          },
        ]
      : [];
  });

  const move = (step: number) => {
    if (step === 0) setShown(new Date());
    else if (view === "month") setShown(new Date(shown.getFullYear(), shown.getMonth() + step, 1));
    else setShown(addDays(shown, step * (view === "week" ? 7 : 1)));
  };

  const event = (e: Entry, style?: CSSProperties) => (
    <button
      type="button"
      key={e.item.id}
      className={`ev p-${STATUS_CLASS[e.item.status]}${e.minutes < 45 ? " sh" : ""}`}
      style={style}
      title={`${time(e.at)} ${e.item.name}, ${e.item.service}, ${STATUS_LABEL[e.item.status]}`}
      onClick={() => open(e.item.id)}
    >
      <b>{e.item.name}</b> <small>{e.item.service}</small>
    </button>
  );

  function month() {
    const first = monday(new Date(shown.getFullYear(), shown.getMonth(), 1));
    const days = Array.from({ length: 42 }, (_, i) => addDays(first, i));
    return (
      <div className="month">
        <div className="mh">
          {days.slice(0, 7).map((d) => (
            <span key={d.getDay()}>{d.toLocaleDateString("en-GB", { weekday: "short" })}</span>
          ))}
        </div>
        <div className="mg">
          {days.map((d) => {
            const mine = entries
              .filter((e) => sameDay(e.at, d))
              .sort((a, b) => a.at.getTime() - b.at.getTime());
            const off = d.getMonth() !== shown.getMonth();
            return (
              <div
                key={d.toISOString()}
                className={`${off ? "off " : ""}${sameDay(d, today) ? "now" : ""}`}
              >
                <button
                  type="button"
                  className="dn"
                  aria-label={day(d)}
                  onClick={() => {
                    setShown(d);
                    setView("day");
                  }}
                >
                  {d.getDate()}
                </button>
                {mine.slice(0, 3).map((e) => event(e))}
                {mine.length > 3 && (
                  <button
                    type="button"
                    className="more"
                    onClick={() => {
                      setShown(d);
                      setView("day");
                    }}
                  >
                    {mine.length - 3} more
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  function grid() {
    const start = view === "week" ? monday(shown) : shown;
    const onDay = entries.filter((e) => sameDay(e.at, start));
    const staff = [
      ...new Set([...(sector.staff ?? []), ...onDay.map((e) => e.item.staff ?? "Not assigned")]),
    ];
    const columns =
      view === "week"
        ? Array.from({ length: 7 }, (_, i) => {
            const d = addDays(start, i);
            return {
              key: d.toISOString(),
              title: day(d),
              now: sameDay(d, today),
              list: entries.filter((e) => sameDay(e.at, d)),
            };
          })
        : (staff.length ? staff : ["Not assigned"]).map((name) => ({
            key: name,
            title: name,
            now: false,
            list: onDay.filter((e) => (e.item.staff ?? "Not assigned") === name),
          }));
    const hours = columns
      .flatMap((c) => c.list)
      .map((e) => e.at.getHours() + e.at.getMinutes() / 60);
    const [from = 9, to = 18] = layer === "calls" ? sector.calling_hours : sector.booking_hours;
    const low = Math.floor(Math.min(from, ...hours));
    const high = Math.min(24, Math.ceil(Math.max(to, ...hours.map((h) => h + 1))));
    return (
      <div className="week" style={{ "--n": columns.length, "--h": `${HOUR}px` } as CSSProperties}>
        <div className="wh">
          <span />
          {columns.map((c) => (
            <div key={c.key} className={c.now ? "now" : ""}>
              {c.title}
            </div>
          ))}
        </div>
        <div className="wb">
          <div className="hrs">
            {Array.from({ length: high - low }, (_, i) => (
              <span key={i}>{hourLabel(low + i).replace(":00", "")}</span>
            ))}
          </div>
          {columns.map((c) => (
            <div key={c.key} className="col" style={{ height: (high - low) * HOUR }}>
              {lanes(c.list).map((e) =>
                event(e, {
                  top: (e.at.getHours() + e.at.getMinutes() / 60 - low) * HOUR,
                  height: Math.max(22, (e.minutes / 60) * HOUR - 2),
                  left: `${(e.lane / e.lanes) * 100}%`,
                  width: `${100 / e.lanes - 1}%`,
                }),
              )}
            </div>
          ))}
        </div>
      </div>
    );
  }

  const weekStart = monday(shown);
  const title =
    view === "month"
      ? shown.toLocaleDateString("en-GB", { month: "long", year: "numeric" })
      : view === "week"
        ? `${day(weekStart)} to ${day(addDays(weekStart, 6))}`
        : day(shown);

  const choice = <T extends string>(value: T, set: (v: T) => void, options: [T, string][]) => (
    <div className="seg" role="group">
      {options.map(([key, label]) => (
        <button type="button" key={key} aria-pressed={value === key} onClick={() => set(key)}>
          {label}
        </button>
      ))}
    </div>
  );

  return (
    <>
      <Head
        title="Calendar"
        sub={
          layer === "calls"
            ? `When each ${sector.person} will be called`
            : `${capital(look.many)} at ${sector.business}`
        }
      >
        {canWrite && (
          <button type="button" className="btn primary" onClick={add}>
            Add {look.one}
          </button>
        )}
      </Head>
      <section className="card cal">
        <div className="ch">
          <div className="acts">
            <button type="button" className="btn" onClick={() => move(0)}>
              Today
            </button>
            <button type="button" className="btn sq" aria-label="Previous" onClick={() => move(-1)}>
              ‹
            </button>
            <button type="button" className="btn sq" aria-label="Next" onClick={() => move(1)}>
              ›
            </button>
            <h2>{title}</h2>
          </div>
          <div className="acts">
            {choice<Layer>(layer, setLayer, [
              ["bookings", capital(look.many)],
              ["calls", "Reminder calls"],
            ])}
            {choice<View>(view, setView, [
              ["day", "Day"],
              ["week", "Week"],
              ["month", "Month"],
            ])}
          </div>
        </div>
        <div className="scroll">{view === "month" ? month() : grid()}</div>
        <div className="legend">
          {(Object.keys(STATUS_LABEL) as (keyof typeof STATUS_LABEL)[]).map((s) => (
            <span key={s}>
              <i className={`p-${STATUS_CLASS[s]}`} />
              {STATUS_LABEL[s]}
            </span>
          ))}
        </div>
      </section>
    </>
  );
}
