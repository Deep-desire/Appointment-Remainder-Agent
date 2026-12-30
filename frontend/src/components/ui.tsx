import { useEffect, useRef, type ReactNode } from "react";

import { STATUS_CLASS, STATUS_LABEL, type Status } from "../lib/format";
import { SECTOR_LOOK, type SectorId } from "../theme/sectors";

export function Head({
  title,
  sub,
  children,
}: {
  title: string;
  sub?: string;
  children?: ReactNode;
}) {
  return (
    <div className="top">
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      <div className="acts">{children}</div>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <b>{title}</b>
      {children}
    </div>
  );
}

export const Pill = ({ status }: { status: Status }) => (
  <span className={`pill p-${STATUS_CLASS[status]}`}>{STATUS_LABEL[status]}</span>
);

/** Shows the loading and error states of a screen. */
export function Pending({ error, retry }: { error?: string; retry: () => void }) {
  if (!error)
    return (
      <div className="card" role="status">
        <p className="mute">Loading…</p>
        <div className="load" aria-hidden="true">
          <i />
        </div>
      </div>
    );
  return (
    <div className="card" role="alert">
      <Empty title="This could not be loaded">
        <p>{error}</p>
        <button type="button" className="btn primary" onClick={retry}>
          Try again
        </button>
      </Empty>
    </div>
  );
}

export function SectorIcon({ sector }: { sector: SectorId }) {
  return (
    <svg
      className="ic"
      viewBox="0 0 24 24"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: SECTOR_LOOK[sector].icon }}
    />
  );
}

export function SectorArt({ sector }: { sector: SectorId }) {
  return (
    <svg
      className="art"
      viewBox="0 0 260 150"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: SECTOR_LOOK[sector].art }}
    />
  );
}

export function Dialog({
  label,
  onClose,
  children,
}: {
  label: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!ref.current?.open) ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-label={label} onClose={onClose}>
      {children}
    </dialog>
  );
}
