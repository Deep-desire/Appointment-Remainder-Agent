import { useState, type ReactNode } from "react";

import logo from "../assets/logo.png";
import type { Route } from "../hooks/useRoute";
import { SectorIcon } from "./ui";
import type { SectorId } from "../theme/sectors";

const PATHS: Record<Route, string> = {
  dashboard: "M3 11l9-8 9 8M5 10v10h14V10",
  calendar: "M4 6h16v15H4zM4 10h16M8 3v4M16 3v4",
  appointments: "M8 6h13M8 12h13M8 18h13M3 6h1M3 12h1M3 18h1",
  import: "M12 3v12M7 10l5 5 5-5M4 20h16",
  "call-desk": "M5 4h4l2 5-3 2a11 11 0 005 5l2-3 5 2v4a2 2 0 01-2 2A16 16 0 013 6a2 2 0 012-2",
  "call-history": "M12 7v5l3 3M12 3a9 9 0 100 18 9 9 0 000-18",
  agents: "M12 3v4M6 7h12v11H6zM9 12h.01M15 12h.01M9 15h6M3 11v4M21 11v4",
  settings: "M4 7h10M18 7h2M4 17h2M10 17h10M14 4v6M6 14v6",
};

const KEY = "nav-collapsed";

export function useCollapsed() {
  const [collapsed, set] = useState(() => {
    try {
      return localStorage.getItem(KEY) === "1";
    } catch {
      return false;
    }
  });
  const toggle = () => {
    set(!collapsed);
    try {
      localStorage.setItem(KEY, collapsed ? "0" : "1");
    } catch {
      // Remembering the choice is a convenience only.
    }
  };
  return [collapsed, toggle] as const;
}

type Item = { route: Route; label: string; badge?: ReactNode };

export function SideNav(props: {
  items: Item[];
  current: Route;
  sector: SectorId;
  business: string;
  logo?: string;
  sectorLabel: string;
  collapsed: boolean;
  onToggle: () => void;
}) {
  return (
    <aside id="side">
      <div className="biz">
        <span className="mark">
          {props.logo ? <img src={props.logo} alt="" /> : <SectorIcon sector={props.sector} />}
        </span>
        <div>
          <b>{props.business}</b>
          <small>{props.sectorLabel}</small>
        </div>
        <button
          type="button"
          className="toggle"
          aria-expanded={!props.collapsed}
          aria-label={props.collapsed ? "Expand menu" : "Collapse menu"}
          onClick={props.onToggle}
        >
          {props.collapsed ? "»" : "«"}
        </button>
      </div>
      <nav aria-label="Main">
        {props.items.map((item) => (
          <a
            key={item.route}
            href={`#${item.route}`}
            aria-current={item.route === props.current ? "page" : undefined}
            title={props.collapsed ? item.label : undefined}
            aria-label={props.collapsed ? item.label : undefined}
          >
            <svg className="ic" viewBox="0 0 24 24" aria-hidden="true">
              <path d={PATHS[item.route]} />
            </svg>
            <span className="label">{item.label}</span>
            {item.badge}
          </a>
        ))}
      </nav>
      <div className="brand">
        <img src={logo} alt="DesireInfoWeb" />
        <small>Appointment Reminder Agent</small>
      </div>
    </aside>
  );
}
