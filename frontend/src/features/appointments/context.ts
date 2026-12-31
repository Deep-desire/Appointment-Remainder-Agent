import { createContext, useContext } from "react";

import type { Appointment, Business, BusinessChange, Sector, SectorChange } from "../../api/client";

export type Workspace = {
  sector: Sector;
  canWrite: boolean;
  isAdmin: boolean;
  business?: Business;
  saveBusiness: (change: BusinessChange) => Promise<void>;
  /** null only reads the sectors again. */
  saveSector: (change: SectorChange | null, message: string) => Promise<void>;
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
