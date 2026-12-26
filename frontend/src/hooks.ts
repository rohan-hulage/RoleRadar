import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api, type Run } from "./api";

/** Load data from the API. With `pollWhile`, refresh every second while it returns true. With `every`, also refresh after so many seconds. */
export function useApi<T>(path: string | null, pollWhile?: (data: T) => boolean, every = 0) {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path });
  const [version, setVersion] = useState(0);
  const keepPolling = useRef(pollWhile);
  keepPolling.current = pollWhile;

  useEffect(() => {
    if (path === null) return;
    let stopped = false;
    let timer: number | undefined;
    const load = async () => {
      try {
        const data = await api<T>("GET", path);
        if (stopped) return;
        setState({ path, data });
        const wait = keepPolling.current?.(data) ? 1 : every;
        if (wait) timer = window.setTimeout(load, wait * 1000);
      } catch (error) {
        if (stopped) return;
        // A failed refresh keeps what is already on the page.
        setState((old) => ({ path, data: old.path === path ? old.data : undefined, error: (error as Error).message }));
        if (every) timer = window.setTimeout(load, every * 1000);
      }
    };
    load();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [path, version, every]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  // Never show one job's data under another job's address.
  const current = state.path === path ? state : { data: undefined, error: undefined };
  return { data: current.data, error: current.error, reload };
}

/** Run a button's action, showing that it is busy and any error. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(undefined);
    try {
      await action();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

/** Start background work, then show it live on the activity screen. */
export function useStartRun() {
  const navigate = useNavigate();
  const action = useAction();
  const start = (path: string, body?: unknown) =>
    action.run(async () => {
      const run = await api<Run>("POST", path, body);
      navigate(`/activity/${run.run_id}`);
    });
  return { ...action, start };
}
