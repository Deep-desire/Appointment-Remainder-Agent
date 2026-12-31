import { useCallback, useState } from "react";

import { setAuth } from "../api/client";
import { SignIn, type SignedIn } from "../features/auth";
import { accessToken, signOutRedirect } from "../lib/entra";
import { Workspace } from "./Workspace";

const KEY = "session";

function restore(): SignedIn | null {
  try {
    const saved = sessionStorage.getItem(KEY);
    return saved ? (JSON.parse(saved) as SignedIn) : null;
  } catch {
    return null;
  }
}

export function App() {
  const [signedIn, setSignedIn] = useState(restore);

  const remember = useCallback((value: SignedIn | null) => {
    try {
      if (value) sessionStorage.setItem(KEY, JSON.stringify(value));
      else sessionStorage.removeItem(KEY);
    } catch {
      // Without storage, a reload asks to sign in again.
    }
    setSignedIn(value);
  }, []);

  const entra = signedIn?.entra;
  setAuth(entra ? () => accessToken(entra) : (signedIn?.session.token ?? ""), () => remember(null));

  function signOut() {
    if (!entra) return remember(null);
    // Stay on this screen until Microsoft takes over, or the sign-in page would sign us back in.
    sessionStorage.removeItem(KEY);
    void signOutRedirect(entra);
  }

  return signedIn ? (
    <Workspace signedIn={signedIn} onSignOut={signOut} />
  ) : (
    <SignIn onSignedIn={remember} />
  );
}
