import { useEffect, useRef } from 'react';

/**
 * Visibility-aware polling hook.
 * - Pauses automatically while the browser tab is hidden (avoids unnecessary API polling).
 * - Applies exponential backoff on consecutive errors (capped at maxIntervalMs).
 */
export function useVisibilityPolling(
  callback: () => Promise<boolean>,
  baseIntervalMs: number,
  enabled: boolean,
  maxIntervalMs = 30000
): void {
  const cbRef = useRef(callback);
  cbRef.current = callback;

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let timerId: number | null = null;
    let failureCount = 0;

    const scheduleNext = () => {
      if (cancelled) return;
      const delay = Math.min(maxIntervalMs, baseIntervalMs * 2 ** Math.min(failureCount, 4));
      timerId = window.setTimeout(run, delay);
    };

    const run = async () => {
      if (cancelled) return;
      if (document.visibilityState === 'hidden') {
        scheduleNext();
        return;
      }
      const ok = await cbRef.current();
      failureCount = ok ? 0 : failureCount + 1;
      scheduleNext();
    };

    const onVisibility = () => {
      if (document.visibilityState === 'visible' && !cancelled) {
        if (timerId !== null) window.clearTimeout(timerId);
        void run();
      }
    };

    document.addEventListener('visibilitychange', onVisibility);
    scheduleNext();

    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', onVisibility);
      if (timerId !== null) window.clearTimeout(timerId);
    };
  }, [baseIntervalMs, enabled, maxIntervalMs]);
}
