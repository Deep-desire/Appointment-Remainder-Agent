import { useEffect, useState, type CSSProperties, type FormEvent } from "react";

import { api, setAuth, unwrap, type Session } from "../../api/client";
import logo from "../../assets/logo.png";
import { SectorIcon } from "../../components/ui";
import { accessToken, signInRedirect, type EntraApp } from "../../lib/entra";
import { SECTOR_LOOK, type SectorId } from "../../theme/sectors";

const SECTOR_NAMES: Record<SectorId, string> = {
  hospital: "Hospital",
  dental: "Dental clinic",
  lab: "Diagnostic lab",
  salon: "Salon and spa",
  vehicle: "Vehicle service",
  home: "Home services",
};

export type SignedIn = { session: Session; sector: SectorId; entra?: EntraApp };

// The sector picked before leaving for Microsoft's sign-in page.
const PICKED = "sector";

export function SignIn({ onSignedIn }: { onSignedIn: (value: SignedIn) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Null until the server says it wants work-email sign-in.
  const [entra, setEntra] = useState<EntraApp | null>(null);

  useEffect(() => {
    let current = true;
    async function check() {
      const config = await unwrap(api.GET("/auth/config"));
      if (config?.mode !== "entra" || !config.tenant_id || !config.client_id) return;
      const app = { tenantId: config.tenant_id, clientId: config.client_id };
      if (current) setEntra(app);
      // Are we coming back from Microsoft, already signed in?
      const value = await accessToken(app);
      if (!value || !current) return;
      setAuth(value);
      const me = await unwrap(api.GET("/me"));
      const sector = (sessionStorage.getItem(PICKED) ?? "hospital") as SectorId;
      onSignedIn({ session: { ...me, token: "" }, sector, entra: app });
    }
    check().catch((problem: Error) => current && setError(problem.message));
    return () => {
      current = false;
    };
  }, [onSignedIn]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      if (entra) {
        sessionStorage.setItem(PICKED, String(form.get("sector")));
        await signInRedirect(entra);
        return;
      }
      const session = await unwrap(
        api.POST("/auth/dev-login", {
          body: {
            email: String(form.get("email")),
            role: form.get("role") as Session["role"],
          },
        }),
      );
      onSignedIn({ session, sector: form.get("sector") as SectorId });
    } catch (problem) {
      setError((problem as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="gate">
      <div className="intro">
        <h1>
          Reminder calls for <em>every booking</em> in your calendar
        </h1>
        <ol>
          <li>
            <b>Sign in with your registered email.</b>
            The agent reads bookings from the calendar on that email.
          </li>
          <li>
            <b>Pick your sector.</b>
            The colours and wording change to suit it.
          </li>
          <li>
            <b>Let the agent call.</b>
            It confirms, reschedules or cancels, and updates the calendar view.
          </li>
        </ol>
      </div>
      <form className="card" onSubmit={submit}>
        <div className="brand">
          <img src={logo} alt="DesireInfoWeb" />
          <small>Appointment Reminder Agent</small>
        </div>
        <h2>Sign in</h2>
        {!entra && (
          <>
            <label>
              Registered email
              <input
                name="email"
                type="email"
                required
                autoComplete="email"
                placeholder="you@business.com"
              />
            </label>
            <label>
              Role
              <select name="role" defaultValue="admin">
                <option value="admin">Admin</option>
                <option value="staff">Staff</option>
                <option value="viewer">Viewer</option>
              </select>
            </label>
          </>
        )}
        <fieldset className="pick">
          <legend>Sector</legend>
          {(Object.keys(SECTOR_LOOK) as SectorId[]).map((id) => (
            <label
              key={id}
              style={
                { "--pur": SECTOR_LOOK[id].col, "--pur2": SECTOR_LOOK[id].tint } as CSSProperties
              }
            >
              <input type="radio" name="sector" value={id} defaultChecked={id === "hospital"} />
              <SectorIcon sector={id} />
              {SECTOR_NAMES[id]}
            </label>
          ))}
        </fieldset>
        <button className="btn primary" disabled={busy}>
          {entra ? "Sign in with your work email" : "Continue"}
        </button>
        {error && (
          <p className="err" role="alert">
            {error}
          </p>
        )}
        {!entra && (
          <p className="mute">Development sign-in: no password. It only works in mock mode.</p>
        )}
      </form>
    </main>
  );
}
