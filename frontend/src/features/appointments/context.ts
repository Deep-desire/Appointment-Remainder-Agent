import { createContext, useContext } from "react";

import type { Appointment, Sector } from "../../api/client";

export type Workspace = {
  sector: Sector;
  canWrite: boolean;
  appointments: Appointment[];
  open: (id: string) => void;
  add: () => void;
  changed: (message: string) => void;
};

export const WorkspaceContext = createContext<Workspace | null>(null);

export function useWorkspace(): Workspace {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("No workspace");
  return value;
}
