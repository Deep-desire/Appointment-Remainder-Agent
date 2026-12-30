import { useCallback, useEffect, useState } from "react";

export type Loaded<T> = { data?: T; error?: string; reload: () => void };

/** Fetches again whenever `load` changes, so wrap it in useCallback. */
export function useLoad<T>(load: () => Promise<T>): Loaded<T> {
  const [state, setState] = useState<{ data?: T; error?: string; source?: unknown }>({});
  const [round, setRound] = useState(0);

  useEffect(() => {
    let current = true;
    load().then(
      (data) => current && setState({ data, source: load }),
      (error: Error) => current && setState({ error: error.message, source: load }),
    );
    return () => {
      current = false;
    };
  }, [load, round]);

  const reload = useCallback(() => setRound((n) => n + 1), []);
  // Never show one sector's data while another's is on its way.
  return state.source === load ? { data: state.data, error: state.error, reload } : { reload };
}
