import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./api/types";
import { errorMessage } from "./format";

interface State<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

/**
 * Loads data with `fn`, re-running when `deps` change. While `poll(data)` is
 * true it reloads every `intervalMs`. Stale responses are dropped.
 */
export function useResource<T>(
  fn: () => Promise<T>,
  deps: unknown[],
  opts: { poll?: (data: T | null) => boolean; intervalMs?: number } = {},
) {
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: true });
  const seq = useRef(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const pollRef = useRef(opts.poll);
  pollRef.current = opts.poll;
  const interval = opts.intervalMs ?? 3000;

  const load = useCallback(async (quiet = false) => {
    const id = ++seq.current;
    if (!quiet) setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const data = await fnRef.current();
      if (id === seq.current) setState({ data, error: null, loading: false });
    } catch (e) {
      if (id !== seq.current) return;
      if (e instanceof ApiError && e.status === 401) return; // App handles the redirect.
      // Keep showing the last good data on a failed background refresh.
      setState((s) => ({ data: quiet ? s.data : null, error: errorMessage(e), loading: false }));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    load();
  }, [load]);

  const shouldPoll = !!pollRef.current?.(state.data) && !state.loading;
  useEffect(() => {
    if (!shouldPoll) return;
    const t = window.setTimeout(() => load(true), interval);
    return () => window.clearTimeout(t);
  }, [shouldPoll, state.data, load, interval]);

  const setData = useCallback((data: T) => setState({ data, error: null, loading: false }), []);
  return { ...state, reload: load, setData };
}
