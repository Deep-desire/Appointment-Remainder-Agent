import { useSyncExternalStore } from "react";

export const ROUTES = [
  "dashboard",
  "calendar",
  "appointments",
  "import",
  "call-desk",
  "call-history",
  "knowledge",
  "scripts",
  "settings",
] as const;

export type Route = (typeof ROUTES)[number];

const subscribe = (changed: () => void) => {
  window.addEventListener("hashchange", changed);
  return () => window.removeEventListener("hashchange", changed);
};

export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const name = hash.replace(/^#\/?/, "").split("?")[0];
  return ROUTES.find((r) => r === name) ?? "dashboard";
}
