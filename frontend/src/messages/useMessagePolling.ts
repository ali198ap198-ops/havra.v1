import { useEffect, useEffectEvent } from "react";

const EVERY_MS = 15_000;

/** Fetches again every 15 seconds while the page is visible, and at once
 * when the user comes back to it. */
export function useMessagePolling(reload: () => void): void {
  const again = useEffectEvent(() => {
    if (document.visibilityState === "visible") reload();
  });
  useEffect(() => {
    const timer = window.setInterval(() => again(), EVERY_MS);
    const onVisible = () => again();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);
}
