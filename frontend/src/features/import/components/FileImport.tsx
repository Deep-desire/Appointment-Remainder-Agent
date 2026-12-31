import { useState } from "react";

import { api, unwrap, upload, type ImportRow } from "../../../api/client";
import { dateTime, phone } from "../../../lib/format";
import { useWorkspace } from "../../appointments/context";

export function FileImport() {
  const { sector, canWrite, changed } = useWorkspace();
  const [rows, setRows] = useState<ImportRow[]>([]);
  const [left, setLeft] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const chosen = rows.filter((r) => r.can_import && !left.has(r.uid));

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (problem) {
      setError((problem as Error).message);
    }
    setBusy(false);
  }

  const preview = (file: File) =>
    run(async () => {
      setRows(await upload<ImportRow[]>("/imports/preview", file, { sector: sector.sector }));
      setLeft(new Set());
    });

  const save = () =>
    run(async () => {
      const done = await unwrap(
        api.POST("/imports", { body: { sector: sector.sector, rows: chosen } }),
      );
      setRows([]);
      changed(`${done.added} added, ${done.updated} changed, ${done.skipped} skipped.`);
    });

  const toggle = (uid: string) => {
    const next = new Set(left);
    if (!next.delete(uid)) next.add(uid);
    setLeft(next);
  };

  return (
    <section className="card">
      <h2>Upload a file</h2>
      <p className="mute">
        Excel (.xlsx), CSV or a calendar export (.ics). The first row names the columns: Name,
        Phone, Email, Service, Staff, Date, Time, Minutes. Nothing is saved until you choose Import.
      </p>
      {canWrite && (
        <label className="btn">
          Choose a file
          <input
            type="file"
            accept=".xlsx,.csv,.ics"
            disabled={busy}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) void preview(file);
            }}
          />
        </label>
      )}
      {error && (
        <p className="err" role="alert">
          {error}
        </p>
      )}
      {rows.length > 0 && (
        <>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Import</th>
                  <th>Name</th>
                  <th>Phone</th>
                  <th>Service</th>
                  <th>Date and time</th>
                  <th>Notes</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={`${r.uid}-${i}`} className={r.can_import ? "" : "dim"}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Import ${r.name || "row"}`}
                        checked={r.can_import && !left.has(r.uid)}
                        disabled={!r.can_import}
                        onChange={() => toggle(r.uid)}
                      />
                    </td>
                    <td>{r.name}</td>
                    <td>{phone(r.phone || null)}</td>
                    <td>{r.service}</td>
                    <td>{r.start ? dateTime(new Date(r.start)) : "—"}</td>
                    <td>{r.flags?.join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="acts">
            <button
              type="button"
              className="btn primary"
              disabled={busy || !chosen.length}
              onClick={() => void save()}
            >
              Import {chosen.length}
            </button>
            <button type="button" className="btn" onClick={() => setRows([])}>
              Cancel
            </button>
          </div>
        </>
      )}
    </section>
  );
}
