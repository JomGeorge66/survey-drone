// Live values must never look current when they are not. This re-renders once a second so the UI
// notices when the server (or the autopilot behind it) goes quiet, even if no message arrives.
import { useEffect, useState } from "react";
import { STALE_MS, useStore } from "./store";

export function useNow(periodMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), periodMs);
    return () => window.clearInterval(t);
  }, [periodMs]);
  return now;
}

/** "server": no data from the dashboard backend; "vehicle": backend up but no autopilot; null: live. */
export function useStale(): "server" | "vehicle" | null {
  const now = useNow();
  const socket = useStore((s) => s.socket);
  const last = useStore((s) => s.lastStateAt);
  const connected = useStore((s) => s.live?.vehicle.connected ?? false);
  if (socket !== "open" || now - last > STALE_MS) return "server";
  if (!connected) return "vehicle";
  return null;
}
