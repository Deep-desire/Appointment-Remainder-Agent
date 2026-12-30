import { useCallback, useState } from "react";

import { setAuth } from "../api/client";
import { SignIn, type SignedIn } from "../features/auth";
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

  setAuth(signedIn?.session.token ?? "", () => remember(null));

  return signedIn ? (
    <Workspace signedIn={signedIn} onSignOut={() => remember(null)} />
  ) : (
    <SignIn onSignedIn={remember} />
  );
}
