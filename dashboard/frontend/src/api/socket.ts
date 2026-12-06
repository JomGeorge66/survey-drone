// One WebSocket to the backend, reconnecting with backoff. The server pushes everything:
// "hello" on connect, "state" four times a second, "job" when the plan or sorties change,
// and "event" for each log line. The client never sends commands over it.
import type { ServerMessage } from "./types";

export type SocketStatus = "connecting" | "open" | "closed";

export function connectSocket(onMessage: (m: ServerMessage) => void, onStatus: (s: SocketStatus) => void): () => void {
  let ws: WebSocket | null = null;
  let retry = 500;
  let timer: number | undefined;
  let stopped = false;

  const open = () => {
    onStatus("connecting");
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => {
      retry = 500;
      onStatus("open");
    };
    ws.onmessage = (e) => {
      try {
        onMessage(JSON.parse(e.data as string) as ServerMessage);
      } catch (err) {
        console.error("bad message from server", err);
      }
    };
    ws.onclose = () => {
      onStatus("closed");
      if (!stopped) {
        timer = window.setTimeout(open, retry);
        retry = Math.min(retry * 2, 5000);
      }
    };
    ws.onerror = () => ws?.close();
  };

  open();
  return () => {
    stopped = true;
    window.clearTimeout(timer);
    ws?.close();
  };
}
