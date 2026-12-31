import type { PublicClientApplication } from "@azure/msal-browser";

// Loaded only when work-email sign-in is on, so the development app stays small.
const library = () => import("@azure/msal-browser");

export type EntraApp = { tenantId: string; clientId: string };

let ready: Promise<PublicClientApplication> | null = null;

function client({ tenantId, clientId }: EntraApp) {
  ready ??= (async () => {
    const { PublicClientApplication } = await library();
    const msal = new PublicClientApplication({
      auth: {
        clientId,
        authority: `https://login.microsoftonline.com/${tenantId}`,
        redirectUri: window.location.origin,
      },
      cache: { cacheLocation: "sessionStorage" },
    });
    await msal.initialize();
    // Finishes a sign-in that is coming back from Microsoft.
    const result = await msal.handleRedirectPromise();
    const account = result?.account ?? msal.getAllAccounts()[0];
    if (account) msal.setActiveAccount(account);
    return msal;
  })();
  return ready;
}

const scopes = (app: EntraApp) => [`api://${app.clientId}/access_as_user`];

/** Leaves the page for Microsoft's sign-in. */
export async function signInRedirect(app: EntraApp) {
  await (await client(app)).loginRedirect({ scopes: scopes(app) });
}

/** An access token for the API, or "" when nobody is signed in. */
export async function accessToken(app: EntraApp): Promise<string> {
  const msal = await client(app);
  const account = msal.getActiveAccount();
  if (!account) return "";
  try {
    return (await msal.acquireTokenSilent({ scopes: scopes(app), account })).accessToken;
  } catch (problem) {
    const { InteractionRequiredAuthError } = await library();
    if (problem instanceof InteractionRequiredAuthError) {
      await msal.acquireTokenRedirect({ scopes: scopes(app), account });
    }
    return "";
  }
}

export async function signOutRedirect(app: EntraApp) {
  await (await client(app)).logoutRedirect();
}
