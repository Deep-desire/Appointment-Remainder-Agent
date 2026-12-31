import { useCallback, useEffect, useState, type CSSProperties } from "react";

import {
  api,
  unwrap,
  type Appointment,
  type Business,
  type BusinessChange,
  type Sector,
  type SectorChange,
} from "../api/client";
import { SideNav, useCollapsed } from "../components/SideNav";
import { Pending } from "../components/ui";
import { Agents } from "../features/agents";
import { AppointmentDetail } from "../features/appointments/components/AppointmentDetail";
import { AppointmentForm } from "../features/appointments/components/AppointmentForm";
import { WorkspaceContext } from "../features/appointments/context";
import { Appointments } from "../features/appointments";
import type { SignedIn } from "../features/auth";
import { Calendar } from "../features/calendar";
import { CallDesk } from "../features/call-desk";
import { CallHistory } from "../features/call-history";
import { Dashboard } from "../features/dashboard";
import { Import } from "../features/import";
import { Settings } from "../features/settings";
import { useLoad } from "../hooks/useLoad";
import { useRoute, type Route } from "../hooks/useRoute";
import { capital } from "../lib/format";
import { SECTOR_LOOK, type SectorId } from "../theme/sectors";

const LABELS: Record<Route, string> = {
  dashboard: "Dashboard",
  calendar: "Calendar",
  appointments: "Appointments",
  import: "Import and sync",
  "call-desk": "Call desk",
  "call-history": "Call history",
  agents: "AI agents",
  settings: "Settings",
};

type Editing = { kind: "detail" | "edit"; id: string } | { kind: "add" } | null;

export function Workspace({ signedIn, onSignOut }: { signedIn: SignedIn; onSignOut: () => void }) {
  const { session } = signedIn;
  const route = useRoute();
  const [sectorId, setSectorId] = useState<SectorId>(signedIn.sector);
  const [collapsed, toggle] = useCollapsed();
  const [version, setVersion] = useState(0);
  const [dialog, setDialog] = useState<Editing>(null);
  const [toast, setToast] = useState("");
  const [menu, setMenu] = useState(false);

  useEffect(() => {
    const close = (event: Event) => {
      if (event.type === "hashchange" || (event as KeyboardEvent).key === "Escape") setMenu(false);
    };
    window.addEventListener("hashchange", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("hashchange", close);
      window.removeEventListener("keydown", close);
    };
  }, []);

  const sectors = useLoad<Sector[]>(useCallback(() => unwrap(api.GET("/sectors")), []));
  const appointments = useLoad<Appointment[]>(
    useCallback(
      () => unwrap(api.GET("/appointments", { params: { query: { sector: sectorId } } })),
      [sectorId],
    ),
  );
  const { reload } = appointments;
  const business = useLoad<Business>(useCallback(() => unwrap(api.GET("/business")), []));

  useEffect(() => {
    document.title = `${LABELS[route]} - Appointment Reminder Agent`;
  }, [route]);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 4000);
    return () => clearTimeout(timer);
  }, [toast]);

  const all = sectors.data;
  const sector = all?.find((s) => s.sector === sectorId);
  if (!sector)
    return (
      <main>
        <Pending error={sectors.error} retry={sectors.reload} />
      </main>
    );

  const look = SECTOR_LOOK[sectorId];
  const colour = business.data?.brand_colour;

  async function saveSector(change: SectorChange | null, message: string) {
    try {
      if (change)
        await unwrap(
          api.PUT("/sectors/{sector}", {
            params: { path: { sector: sectorId } },
            body: change,
          }),
        );
      setToast(message);
      sectors.reload();
      reload();
    } catch (problem) {
      setToast((problem as Error).message);
    }
  }

  async function saveBusiness(change: BusinessChange) {
    try {
      await unwrap(api.PUT("/business", { body: change }));
      setToast("Saved.");
      business.reload();
    } catch (problem) {
      setToast((problem as Error).message);
    }
  }
  const list = appointments.data ?? [];
  const needs = list.filter((a) => a.team_reason).length;
  const changed = (message: string) => {
    setToast(message);
    setVersion((n) => n + 1);
    reload();
  };
  const selected =
    dialog && dialog.kind !== "add" ? list.find((a) => a.id === dialog.id) : undefined;
  const screens: Record<Route, React.ReactNode> = {
    dashboard: <Dashboard version={version} />,
    calendar: <Calendar />,
    appointments: <Appointments />,
    import: <Import />,
    "call-desk": <CallDesk />,
    "call-history": <CallHistory />,
    agents: <Agents />,
    settings: <Settings />,
  };

  return (
    <WorkspaceContext.Provider
      value={{
        sector,
        canWrite: session.role !== "viewer",
        isAdmin: session.role === "admin",
        business: business.data,
        saveBusiness,
        saveSector,
        appointments: list,
        open: (id) => setDialog({ kind: "detail", id }),
        add: () => setDialog({ kind: "add" }),
        changed,
      }}
    >
      <div
        className={`shell${collapsed ? " collapsed" : ""}${menu ? " menu-open" : ""}`}
        style={
          {
            "--pur": colour || look.col,
            "--deep": colour || look.deep,
            "--pur2": look.tint,
            "--hi": look.hi,
          } as CSSProperties
        }
      >
        <SideNav
          items={(Object.keys(LABELS) as Route[]).map((r) => ({
            route: r,
            label: r === "appointments" ? capital(look.many) : LABELS[r],
            badge:
              r === "dashboard" && needs ? <i title={`${needs} need your team`}>{needs}</i> : null,
          }))}
          current={route}
          sector={sectorId}
          business={sector.business}
          logo={business.data?.logo}
          sectorLabel={sector.label}
          collapsed={collapsed}
          onToggle={toggle}
        />
        {menu && (
          <button
            type="button"
            className="scrim"
            aria-label="Close menu"
            onClick={() => setMenu(false)}
          />
        )}
        <div id="bar">
          <button
            type="button"
            className="btn menu"
            aria-expanded={menu}
            onClick={() => setMenu(!menu)}
          >
            Menu
          </button>
          <label>
            <span className="barlabel">Sector</span>
            <select value={sectorId} onChange={(e) => setSectorId(e.target.value as SectorId)}>
              {all
                ?.filter((s) => s.enabled || s.sector === sectorId)
                .map((s) => (
                  <option key={s.sector} value={s.sector}>
                    {s.label}
                  </option>
                ))}
            </select>
          </label>
          <span className="sp" />
          <span className="mute">
            {session.email} ({session.role})
          </span>
          <button type="button" className="link" onClick={onSignOut}>
            Sign out
          </button>
        </div>
        <main>
          {appointments.data || !["calendar", "appointments"].includes(route) ? (
            <div key={`${route}-${sectorId}`}>{screens[route]}</div>
          ) : (
            <Pending error={appointments.error} retry={appointments.reload} />
          )}
        </main>
      </div>
      {dialog?.kind === "add" && <AppointmentForm onClose={() => setDialog(null)} />}
      {dialog?.kind === "edit" && selected && (
        <AppointmentForm item={selected} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "detail" && selected && (
        <AppointmentDetail
          item={selected}
          onClose={() => setDialog(null)}
          onEdit={() => setDialog({ kind: "edit", id: selected.id })}
        />
      )}
      {toast && (
        <div id="toast" role="status">
          {toast}
        </div>
      )}
    </WorkspaceContext.Provider>
  );
}
